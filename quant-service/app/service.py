from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from datetime import datetime, time as clock_time, timedelta, timezone
from typing import Awaitable, Callable, TypeVar

from .cache import InMemoryMarketDataCache, MarketDataCache
from .metrics import MarketDataMetrics
from .models import DataEnvelope, KLine, Period, QualityReport, Quote, SourceEvidence
from .providers import (MarketDataProvider, ProviderCapabilityUnsupported,
                        ProviderNotConfigured, ProviderUnavailable)
from .rate_limit import UpstreamRateLimiter

T = TypeVar("T", Quote, list[KLine])
CN_TZ = timezone(timedelta(hours=8))


def _freshness(observed_at: datetime, now: datetime, capability: str) -> float:
    """Evaluate freshness by capability and the current A-share session boundary."""
    observed_cn = observed_at.astimezone(CN_TZ)
    now_cn = now.astimezone(CN_TZ)
    if observed_cn.date() == now_cn.date():
        if capability != "quote":
            return 1.0
        age_seconds = max(0, (now - observed_at.astimezone(timezone.utc)).total_seconds())
        return 1.0 if age_seconds <= 300 else max(0.0, 1 - age_seconds / 86400)
    cursor = observed_cn.date() + timedelta(days=1)
    has_later_weekday = False
    while cursor < now_cn.date():
        has_later_weekday = has_later_weekday or cursor.weekday() < 5
        cursor += timedelta(days=1)
    market_closed = now_cn.weekday() >= 5 or now_cn.time() < clock_time(9, 30)
    daily_bar_in_session = (capability == "klines:1d" and now_cn.weekday() < 5
                            and now_cn.time() < clock_time(15, 5))
    if not has_later_weekday and (market_closed or daily_bar_in_session):
        return 1.0
    age_seconds = max(0, (now - observed_at.astimezone(timezone.utc)).total_seconds())
    return max(0.0, 1 - age_seconds / 86400)


@dataclass
class CircuitState:
    """Failure counter for one provider capability, never shared across periods."""

    consecutive_failures: int = 0
    open_until: float = 0.0


