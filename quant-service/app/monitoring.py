from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from .alerts import AlertEventTracker, MarketDataAlertEvaluator
from .models import Period
from .operational_state import RedisOperationalStateStore
from .providers import ProviderUnavailable
from .service import MarketDataService


class MarketDataMonitor:
    """Periodically probe configured public symbols and evaluate provider health."""

    def __init__(self, service: MarketDataService, evaluator: MarketDataAlertEvaluator,
                 tracker: AlertEventTracker, symbols: list[str], periods: list[Period],
                 interval_seconds: int = 300, kline_limit: int = 3,
                 state_store: RedisOperationalStateStore | None = None):
        self.service = service
        self.evaluator = evaluator
        self.tracker = tracker
        self.symbols = symbols
        self.periods = periods
        self.interval_seconds = max(30, interval_seconds)
        self.kline_limit = max(1, kline_limit)
        self.state_store = state_store
        self.last_scan: dict | None = None
        self._stop = asyncio.Event()
        self._scan_lock = asyncio.Lock()

    async def scan_once(self) -> dict:
        """Run one bounded scan; upstream failures are reflected by service metrics."""
        async with self._scan_lock:
            started_at = datetime.now(timezone.utc)
            checks = 0
            for symbol in self.symbols:
                checks += 1
                try:
                    await self.service.quote(symbol, bypass_cache=True)
                except ProviderUnavailable:
                    pass
                for period in self.periods:
                    checks += 1
                    try:
                        await self.service.klines(
                            symbol, period, self.kline_limit, bypass_cache=True)
                    except ProviderUnavailable:
                        pass
            evaluation = self.evaluator.evaluate(
                self.service.metrics_snapshot(), self.service.provider_status())
            transitions = self.tracker.update(evaluation)
            if self.state_store:
                await self.state_store.save(
                    self.service.metrics_snapshot(), self.tracker.snapshot())
            self.last_scan = {
                "startedAt": started_at.isoformat(),
                "completedAt": datetime.now(timezone.utc).isoformat(),
                "checks": checks,
                "alertStatus": evaluation["status"],
                "transitions": transitions,
            }
            return self.last_scan

    async def restore(self) -> bool:
        """Restore aggregate metrics and alert transitions when shared state exists."""
        if not self.state_store:
            return False
        state = await self.state_store.load()
        if not state or state.get("schemaVersion") != 1:
            return False
        self.service.metrics.restore(state.get("metrics", {}))
        self.tracker.restore(state.get("alerts", {}))
        return True

    async def persist(self) -> bool:
        if not self.state_store:
            return False
        return await self.state_store.save(
            self.service.metrics_snapshot(), self.tracker.snapshot())

    async def run_forever(self) -> None:
        while not self._stop.is_set():
            await self.scan_once()
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=self.interval_seconds)
            except asyncio.TimeoutError:
                continue

    def stop(self) -> None:
        self._stop.set()

    def status(self, enabled: bool) -> dict:
        return {"enabled": enabled, "intervalSeconds": self.interval_seconds,
                "symbols": self.symbols, "periods": [period.value for period in self.periods],
                "lastScan": self.last_scan,
                "persistence": (self.state_store.status() if self.state_store else {
                    "backend": "memory", "shared": False, "available": True})}
