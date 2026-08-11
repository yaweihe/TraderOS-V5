from __future__ import annotations

from abc import ABC, abstractmethod
import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
import os
import re
from typing import Any

import httpx

from .models import KLine, Period, Quote
from .tushare_client import (TushareConfigurationError, create_tushare_client,
                             fetch_pro_bar)

CN_TZ = timezone(timedelta(hours=8))


class ProviderUnavailable(RuntimeError):
    pass


class ProviderCapabilityUnsupported(ProviderUnavailable):
    """The provider is healthy but does not offer this market-data capability."""


class ProviderNotConfigured(ProviderUnavailable):
    """An optional provider is intentionally disabled by missing local configuration."""


class MarketDataProvider(ABC):
    code: str

    @abstractmethod
    async def quote(self, symbol: str) -> Quote:
        raise NotImplementedError

    @abstractmethod
    async def klines(self, symbol: str, period: Period, limit: int) -> list[KLine]:
        raise NotImplementedError


def _validate_symbol(symbol: str) -> None:
    if len(symbol) != 6 or not symbol.isdigit():
        raise ProviderUnavailable("invalid security symbol")


def _market_prefix(symbol: str) -> str:
    if symbol.startswith(("4", "8", "92")):
        return "bj"
    return "sh" if symbol.startswith(("5", "6", "9")) else "sz"


def _eastmoney_secid(symbol: str) -> str:
    return f"1.{symbol}" if _market_prefix(symbol) == "sh" else f"0.{symbol}"


def _parse_timestamp(value: Any) -> datetime:
    text = str(value).strip()
    compact_patterns = {14: "%Y%m%d%H%M%S", 12: "%Y%m%d%H%M", 8: "%Y%m%d"}
    patterns = [compact_patterns[len(text)]] if text.isdigit() and len(text) in compact_patterns else []
    if not text.isdigit():
        patterns.extend(("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"))
    for pattern in patterns:
        try:
            return datetime.strptime(text, pattern).replace(tzinfo=CN_TZ)
        except ValueError:
            continue
    try:
        parsed = datetime.fromtimestamp(int(Decimal(text)), CN_TZ)
        return parsed
    except (ValueError, TypeError, ArithmeticError, OverflowError) as exc:
        raise ProviderUnavailable("invalid market timestamp") from exc


def _aggregate_two_hour(rows: list[KLine]) -> list[KLine]:
    """Only merge adjacent 60-minute bars from the same trading day."""
    grouped: dict[object, list[KLine]] = {}
    for row in sorted(rows, key=lambda item: item.timestamp):
        grouped.setdefault(row.timestamp.date(), []).append(row)
    result: list[KLine] = []
    for day_rows in grouped.values():
        for index in range(0, len(day_rows) - 1, 2):
            pair = day_rows[index:index + 2]
            result.append(KLine(timestamp=pair[-1].timestamp, open=pair[0].open,
                                high=max(item.high for item in pair),
                                low=min(item.low for item in pair), close=pair[-1].close,
                                volume=sum(item.volume for item in pair)))
    return result


class PublicHttpProvider(MarketDataProvider):
    """Shared bounded HTTP access for public providers; response bodies are never logged."""

    def __init__(self, timeout_seconds: float = 5.0,
                 transport: httpx.AsyncBaseTransport | None = None):
        self.timeout_seconds = timeout_seconds
        self.transport = transport

    async def _get(self, url: str, *, params: dict[str, Any] | None = None,
                   headers: dict[str, str] | None = None) -> httpx.Response:
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds,
                                         transport=self.transport) as client:
                response = await client.get(url, params=params, headers=headers)
                response.raise_for_status()
                return response
        except httpx.HTTPError as exc:
            raise ProviderUnavailable(f"{self.code} request failed") from exc


