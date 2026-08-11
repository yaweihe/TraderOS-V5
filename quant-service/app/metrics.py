from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from threading import Lock


LATENCY_BUCKETS_MS = (100, 300, 1000, 2000, 5000)


def _empty_latency_buckets() -> dict[str, int]:
    return {str(boundary): 0 for boundary in LATENCY_BUCKETS_MS} | {"+Inf": 0}


@dataclass
class ProviderMetric:
    """Aggregate upstream telemetry without symbols, payloads, or credentials."""

    attempts: int = 0
    successes: int = 0
    failures: int = 0
    circuit_skips: int = 0
    unsupported_skips: int = 0
    not_configured_skips: int = 0
    rate_limit_waits: int = 0
    rate_limit_wait_ms: float = 0.0
    latency_buckets: dict[str, int] = field(default_factory=_empty_latency_buckets)
    total_latency_ms: float = 0.0
    max_latency_ms: float = 0.0
    last_attempt_at: datetime | None = None


class MarketDataMetrics:
    """Metrics registry grouped by provider and capability."""

    def __init__(self):
        self._values: dict[tuple[str, str], ProviderMetric] = {}
        self._lock = Lock()

    def record_attempt(self, provider: str, capability: str,
                       success: bool, latency_ms: float) -> None:
        with self._lock:
            metric = self._values.setdefault((provider, capability), ProviderMetric())
            metric.attempts += 1
            metric.successes += int(success)
            metric.failures += int(not success)
            metric.total_latency_ms += latency_ms
            metric.max_latency_ms = max(metric.max_latency_ms, latency_ms)
            bucket = next((str(boundary) for boundary in LATENCY_BUCKETS_MS
                           if latency_ms <= boundary), "+Inf")
            metric.latency_buckets[bucket] += 1
            metric.last_attempt_at = datetime.now(timezone.utc)

    def record_circuit_skip(self, provider: str, capability: str) -> None:
        with self._lock:
            metric = self._values.setdefault((provider, capability), ProviderMetric())
            metric.circuit_skips += 1

    def record_unsupported_skip(self, provider: str, capability: str) -> None:
        with self._lock:
            metric = self._values.setdefault((provider, capability), ProviderMetric())
            metric.unsupported_skips += 1

    def record_not_configured_skip(self, provider: str, capability: str) -> None:
        with self._lock:
            metric = self._values.setdefault((provider, capability), ProviderMetric())
            metric.not_configured_skips += 1

    def record_rate_limit_wait(self, provider: str, capability: str,
                               wait_ms: float) -> None:
        if wait_ms <= 0:
            return
        with self._lock:
            metric = self._values.setdefault((provider, capability), ProviderMetric())
            metric.rate_limit_waits += 1
            metric.rate_limit_wait_ms += wait_ms

    def snapshot(self) -> dict:
        with self._lock:
            rows = []
            for (provider, capability), metric in sorted(self._values.items()):
                average = metric.total_latency_ms / metric.attempts if metric.attempts else 0.0
                rate = metric.successes / metric.attempts if metric.attempts else None
                latency_p95 = self._percentile_upper_bound(metric, 0.95)
                rows.append({
                    "provider": provider,
                    "capability": capability,
                    "attempts": metric.attempts,
                    "successes": metric.successes,
                    "failures": metric.failures,
                    "successRate": round(rate, 4) if rate is not None else None,
                    "averageLatencyMs": round(average, 2),
                    "maxLatencyMs": round(metric.max_latency_ms, 2),
                    "latencyP95Ms": latency_p95,
                    "totalLatencyMs": round(metric.total_latency_ms, 2),
                    "latencyBuckets": dict(metric.latency_buckets),
                    "circuitSkips": metric.circuit_skips,
                    "unsupportedSkips": metric.unsupported_skips,
                    "notConfiguredSkips": metric.not_configured_skips,
                    "rateLimitWaits": metric.rate_limit_waits,
                    "rateLimitWaitMs": round(metric.rate_limit_wait_ms, 2),
                    "lastAttemptAt": (metric.last_attempt_at.isoformat()
                                      if metric.last_attempt_at else None),
                })
            return {"scope": "service", "providers": rows}

    def restore(self, snapshot: dict) -> None:
        """Replace current aggregates with a previously persisted snapshot."""
        restored: dict[tuple[str, str], ProviderMetric] = {}
        for row in snapshot.get("providers", []):
            provider = row.get("provider")
            capability = row.get("capability")
            if not provider or not capability:
                continue
            last_attempt = row.get("lastAttemptAt")
            try:
                parsed_last_attempt = datetime.fromisoformat(last_attempt) if last_attempt else None
            except (TypeError, ValueError):
                parsed_last_attempt = None
            attempts = max(0, int(row.get("attempts", 0)))
            restored[(provider, capability)] = ProviderMetric(
                attempts=attempts,
                successes=max(0, int(row.get("successes", 0))),
                failures=max(0, int(row.get("failures", 0))),
                circuit_skips=max(0, int(row.get("circuitSkips", 0))),
                unsupported_skips=max(0, int(row.get("unsupportedSkips", 0))),
                not_configured_skips=max(0, int(row.get("notConfiguredSkips", 0))),
                rate_limit_waits=max(0, int(row.get("rateLimitWaits", 0))),
                rate_limit_wait_ms=max(0.0, float(row.get("rateLimitWaitMs", 0))),
                total_latency_ms=max(0.0, float(row.get("totalLatencyMs", 0))),
                max_latency_ms=max(0.0, float(row.get("maxLatencyMs", 0))),
                latency_buckets=self._restore_buckets(
                    row.get("latencyBuckets", {}), attempts,
                    float(row.get("latencyP95Ms") or row.get("averageLatencyMs") or 0)),
                last_attempt_at=parsed_last_attempt,
            )
        with self._lock:
            self._values = restored

    @staticmethod
    def _percentile_upper_bound(metric: ProviderMetric, percentile: float) -> float | None:
        """Return a stable histogram upper bound suitable for SLO alerting."""
        if not metric.attempts:
            return None
        target = max(1, int(metric.attempts * percentile + 0.999999))
        cumulative = 0
        for boundary in (*map(str, LATENCY_BUCKETS_MS), "+Inf"):
            cumulative += metric.latency_buckets.get(boundary, 0)
            if cumulative >= target:
                return (float(boundary) if boundary != "+Inf"
                        else round(metric.max_latency_ms, 2))
        return round(metric.max_latency_ms, 2)

    @staticmethod
    def _restore_buckets(raw: dict, attempts: int,
                         fallback_latency_ms: float) -> dict[str, int]:
        buckets = _empty_latency_buckets()
        for key in buckets:
            buckets[key] = max(0, int(raw.get(key, 0)))
        missing = max(0, attempts - sum(buckets.values()))
        fallback_bucket = next((str(boundary) for boundary in LATENCY_BUCKETS_MS
                                if fallback_latency_ms <= boundary), "+Inf")
        buckets[fallback_bucket] += missing
        return buckets
