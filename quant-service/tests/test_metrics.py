import unittest

from app.providers import FixtureProvider, QuantDashProvider, TonghuashunProvider
from app.service import MarketDataService


def metric(snapshot, provider, capability):
    return next(row for row in snapshot["providers"]
                if row["provider"] == provider and row["capability"] == capability)


class MarketDataMetricsTest(unittest.IsolatedAsyncioTestCase):
    async def test_rate_limit_wait_is_exposed_separately_from_provider_latency(self):
        class WaitingLimiter:
            async def wait(self, provider):
                return 25.0

            def status(self):
                return {"enabled": True}

        service = MarketDataService(
            [FixtureProvider("primary")], ttl_seconds=0,
            rate_limiter=WaitingLimiter())
        await service.quote("000001")

        row = metric(service.metrics_snapshot(), "primary", "quote")
        self.assertEqual(1, row["rateLimitWaits"])
        self.assertEqual(25.0, row["rateLimitWaitMs"])

    async def test_fallback_records_attempts_success_rate_and_latency(self):
        service = MarketDataService([
            FixtureProvider("primary", {"000002"}), FixtureProvider("secondary")
        ], ttl_seconds=60)

        await service.quote("000002")
        snapshot = service.metrics_snapshot()
        primary = metric(snapshot, "primary", "quote")
        secondary = metric(snapshot, "secondary", "quote")

        self.assertEqual(1, primary["attempts"])
        self.assertEqual(0.0, primary["successRate"])
        self.assertEqual(1.0, secondary["successRate"])
        self.assertGreaterEqual(primary["totalLatencyMs"], 0)
        self.assertIsNotNone(primary["latencyP95Ms"])
        self.assertEqual(1, sum(primary["latencyBuckets"].values()))
        self.assertIsNotNone(secondary["lastAttemptAt"])

    async def test_cache_hit_does_not_count_as_upstream_attempt(self):
        service = MarketDataService([FixtureProvider("primary")], ttl_seconds=60)
        await service.quote("000001")
        await service.quote("000001")

        row = metric(service.metrics_snapshot(), "primary", "quote")
        self.assertEqual(1, row["attempts"])

    async def test_open_circuit_counts_skip_without_new_attempt(self):
        service = MarketDataService([
            FixtureProvider("primary", {"000002"}), FixtureProvider("secondary")
        ], ttl_seconds=0, circuit_failure_threshold=1, circuit_cooldown_seconds=60)
        await service.quote("000002")
        await service.quote("000002")

        row = metric(service.metrics_snapshot(), "primary", "quote")
        self.assertEqual(1, row["attempts"])
        self.assertEqual(1, row["circuitSkips"])

    async def test_unsupported_capability_is_not_counted_as_failure(self):
        service = MarketDataService([
            TonghuashunProvider(), FixtureProvider("secondary")
        ], ttl_seconds=0)
        await service.quote("000001")

        row = metric(service.metrics_snapshot(), "tonghuashun", "quote")
        self.assertEqual(0, row["attempts"])
        self.assertEqual(1, row["unsupportedSkips"])
        self.assertEqual(0, service.provider_status()[0]["capabilities"]["quote"][
            "consecutiveFailures"])

    async def test_optional_unconfigured_provider_does_not_alert_or_open_circuit(self):
        quantdash = QuantDashProvider()
        quantdash.api_key = ""
        service = MarketDataService([
            quantdash, FixtureProvider("secondary")
        ], ttl_seconds=0, circuit_failure_threshold=1)
        await service.quote("000001")

        row = metric(service.metrics_snapshot(), "quantdash", "quote")
        self.assertEqual(0, row["attempts"])
        self.assertEqual(1, row["notConfiguredSkips"])
        self.assertEqual("CLOSED", service.provider_status()[0]["capabilities"]["quote"]["state"])


if __name__ == "__main__":
    unittest.main()
