from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from .models import KLine, Period, Quote

CN_TZ = timezone(timedelta(hours=8))


class ProviderUnavailable(RuntimeError):
    pass


class MarketDataProvider(ABC):
    code: str

    @abstractmethod
    async def quote(self, symbol: str) -> Quote:
        raise NotImplementedError

    @abstractmethod
    async def klines(self, symbol: str, period: Period, limit: int) -> list[KLine]:
        raise NotImplementedError


class FixtureProvider(MarketDataProvider):
    def __init__(self, code: str, fail_symbols: set[str] | None = None):
        self.code = code
        self.fail_symbols = fail_symbols or set()

    def _check(self, symbol: str) -> None:
        if symbol in self.fail_symbols:
            raise ProviderUnavailable(f"{self.code} unavailable")

    async def quote(self, symbol: str) -> Quote:
        self._check(symbol)
        seed = sum(ord(char) for char in symbol) % 1000
        price = Decimal("8") + Decimal(seed) / Decimal("100")
        now = datetime.now(CN_TZ).replace(microsecond=0)
        return Quote(
            symbol=symbol,
            price=price,
            changePercent=Decimal("0.73"),
            volume=1_200_000 + seed * 100,
            amount=price * Decimal(1_200_000 + seed * 100),
            observedAt=now,
        )

    async def klines(self, symbol: str, period: Period, limit: int) -> list[KLine]:
        self._check(symbol)
        now = datetime.now(CN_TZ).replace(second=0, microsecond=0)
        step = {
            Period.MIN_5: timedelta(minutes=5),
            Period.MIN_15: timedelta(minutes=15),
            Period.HOUR_2: timedelta(hours=2),
            Period.DAY_1: timedelta(days=1),
        }[period]
        base = Decimal("10") + Decimal(sum(ord(c) for c in symbol) % 50) / Decimal("10")
        rows: list[KLine] = []
        for index in range(limit):
            drift = Decimal(index) * Decimal("0.015")
            close = base + drift
            rows.append(KLine(
                timestamp=now - step * (limit - index - 1),
                open=close - Decimal("0.03"),
                high=close + Decimal("0.08"),
                low=close - Decimal("0.09"),
                close=close,
                volume=100_000 + index * 1_000,
            ))
        return rows
