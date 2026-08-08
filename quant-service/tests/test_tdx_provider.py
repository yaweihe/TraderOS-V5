import json
import unittest
from datetime import datetime, timedelta, timezone

import httpx

from app.models import Period
from app.providers import FixtureProvider, TdxProvider
from app.service import MarketDataService


def response(payload: dict) -> httpx.Response:
    return httpx.Response(200, content=json.dumps(payload).encode(), headers={"content-type": "application/json"})


class TdxProviderTest(unittest.IsolatedAsyncioTestCase):
    async def test_quote_normalizes_price_and_volume_units(self):
        observed = int(datetime.now(timezone.utc).timestamp())

        async def handler(request: httpx.Request) -> httpx.Response:
            return response({"code": 0, "data": [{
                "Code": "000001", "K": {"Close": 10890, "Last": 10810},
                "TotalHand": 1234, "Amount": 1344000, "ServerTime": str(observed),
            }]})

        provider = TdxProvider("http://tdx.test", transport=httpx.MockTransport(handler))
        quote = await provider.quote("000001")
        self.assertEqual("10.89", str(quote.price))
        self.assertEqual(123400, quote.volume)
        self.assertAlmostEqual(0.7401, float(quote.changePercent), places=4)

    async def test_two_hour_kline_is_aggregated_without_crossing_dates(self):
        rows = [
            {"Time": "2026-08-07 10:30:00", "Open": 10000, "High": 10200, "Low": 9900,
             "Close": 10100, "Volume": 10},
            {"Time": "2026-08-07 11:30:00", "Open": 10100, "High": 10300, "Low": 10000,
             "Close": 10200, "Volume": 20},
            {"Time": "2026-08-07 14:00:00", "Open": 10200, "High": 10400, "Low": 10100,
             "Close": 10300, "Volume": 30},
            {"Time": "2026-08-07 15:00:00", "Open": 10300, "High": 10500, "Low": 10200,
             "Close": 10400, "Volume": 40},
        ]

        async def handler(request: httpx.Request) -> httpx.Response:
            self.assertEqual("hour", request.url.params["type"])
            return response({"code": 0, "data": {"List": list(reversed(rows))}})

        provider = TdxProvider("http://tdx.test", transport=httpx.MockTransport(handler))
        result = await provider.klines("000001", Period.HOUR_2, 2)
        self.assertEqual(2, len(result))
        self.assertEqual("10", str(result[0].open))
        self.assertEqual("10.2", str(result[0].close))
        self.assertEqual(3000, result[0].volume)
        self.assertEqual(15, result[1].timestamp.hour)

    async def test_invalid_tdx_response_falls_back_with_evidence(self):
        async def handler(request: httpx.Request) -> httpx.Response:
            return response({"code": 1, "message": "upstream failure"})

        service = MarketDataService([
            TdxProvider("http://tdx.test", transport=httpx.MockTransport(handler)),
            FixtureProvider("fixture-fallback"),
        ])
        result = await service.quote("000001")
        self.assertEqual("fixture-fallback", result.evidence.source)
        self.assertTrue(result.evidence.fallbackUsed)
        self.assertIn("provider_failed:tdx-community", result.quality.flags)

    async def test_stale_data_cannot_authorize_a_decision(self):
        observed = int((datetime.now(timezone.utc) - timedelta(days=2)).timestamp())

        async def handler(request: httpx.Request) -> httpx.Response:
            return response({"code": 0, "data": [{
                "Code": "000001", "K": {"Close": 10890, "Last": 10810},
                "TotalHand": 10, "Amount": 10890, "ServerTime": str(observed),
            }]})

        service = MarketDataService([
            TdxProvider("http://tdx.test", transport=httpx.MockTransport(handler)),
        ])
        result = await service.quote("000001")
        self.assertTrue(result.evidence.stale)
        self.assertFalse(result.quality.decisionAllowed)
        self.assertIn("stale_data", result.quality.flags)


if __name__ == "__main__":
    unittest.main()
