import unittest

from app.analysis import (AnalysisEngine, AnalysisRequest, SAMPLE_STRATEGY, StrategySpec,
                          ma_proximity, ma_spread, price_to_sma, validate_strategy, volume_ratio)
from app.models import KLine
from decimal import Decimal
from datetime import datetime, timedelta
from app.providers import FixtureProvider
from app.service import MarketDataService


class AnalysisEngineTest(unittest.IsolatedAsyncioTestCase):
    def test_generic_moving_average_plugins_are_normalized(self):
        rows = [KLine(timestamp=datetime(2026, 1, 1) + timedelta(days=index),
                      open=Decimal(index + 1), high=Decimal(index + 1), low=Decimal(index + 1),
                      close=Decimal(index + 1), volume=100 + index) for index in range(30)]
        self.assertGreater(price_to_sma(rows, {"window": 5}, {}), 0)
        self.assertEqual(abs(price_to_sma(rows, {"window": 5}, {})), ma_proximity(rows, {"window": 5}, {}))
        self.assertGreater(ma_spread(rows, {"fastWindow": 5, "slowWindow": 20}, {}), 0)
        self.assertGreater(volume_ratio(rows, {"window": 20}, {}), 1)

    async def test_sample_strategy_is_deterministic_and_explainable(self):
        engine = AnalysisEngine(MarketDataService([FixtureProvider("primary")], ttl_seconds=60))
        request = AnalysisRequest(symbol="000001", strategy=SAMPLE_STRATEGY)

        first = await engine.analyze(request)
        second = await engine.analyze(request)

        self.assertEqual(first["score"], second["score"])
        self.assertEqual("COMPLETED", first["status"])
        self.assertEqual(4, len(first["explanation"]))
        self.assertEqual(4, len(first["multiTimeframe"]))

    async def test_fallback_is_preserved_in_evidence(self):
        engine = AnalysisEngine(MarketDataService([
            FixtureProvider("primary", {"000002"}), FixtureProvider("secondary")
        ]))
        result = await engine.analyze(AnalysisRequest(symbol="000002", strategy=SAMPLE_STRATEGY))
        self.assertTrue(all(item["fallbackUsed"] for item in result["dataEvidence"]))

    def test_cycle_is_rejected(self):
        strategy = StrategySpec.model_validate({
            "key": "cycle", "version": 1,
            "indicators": [
                {"id": "a", "plugin": "sma", "dependsOn": ["b"]},
                {"id": "b", "plugin": "sma", "dependsOn": ["a"]},
            ],
            "dimensions": [{"id": "x", "weight": 1, "components": [
                {"indicator": "a", "transform": {"min": 0, "max": 1}}
            ]}],
        })
        self.assertIn("indicator dependency cycle detected", validate_strategy(strategy))

    def test_rule_dsl_accepts_whitelist_and_rejects_dynamic_actions(self):
        valid = SAMPLE_STRATEGY.model_copy(update={"rules": [{
            "id": "quality-gate", "priority": 100,
            "when": {"all": [
                {"fact": "quality.overall", "op": "lt", "value": 0.65},
                {"fact": "quality.quote", "op": "exists"},
            ]},
            "then": [{"action": "block_conclusion", "reason": "insufficient_data"}],
        }]})
        self.assertEqual([], validate_strategy(valid))

        invalid = SAMPLE_STRATEGY.model_copy(update={"rules": [{
            "id": "unsafe", "priority": 1,
            "when": {"fact": "score", "op": "eval", "value": "__import__('os')"},
            "then": [{"action": "run_script"}],
        }]})
        errors = validate_strategy(invalid)
        self.assertTrue(any("op is unsupported" in error for error in errors))
        self.assertTrue(any("action is unsupported" in error for error in errors))


if __name__ == "__main__":
    unittest.main()