class TonghuashunProvider(PublicHttpProvider):
    """Primary daily-bar source. Unsupported capabilities explicitly enter fallback."""

    code = "tonghuashun"

    async def quote(self, symbol: str) -> Quote:
        raise ProviderCapabilityUnsupported("tonghuashun quote unsupported")

    async def klines(self, symbol: str, period: Period, limit: int) -> list[KLine]:
        _validate_symbol(symbol)
        if period != Period.DAY_1:
            raise ProviderCapabilityUnsupported("tonghuashun period unsupported")
        response = await self._get(
            f"https://d.10jqka.com.cn/v6/line/hs_{symbol}/01/last.js",
            headers={"User-Agent": "Mozilla/5.0",
                     "Referer": f"https://stockpage.10jqka.com.cn/{symbol}/"},
        )
        match = re.search(r"\((\{.*\})\)\s*;?\s*$", response.text, re.S)
        try:
            payload = json.loads(match.group(1)) if match else {}
            segments = (payload.get("data") or "").split(";")
            rows = [self._row(segment) for segment in segments if segment]
        except (ValueError, TypeError, KeyError, ArithmeticError) as exc:
            raise ProviderUnavailable("tonghuashun returned invalid kline") from exc
        if not rows:
            raise ProviderUnavailable("tonghuashun kline is empty")
        return rows[-limit:]

    @staticmethod
    def _row(segment: str) -> KLine:
        values = segment.split(",")
        if len(values) < 6:
            raise ValueError("incomplete row")
        return KLine(timestamp=_parse_timestamp(values[0]), open=Decimal(values[1]),
                     high=Decimal(values[2]), low=Decimal(values[3]),
                     close=Decimal(values[4]), volume=int(Decimal(values[5])))


