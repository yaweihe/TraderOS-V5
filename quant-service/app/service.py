from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Awaitable, Callable, Generic, TypeVar

from .models import DataEnvelope, KLine, Period, QualityReport, Quote, SourceEvidence
from .providers import MarketDataProvider, ProviderUnavailable

T = TypeVar("T", Quote, list[KLine])


@dataclass
class CacheEntry(Generic[T]):
    value: DataEnvelope
    expires_at: float


class MarketDataService:
    """统一行情访问入口，负责短期缓存、按优先级降级及质量证据生成。"""

    def __init__(self, providers: list[MarketDataProvider], ttl_seconds: int = 15):
        self.providers = providers
        self.ttl_seconds = ttl_seconds
        self.cache: dict[str, CacheEntry] = {}

    async def quote(self, symbol: str) -> DataEnvelope:
        return await self._resolve(f"quote:{symbol}", lambda p: p.quote(symbol))

    async def klines(self, symbol: str, period: Period, limit: int) -> DataEnvelope:
        key = f"klines:{symbol}:{period.value}:{limit}"
        return await self._resolve(key, lambda p: p.klines(symbol, period, limit))

    async def _resolve(
        self,
        cache_key: str,
        fetch: Callable[[MarketDataProvider], Awaitable[T]],
    ) -> DataEnvelope:
        """依次尝试数据源；成功结果必须连同失败历史写入质量证据。"""
        cached = self.cache.get(cache_key)
        if cached and cached.expires_at > time.monotonic():
            return cached.value

        failures: list[str] = []
        for index, provider in enumerate(self.providers):
            try:
                data = await fetch(provider)
                now = datetime.now(timezone.utc)
                observed_at = data.observedAt if isinstance(data, Quote) else data[-1].timestamp
                age_seconds = max(0, (now - observed_at.astimezone(timezone.utc)).total_seconds())
                freshness = 1.0 if age_seconds <= 300 else max(0.0, 1 - age_seconds / 86400)
                completeness = 1.0 if data else 0.0
                consistency = 1.0 if not failures else 0.9
                overall = round(completeness * 0.5 + freshness * 0.3 + consistency * 0.2, 4)
                stale = freshness < 0.5
                flags = [f"provider_failed:{code}" for code in failures]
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
                self.cache[cache_key] = CacheEntry(envelope, time.monotonic() + self.ttl_seconds)
                return envelope
            except ProviderUnavailable:
                failures.append(provider.code)
        raise ProviderUnavailable("all market data providers unavailable")
