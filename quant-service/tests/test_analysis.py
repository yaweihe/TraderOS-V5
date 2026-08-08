import unittest

from app.analysis import AnalysisEngine, AnalysisRequest, SAMPLE_STRATEGY, StrategySpec, validate_strategy
from app.providers import FixtureProvider
from app.service import MarketDataService


class AnalysisEngineTest(unittest.IsolatedAsyncioTestCase):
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