class EastmoneyProvider(PublicHttpProvider):
    """Eastmoney quote and K-line adapter with normalized yuan/share units."""

    code = "eastmoney"
    KLT = {Period.MIN_5: 5, Period.MIN_15: 15, Period.HOUR_2: 60, Period.DAY_1: 101}

    async def quote(self, symbol: str) -> Quote:
        _validate_symbol(symbol)
        response = await self._get("https://push2.eastmoney.com/api/qt/stock/get", params={
            "secid": _eastmoney_secid(symbol), "fields": "f43,f47,f48,f57,f58,f59,f60,f86",
        }, headers={"Referer": "https://quote.eastmoney.com/"})
        try:
            row = response.json()["data"]
            # f59 is the instrument-specific decimal precision. Stocks usually use 2,
            # while ETFs commonly use 3; a fixed divisor would inflate ETF prices 10x.
            precision = int(row["f59"])
            if precision < 0 or precision > 6:
                raise ValueError("invalid price precision")
            divisor = Decimal(10) ** precision
            price = Decimal(str(row["f43"])) / divisor
            previous = Decimal(str(row["f60"])) / divisor
            observed = _parse_timestamp(row["f86"])
            if price <= 0 or previous <= 0:
                raise ValueError("invalid price")
            return Quote(symbol=symbol, price=price,
                         changePercent=(price - previous) / previous * 100,
                         volume=int(Decimal(str(row["f47"])) * 100),
                         amount=Decimal(str(row["f48"])), observedAt=observed)
        except (KeyError, TypeError, ValueError, ArithmeticError) as exc:
            raise ProviderUnavailable("eastmoney returned invalid quote") from exc

    async def klines(self, symbol: str, period: Period, limit: int) -> list[KLine]:
        _validate_symbol(symbol)
        request_limit = min(1000, limit * 2 if period == Period.HOUR_2 else limit)
        response = await self._get("https://push2his.eastmoney.com/api/qt/stock/kline/get", params={
            "secid": _eastmoney_secid(symbol), "fields1": "f1,f2,f3,f4,f5,f6",
            "fields2": "f51,f52,f53,f54,f55,f56", "klt": self.KLT[period],
            "fqt": 1, "end": "20500101", "lmt": request_limit,
        }, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"})
        try:
            raw = (response.json().get("data") or {}).get("klines") or []
            rows = [self._row(line) for line in raw]
        except (ValueError, TypeError, KeyError, ArithmeticError) as exc:
            raise ProviderUnavailable("eastmoney returned invalid kline") from exc
        result = _aggregate_two_hour(rows) if period == Period.HOUR_2 else rows
        if not result:
            raise ProviderUnavailable("eastmoney kline is empty")
        return result[-limit:]

    @staticmethod
    def _row(line: str) -> KLine:
        values = line.split(",")
        return KLine(timestamp=_parse_timestamp(values[0]), open=Decimal(values[1]),
                     close=Decimal(values[2]), high=Decimal(values[3]),
                     low=Decimal(values[4]), volume=int(Decimal(values[5]) * 100))


class QuantDashProvider(MarketDataProvider):
    """Optional SDK adapter; missing key, package or entitlement triggers normal fallback."""

    code = "quantdash"

    def __init__(self, api_key: str | None = None):
        self.api_key = (api_key or os.getenv("QUANTDASH_API_KEY", "")).strip()

    def _client(self):
        if not self.api_key:
            raise ProviderNotConfigured("quantdash is not configured")
        try:
            from quantdash import QuantDash
            return QuantDash(api_key=self.api_key)
        except ImportError as exc:
            raise ProviderNotConfigured("quantdash client unavailable") from exc
        except RuntimeError as exc:
            raise ProviderUnavailable("quantdash client initialization failed") from exc

    @staticmethod
    def _symbol(symbol: str) -> str:
        return f"{symbol}.{_market_prefix(symbol).upper()}"

    async def quote(self, symbol: str) -> Quote:
        _validate_symbol(symbol)
        try:
            rows = await asyncio.to_thread(self._client().quotes.get, symbols=[self._symbol(symbol)])
            row = rows[0]
            price, previous = Decimal(str(row["last_price"])), Decimal(str(row["prev_close"]))
            observed = _parse_timestamp(row.get("timestamp") or row.get("time"))
            return Quote(symbol=symbol, price=price,
                         changePercent=(price - previous) / previous * 100,
                         volume=int(Decimal(str(row.get("volume", 0))) * 100),
                         amount=Decimal(str(row.get("amount", 0))), observedAt=observed)
        except ProviderUnavailable:
            raise
        except (IndexError, KeyError, TypeError, ValueError, ArithmeticError, PermissionError) as exc:
            raise ProviderUnavailable("quantdash returned invalid quote") from exc

    async def klines(self, symbol: str, period: Period, limit: int) -> list[KLine]:
        _validate_symbol(symbol)
        sdk_period = {Period.MIN_5: "5m", Period.MIN_15: "15m",
                      Period.HOUR_2: "60m", Period.DAY_1: "1d"}[period]
        request_limit = limit * 2 if period == Period.HOUR_2 else limit
        try:
            data = await asyncio.to_thread(self._client().klines.get, self._symbol(symbol),
                                           period=sdk_period, count=request_limit, adjust="forward")
            rows = [KLine(timestamp=_parse_timestamp(Decimal(str(ts)) / 1000),
                          open=Decimal(str(data["open"][i])), high=Decimal(str(data["high"][i])),
                          low=Decimal(str(data["low"][i])), close=Decimal(str(data["close"][i])),
                          volume=int(Decimal(str(data.get("volume", [0] * len(data["timestamp"]))[i])) * 100))
                    for i, ts in enumerate(data["timestamp"])]
        except ProviderUnavailable:
            raise
        except (KeyError, TypeError, ValueError, ArithmeticError, PermissionError) as exc:
            raise ProviderUnavailable("quantdash returned invalid kline") from exc
        result = _aggregate_two_hour(rows) if period == Period.HOUR_2 else rows
        if not result:
            raise ProviderUnavailable("quantdash kline is empty")
        return result[-limit:]


class TencentSinaProvider(PublicHttpProvider):
    """Last-resort provider: Tencent quote/day bars and Sina minute bars."""

    code = "tencent-sina"

    async def quote(self, symbol: str) -> Quote:
        _validate_symbol(symbol)
        response = await self._get(f"https://qt.gtimg.cn/q={_market_prefix(symbol)}{symbol}")
        try:
            values = response.content.decode("gbk").split('="', 1)[1].split("~")
            price, previous = Decimal(values[3]), Decimal(values[4])
            observed = _parse_timestamp(values[30])
            return Quote(symbol=symbol, price=price,
                         changePercent=(price - previous) / previous * 100,
                         volume=int(Decimal(values[6])), amount=Decimal(values[37]) * 10000,
                         observedAt=observed)
        except (IndexError, ValueError, TypeError, ArithmeticError) as exc:
            raise ProviderUnavailable("tencent returned invalid quote") from exc

    async def klines(self, symbol: str, period: Period, limit: int) -> list[KLine]:
        _validate_symbol(symbol)
        if period == Period.DAY_1:
            return await self._tencent_day(symbol, limit)
        scale = {Period.MIN_5: 5, Period.MIN_15: 15, Period.HOUR_2: 60}[period]
        request_limit = limit * 2 if period == Period.HOUR_2 else limit
        response = await self._get(
            "https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/"
            "CN_MarketData.getKLineData",
            params={"symbol": f"{_market_prefix(symbol)}{symbol}", "scale": scale,
                    "datalen": request_limit})
        try:
            rows = [KLine(timestamp=_parse_timestamp(row["day"]), open=Decimal(row["open"]),
                          high=Decimal(row["high"]), low=Decimal(row["low"]),
                          close=Decimal(row["close"]), volume=int(Decimal(row["volume"])))
                    for row in response.json()]
        except (KeyError, TypeError, ValueError, ArithmeticError) as exc:
            raise ProviderUnavailable("sina returned invalid kline") from exc
        result = _aggregate_two_hour(rows) if period == Period.HOUR_2 else rows
        if not result:
            raise ProviderUnavailable("sina kline is empty")
        return result[-limit:]

    async def _tencent_day(self, symbol: str, limit: int) -> list[KLine]:
        prefixed = f"{_market_prefix(symbol)}{symbol}"
        response = await self._get("https://web.ifzq.gtimg.cn/appstock/app/fqkline/get",
                                   params={"param": f"{prefixed},day,,,{limit},qfq"})
        try:
            data = response.json()["data"][prefixed]
            raw = data.get("qfqday") or data.get("day") or []
            rows = [KLine(timestamp=_parse_timestamp(row[0]), open=Decimal(row[1]),
                          close=Decimal(row[2]), high=Decimal(row[3]), low=Decimal(row[4]),
                          volume=int(Decimal(row[5]) * 100)) for row in raw]
        except (KeyError, TypeError, ValueError, ArithmeticError) as exc:
            raise ProviderUnavailable("tencent returned invalid kline") from exc
        if not rows:
            raise ProviderUnavailable("tencent kline is empty")
        return rows[-limit:]


class TushareProvider(MarketDataProvider):
    """Optional historical K-line fallback backed by the shared Tushare initializer."""

    code = "tushare"
    FREQUENCIES = {Period.MIN_5: "5min", Period.MIN_15: "15min",
                   Period.HOUR_2: "60min", Period.DAY_1: "D"}

    def __init__(self, client_factory=create_tushare_client, bar_fetcher=fetch_pro_bar):
        self.client_factory = client_factory
        self.bar_fetcher = bar_fetcher

    async def quote(self, symbol: str) -> Quote:
        raise ProviderCapabilityUnsupported(
            "tushare historical data cannot replace a real-time quote")

    async def klines(self, symbol: str, period: Period, limit: int) -> list[KLine]:
        _validate_symbol(symbol)
        request_limit = limit * 2 if period == Period.HOUR_2 else limit
        try:
            pro = self.client_factory()
            frame = await asyncio.to_thread(
                self.bar_fetcher, pro, ts_code=QuantDashProvider._symbol(symbol),
                freq=self.FREQUENCIES[period], adj="qfq", limit=request_limit,
            )
            records = frame.to_dict("records") if frame is not None else []
            rows = [KLine(
                timestamp=_parse_timestamp(row.get("trade_time") or row["trade_date"]),
                open=Decimal(str(row["open"])), high=Decimal(str(row["high"])),
                low=Decimal(str(row["low"])), close=Decimal(str(row["close"])),
                volume=int(Decimal(str(row.get("vol", 0))) * 100),
            ) for row in records]
        except TushareConfigurationError as exc:
            raise ProviderNotConfigured("tushare is not configured") from exc
        except (KeyError, TypeError, ValueError, ArithmeticError, RuntimeError) as exc:
            raise ProviderUnavailable("tushare returned unavailable kline") from exc
        rows.sort(key=lambda row: row.timestamp)
        result = _aggregate_two_hour(rows) if period == Period.HOUR_2 else rows
        if not result:
            raise ProviderUnavailable("tushare kline is empty")
        return result[-limit:]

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
