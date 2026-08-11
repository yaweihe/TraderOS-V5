import json
import unittest
from datetime import datetime, timezone

import httpx

from app.models import Period
from app.providers import (EastmoneyProvider, ProviderUnavailable, TencentSinaProvider,
                           TonghuashunProvider, TushareProvider)
from app.service import MarketDataService


def json_response(payload: object) -> httpx.Response:
    return httpx.Response(200, content=json.dumps(payload).encode())


class PublicProviderTest(unittest.IsolatedAsyncioTestCase):
    async def test_eastmoney_quote_normalizes_units(self):
        observed = int(datetime.now(timezone.utc).timestamp())

        async def handler(_: httpx.Request) -> httpx.Response:
            return json_response({"data": {"f43": 1119, "f60": 1111, "f47": 1234,
                                            "f48": 1380846, "f59": 2, "f86": observed}})

        quote = await EastmoneyProvider(transport=httpx.MockTransport(handler)).quote("000001")
        self.assertEqual("11.19", str(quote.price))
        self.assertEqual(123400, quote.volume)
        self.assertEqual(datetime.fromtimestamp(observed, timezone.utc).year, quote.observedAt.year)

    async def test_eastmoney_quote_uses_etf_price_precision(self):
        observed = int(datetime.now(timezone.utc).timestamp())

        async def handler(_: httpx.Request) -> httpx.Response:
            return json_response({"data": {"f43": 1098, "f60": 1090, "f47": 1234,
                                            "f48": 1354932, "f59": 3, "f86": observed}})

        quote = await EastmoneyProvider(transport=httpx.MockTransport(handler)).quote("588060")
        self.assertEqual("1.098", str(quote.price))
        self.assertAlmostEqual(0.7339449541, float(quote.changePercent))

    async def test_tonghuashun_day_bar_is_parsed(self):
        async def handler(_: httpx.Request) -> httpx.Response:
            payload = {"data": "20260807,10.00,10.50,9.90,10.20,123400"}
            return httpx.Response(200, text=f"callback({json.dumps(payload)})")

        rows = await TonghuashunProvider(transport=httpx.MockTransport(handler)).klines(
            "000001", Period.DAY_1, 1)
        self.assertEqual("10.20", str(rows[0].close))
        self.assertEqual(123400, rows[0].volume)

    async def test_sina_hour_bars_are_aggregated_to_two_hours(self):
        payload = [
            {"day": "2026-08-07 10:30:00", "open": "10", "high": "11",
             "low": "9", "close": "10.5", "volume": "100"},
            {"day": "2026-08-07 11:30:00", "open": "10.5", "high": "12",
             "low": "10", "close": "11.5", "volume": "200"},
        ]

        async def handler(_: httpx.Request) -> httpx.Response:
            return json_response(payload)

        rows = await TencentSinaProvider(transport=httpx.MockTransport(handler)).klines(
            "000001", Period.HOUR_2, 1)
        self.assertEqual("10", str(rows[0].open))
        self.assertEqual("11.5", str(rows[0].close))
        self.assertEqual(300, rows[0].volume)

    async def test_capability_fallback_is_visible(self):
        async def handler(request: httpx.Request) -> httpx.Response:
            self.assertIn("push2his.eastmoney.com", request.url.host)
            return json_response({"data": {"klines": [
                "2026-08-07 15:00:00,10,10.2,10.4,9.9,100"
            ]}})

        service = MarketDataService([
            TonghuashunProvider(transport=httpx.MockTransport(handler)),
            EastmoneyProvider(transport=httpx.MockTransport(handler)),
        ])
        result = await service.klines("000001", Period.MIN_5, 1)
        self.assertEqual("eastmoney", result.evidence.source)
        self.assertIn("provider_unsupported:tonghuashun:klines:5m", result.quality.flags)

    async def test_tushare_uses_initialized_client_and_normalizes_bars(self):
        captured = {}

        class Frame:
            def to_dict(self, orientation):
                self.orientation = orientation
                return [{"trade_time": "2026-08-07 15:00:00", "open": 10,
                         "high": 11, "low": 9, "close": 10.5, "vol": 123}]

        def fetcher(pro, **kwargs):
            captured.update(kwargs)
            return Frame()

        rows = await TushareProvider(lambda: object(), fetcher).klines(
            "920510", Period.MIN_5, 1)
        self.assertEqual("920510.BJ", captured["ts_code"])
        self.assertEqual("5min", captured["freq"])
        self.assertEqual(12300, rows[0].volume)

    async def test_tushare_without_configuration_enters_fallback(self):
        provider = TushareProvider(lambda: (_ for _ in ()).throw(
            RuntimeError("not configured")))
        with self.assertRaises(ProviderUnavailable):
            await provider.klines("000001", Period.DAY_1, 1)


if __name__ == "__main__":
    unittest.main()
