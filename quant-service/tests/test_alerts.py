import unittest

from app.alerts import MarketDataAlertEvaluator


class MarketDataAlertEvaluatorTest(unittest.TestCase):
    def test_low_success_rate_and_latency_generate_warnings(self):
        metrics = {"providers": [{
            "provider": "eastmoney", "capability": "quote", "attempts": 10,
            "successRate": 0.5, "averageLatencyMs": 2500,
        }]}
        result = MarketDataAlertEvaluator().evaluate(metrics, [])
        self.assertEqual("WARNING", result["status"])
        self.assertEqual({"LOW_SUCCESS_RATE", "HIGH_AVERAGE_LATENCY"},
                         {item["code"] for item in result["alerts"]})

    def test_open_circuit_is_critical_without_minimum_attempts(self):
        status = [{"provider": "eastmoney", "capabilities": {
            "klines:5m": {"state": "OPEN", "retryAfterSeconds": 30}
        }}]
        result = MarketDataAlertEvaluator().evaluate({"providers": []}, status)
        self.assertEqual("CRITICAL", result["status"])
        self.assertEqual("CIRCUIT_OPEN", result["alerts"][0]["code"])

    def test_small_sample_and_unsupported_capabilities_do_not_alert(self):
        metrics = {"providers": [{
            "provider": "tonghuashun", "capability": "quote", "attempts": 0,
            "successRate": None, "averageLatencyMs": 0, "unsupportedSkips": 20,
        }]}
        result = MarketDataAlertEvaluator().evaluate(metrics, [])
        self.assertEqual("OK", result["status"])
        self.assertEqual([], result["alerts"])


if __name__ == "__main__":
    unittest.main()
