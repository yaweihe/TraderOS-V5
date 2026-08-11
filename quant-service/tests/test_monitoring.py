import unittest

from app.alerts import AlertEventTracker, MarketDataAlertEvaluator
from app.models import Period
from app.monitoring import MarketDataMonitor
from app.operational_state import InMemoryOperationalStateStore
from app.providers import FixtureProvider
from app.service import MarketDataService


class MarketDataMonitorTest(unittest.IsolatedAsyncioTestCase):
    async def test_scan_bypasses_cache_and_records_open_then_recovered_events(self):
        primary = FixtureProvider("primary", {"000002"})
        service = MarketDataService(
            [primary, FixtureProvider("secondary")], ttl_seconds=60,
            circuit_failure_threshold=5)
        evaluator = MarketDataAlertEvaluator(
            min_attempts=1, warning_success_rate=0.4, critical_success_rate=0.2)
        tracker = AlertEventTracker()
        monitor = MarketDataMonitor(
            service, evaluator, tracker, ["000002"], [Period.DAY_1], 30, 2)

        first = await monitor.scan_once()
        self.assertEqual(2, first["checks"])
        self.assertEqual("CRITICAL", first["alertStatus"])
        self.assertTrue(all(item["status"] == "OPEN" for item in first["transitions"]))

        primary.fail_symbols.clear()
        second = await monitor.scan_once()
        self.assertEqual("OK", second["alertStatus"])
        self.assertTrue(all(item["status"] == "RECOVERED"
                            for item in second["transitions"]))
        self.assertEqual(4, len(tracker.snapshot()["history"]))

        primary_quote = next(row for row in service.metrics_snapshot()["providers"]
                             if row["provider"] == "primary"
                             and row["capability"] == "quote")
        self.assertEqual(2, primary_quote["attempts"])

    async def test_scan_state_is_restored_by_new_monitor(self):
        store = InMemoryOperationalStateStore()
        first_service = MarketDataService([FixtureProvider("primary")], ttl_seconds=0)
        evaluator = MarketDataAlertEvaluator(min_attempts=1)
        first_tracker = AlertEventTracker()
        first_monitor = MarketDataMonitor(
            first_service, evaluator, first_tracker, ["000001"], [Period.DAY_1],
            state_store=store)
        await first_monitor.scan_once()

        second_service = MarketDataService([FixtureProvider("primary")], ttl_seconds=0)
        second_tracker = AlertEventTracker()
        second_monitor = MarketDataMonitor(
            second_service, evaluator, second_tracker, ["000001"], [Period.DAY_1],
            state_store=store)

        self.assertTrue(await second_monitor.restore())
        restored = second_service.metrics_snapshot()["providers"]
        self.assertEqual(2, sum(row["attempts"] for row in restored))
        self.assertEqual(first_tracker.snapshot(), second_tracker.snapshot())


if __name__ == "__main__":
    unittest.main()