class MarketDataService:
    """统一行情访问入口，负责短期缓存、按优先级降级及质量证据生成。"""

    def __init__(self, providers: list[MarketDataProvider], ttl_seconds: int = 15,
                 circuit_failure_threshold: int = 3, circuit_cooldown_seconds: int = 60,
                 cache: MarketDataCache | None = None,
                 metrics: MarketDataMetrics | None = None,
                 rate_limiter: UpstreamRateLimiter | None = None):
        self.providers = providers
        self.ttl_seconds = ttl_seconds
        self.circuit_failure_threshold = max(1, circuit_failure_threshold)
        self.circuit_cooldown_seconds = max(1, circuit_cooldown_seconds)
        self.cache = cache or InMemoryMarketDataCache()
        self.metrics = metrics or MarketDataMetrics()
        self.rate_limiter = rate_limiter
        self.circuits: dict[str, CircuitState] = {}

    async def quote(self, symbol: str, bypass_cache: bool = False) -> DataEnvelope:
        return await self._resolve(f"quote:{symbol}", lambda p: p.quote(symbol), bypass_cache)

    async def klines(self, symbol: str, period: Period, limit: int,
                     bypass_cache: bool = False) -> DataEnvelope:
        key = f"klines:{symbol}:{period.value}:{limit}"
        return await self._resolve(key, lambda p: p.klines(symbol, period, limit), bypass_cache)

    async def quality_report(self, symbol: str) -> dict:
        """汇总报价和各分析周期质量；单个能力失败时保留其余可用证据。"""
        capabilities = [("quote", None)] + [
            (f"klines:{period.value}", period) for period in Period
        ]
        tasks = [self.quote(symbol)] + [self.klines(symbol, period, 60) for period in Period]
        resolved = await asyncio.gather(*tasks, return_exceptions=True)
        rows = []
        quality_values = []
        for (capability, _), result in zip(capabilities, resolved):
            if isinstance(result, Exception):
                rows.append({"capability": capability, "status": "UNAVAILABLE",
                             "error": "UPSTREAM_UNAVAILABLE"})
                quality_values.append(0.0)
                continue
            rows.append({
                "capability": capability,
                "status": "AVAILABLE",
                "source": result.evidence.source,
                "observedAt": result.evidence.observedAt,
                "receivedAt": result.evidence.receivedAt,
                "stale": result.evidence.stale,
                "fallbackUsed": result.evidence.fallbackUsed,
                "quality": result.quality.model_dump(),
            })
            quality_values.append(result.quality.overall)
        return {
            "symbol": symbol,
            "generatedAt": datetime.now(timezone.utc),
            "overall": round(sum(quality_values) / len(capabilities), 4),
            "decisionAllowed": all(row["status"] == "AVAILABLE"
                                   and row["quality"]["decisionAllowed"] for row in rows),
            "capabilities": rows,
        }

    async def _resolve(
        self,
        cache_key: str,
        fetch: Callable[[MarketDataProvider], Awaitable[T]],
        bypass_cache: bool = False,
    ) -> DataEnvelope:
        """依次尝试数据源；成功结果必须连同失败历史写入质量证据。"""
        if not bypass_cache:
            cached = await self.cache.get(cache_key)
            if cached is not None:
                return cached

        failures: list[str] = []
        circuit_flags: list[str] = []
        unsupported_flags: list[str] = []
        configuration_flags: list[str] = []
        capability = self._capability(cache_key)
        for index, provider in enumerate(self.providers):
            circuit_key = f"{provider.code}:{capability}"
            state = self.circuits.setdefault(circuit_key, CircuitState())
            if state.open_until > time.monotonic():
                failures.append(provider.code)
                circuit_flags.append(f"provider_circuit_open:{provider.code}:{capability}")
                self.metrics.record_circuit_skip(provider.code, capability)
                continue
            if self.rate_limiter:
                wait_ms = await self.rate_limiter.wait(provider.code)
                self.metrics.record_rate_limit_wait(provider.code, capability, wait_ms)
            started_at = time.perf_counter()
            try:
                data = await fetch(provider)
                self.metrics.record_attempt(
                    provider.code, capability, True,
                    (time.perf_counter() - started_at) * 1000,
                )
                state.consecutive_failures = 0
                state.open_until = 0.0
                now = datetime.now(timezone.utc)
                observed_at = data.observedAt if isinstance(data, Quote) else data[-1].timestamp
                freshness = _freshness(observed_at, now, capability)
                completeness = 1.0 if data else 0.0
                consistency = 1.0 if not failures else 0.9
                overall = round(completeness * 0.5 + freshness * 0.3 + consistency * 0.2, 4)
                stale = freshness < 0.5
                flags = ([f"provider_failed:{code}" for code in failures]
                         + circuit_flags + unsupported_flags)
                flags += configuration_flags
                if stale:
                    flags.append("stale_data")
                envelope = DataEnvelope(
                    data=data,
                    evidence=SourceEvidence(
                        source=provider.code,
                        observedAt=observed_at,
                        receivedAt=now,
                        stale=stale,
                        fallbackUsed=index > 0,
                    ),
                    quality=QualityReport(
                        overall=overall,
                        completeness=completeness,
                        freshness=freshness,
                        consistency=consistency,
                        decisionAllowed=overall >= 0.65 and not stale,
                        flags=flags,
                    ),
                )
                await self.cache.set(cache_key, envelope, self.ttl_seconds)
                return envelope
            except ProviderCapabilityUnsupported:
                self.metrics.record_unsupported_skip(provider.code, capability)
                unsupported_flags.append(f"provider_unsupported:{provider.code}:{capability}")
            except ProviderNotConfigured:
                self.metrics.record_not_configured_skip(provider.code, capability)
                configuration_flags.append(
                    f"provider_not_configured:{provider.code}:{capability}")
            except ProviderUnavailable:
                self.metrics.record_attempt(
                    provider.code, capability, False,
                    (time.perf_counter() - started_at) * 1000,
                )
                failures.append(provider.code)
                state.consecutive_failures += 1
                if state.consecutive_failures >= self.circuit_failure_threshold:
                    state.open_until = time.monotonic() + self.circuit_cooldown_seconds
        raise ProviderUnavailable("all market data providers unavailable")

    @staticmethod
    def _capability(cache_key: str) -> str:
        parts = cache_key.split(":")
        return parts[0] if parts[0] == "quote" else f"klines:{parts[2]}"

    def provider_status(self) -> list[dict]:
        """Return non-sensitive circuit state for health checks and local diagnostics."""
        now = time.monotonic()
        statuses = []
        for provider in self.providers:
            capabilities = {}
            for key, state in self.circuits.items():
                prefix = f"{provider.code}:"
                if not key.startswith(prefix):
                    continue
                capabilities[key[len(prefix):]] = {
                    "state": "OPEN" if state.open_until > now else "CLOSED",
                    "consecutiveFailures": state.consecutive_failures,
                    "retryAfterSeconds": round(max(0, state.open_until - now), 1),
                }
            statuses.append({"provider": provider.code, "capabilities": capabilities})
        return statuses

    def cache_status(self) -> dict:
        return self.cache.status()

    def rate_limit_status(self) -> dict:
        return (self.rate_limiter.status() if self.rate_limiter else {"enabled": False})

    def metrics_snapshot(self) -> dict:
        return self.metrics.snapshot()
