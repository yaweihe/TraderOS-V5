from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

import httpx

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


class TdxProvider(MarketDataProvider):
    """将 tdx-api 行情转换为 TraderOS 的统一元/股模型。"""

    code = "tdx-community"
    PERIOD_TYPES = {
        Period.MIN_5: "minute5",
        Period.MIN_15: "minute15",
        Period.HOUR_2: "hour",
        Period.DAY_1: "day",
    }

    def __init__(
        self,
        base_url: str,
        timeout_seconds: float = 3.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.transport = transport

    @staticmethod
    def _validate_symbol(symbol: str) -> None:
        if len(symbol) != 6 or not symbol.isdigit():
            raise ProviderUnavailable("invalid security symbol")

    async def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        """调用上游但不透传响应正文，避免日志泄漏供应商细节。"""
        try:
            async with httpx.AsyncClient(
                base_url=self.base_url,
                timeout=self.timeout_seconds,
                transport=self.transport,
            ) as client:
                response = await client.get(path, params=params)
                response.raise_for_status()
                payload = response.json()
        except (httpx.HTTPError, ValueError, TypeError) as exc:
            raise ProviderUnavailable("tdx request failed") from exc
        if not isinstance(payload, dict) or payload.get("code") != 0:
            raise ProviderUnavailable("tdx returned invalid response")
        return payload

    @staticmethod
    def _timestamp(value: Any) -> datetime:
        try:
            if isinstance(value, (int, float)) or str(value).isdigit():
                return datetime.fromtimestamp(int(value), CN_TZ)
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            return parsed.replace(tzinfo=CN_TZ) if parsed.tzinfo is None else parsed.astimezone(CN_TZ)
        except (OverflowError, TypeError, ValueError) as exc:
            raise ProviderUnavailable("tdx returned invalid timestamp") from exc

    @staticmethod
    def _price(value: Any) -> Decimal:
        price = Decimal(str(value)) / Decimal("1000")
        if price <= 0:
            raise ProviderUnavailable("tdx returned invalid price")
        return price

    async def quote(self, symbol: str) -> Quote:
        """读取最新报价，并将厘/手转换为元/股。"""
        self._validate_symbol(symbol)
        payload = await self._get("/api/quote", {"code": symbol})
        rows = payload.get("data")
        if not isinstance(rows, list) or not rows:
            raise ProviderUnavailable("tdx quote is empty")
        candidates = [item for item in rows if isinstance(item, dict)]
        if not candidates:
            raise ProviderUnavailable("tdx quote fields are invalid")
        row = next((item for item in candidates if str(item.get("Code", symbol)) == symbol), candidates[0])
        try:
            prices = row["K"]
            price = self._price(prices["Close"])
            previous = self._price(prices["Last"])
            volume = int(Decimal(str(row["TotalHand"])) * 100)
            amount = Decimal(str(row["Amount"]))
            observed_at = self._timestamp(row["ServerTime"])
        except (KeyError, TypeError, ValueError, ArithmeticError) as exc:
            raise ProviderUnavailable("tdx quote fields are invalid") from exc
        return Quote(
            symbol=symbol,
            price=price,
            changePercent=(price - previous) / previous * Decimal("100"),
            volume=volume,
            amount=amount,
            observedAt=observed_at,
        )

    async def klines(self, symbol: str, period: Period, limit: int) -> list[KLine]:
        """读取历史 K 线；2 小时周期由同日小时线确定性聚合。"""
        self._validate_symbol(symbol)
        request_limit = min(800, limit * 2 if period == Period.HOUR_2 else limit)
        payload = await self._get("/api/kline-history", {
            "code": symbol,
            "type": self.PERIOD_TYPES[period],
            "limit": request_limit,
        })
        rows = payload.get("data", {}).get("List")
        if not isinstance(rows, list) or not rows:
            raise ProviderUnavailable("tdx kline is empty")
        try:
            parsed = [KLine(
                timestamp=self._timestamp(row["Time"]),
                open=self._price(row["Open"]),
                high=self._price(row["High"]),
                low=self._price(row["Low"]),
                close=self._price(row["Close"]),
                volume=int(Decimal(str(row["Volume"])) * 100),
            ) for row in rows]
        except (KeyError, TypeError, ValueError, ArithmeticError) as exc:
            raise ProviderUnavailable("tdx kline fields are invalid") from exc
        parsed.sort(key=lambda row: row.timestamp)
        result = self._aggregate_two_hour(parsed) if period == Period.HOUR_2 else parsed
        if not result:
            raise ProviderUnavailable("tdx kline is incomplete")
        return result[-limit:]

    @staticmethod
    def _aggregate_two_hour(rows: list[KLine]) -> list[KLine]:
        """按交易日将连续两根小时线合并，避免跨日错误配对。"""
        grouped: dict[object, list[KLine]] = {}
        for row in rows:
            grouped.setdefault(row.timestamp.date(), []).append(row)
        result: list[KLine] = []
        for day_rows in grouped.values():
            for index in range(0, len(day_rows) - 1, 2):
                pair = day_rows[index:index + 2]
                result.append(KLine(
                    timestamp=pair[-1].timestamp,
                    open=pair[0].open,
                    high=max(item.high for item in pair),
                    low=min(item.low for item in pair),
                    close=pair[-1].close,
                    volume=sum(item.volume for item in pair),
                ))
        return result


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
