import unittest
from datetime import datetime, timedelta, timezone

from app.models import Period
from app.providers import FixtureProvider, ProviderUnavailable
from app.service import MarketDataService, _freshness


CN_TZ = timezone(timedelta(hours=8))


class MarketDataServiceTest(unittest.IsolatedAsyncioTestCase):
    def test_previous_completed_daily_bar_is_fresh_during_market_session(self):
        observed = datetime(2026, 8, 10, 15, 0, tzinfo=CN_TZ)
        market_session = datetime(2026, 8, 11, 14, 0, tzinfo=CN_TZ)

        self.assertEqual(1.0, _freshness(observed, market_session, "klines:1d"))
        self.assertLess(_freshness(observed, market_session, "quote"), 0.5)

    def test_previous_daily_bar_becomes_stale_after_close_grace_period(self):
        observed = datetime(2026, 8, 10, 15, 0, tzinfo=CN_TZ)
        after_close = datetime(2026, 8, 11, 15, 6, tzinfo=CN_TZ)

        self.assertLess(_freshness(observed, after_close, "klines:1d"), 0.5)

    async def test_primary_provider(self):
        service = MarketDataService([FixtureProvider("primary"), FixtureProvider("secondary")])
        result = await service.quote("000001")
        self.assertEqual("primary", result.evidence.source)
        self.assertFalse(result.evidence.fallbackUsed)
        self.assertTrue(result.quality.decisionAllowed)

    async def test_fallback_keeps_quality_evidence(self):
        service = MarketDataService([
            FixtureProvider("primary", {"000002"}),
            FixtureProvider("secondary"),
        ])
        result = await service.klines("000002", Period.DAY_1, 20)
        self.assertEqual("secondary", result.evidence.source)
        self.assertTrue(result.evidence.fallbackUsed)
        self.assertIn("provider_failed:primary", result.quality.flags)
        self.assertEqual(20, len(result.data))

    async def test_circuit_opens_after_consecutive_capability_failures(self):
        class CountingFixture(FixtureProvider):
            calls = 0

            async def quote(self, symbol):
                self.calls += 1
                return await super().quote(symbol)

        primary = CountingFixture("primary", {"000002"})
        service = MarketDataService(
            [primary, FixtureProvider("secondary")], ttl_seconds=0,
            circuit_failure_threshold=2, circuit_cooldown_seconds=60,
        )
        await service.quote("000002")
        await service.quote("000002")
        result = await service.quote("000002")
        self.assertEqual(2, primary.calls)
        self.assertIn("provider_circuit_open:primary:quote", result.quality.flags)
        self.assertEqual("OPEN", service.provider_status()[0]["capabilities"]["quote"]["state"])

    async def test_quote_circuit_does_not_block_daily_bars(self):
        service = MarketDataService(
            [FixtureProvider("primary", {"000002"}), FixtureProvider("secondary")],
            ttl_seconds=0, circuit_failure_threshold=1,
        )
        await service.quote("000002")
        result = await service.klines("000001", Period.DAY_1, 2)
        self.assertEqual("primary", result.evidence.source)

    async def test_quality_report_keeps_partial_capability_failures(self):
        class PartialFixture(FixtureProvider):
            async def klines(self, symbol, period, limit):
                if period == Period.MIN_15:
                    raise ProviderUnavailable("15m unavailable")
                return await super().klines(symbol, period, limit)

        service = MarketDataService([PartialFixture("partial")])

        report = await service.quality_report("000001")

        rows = {row["capability"]: row for row in report["capabilities"]}
        self.assertEqual("AVAILABLE", rows["quote"]["status"])
        self.assertEqual("UNAVAILABLE", rows["klines:15m"]["status"])
        self.assertEqual("UPSTREAM_UNAVAILABLE", rows["klines:15m"]["error"])
        self.assertFalse(report["decisionAllowed"])


if __name__ == "__main__":
    unittest.main()
