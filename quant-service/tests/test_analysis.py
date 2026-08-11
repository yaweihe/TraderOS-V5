import unittest

from app.analysis import (AnalysisEngine, AnalysisRequest, SAMPLE_STRATEGY, StrategySpec,
                          evaluate_rules, ma_proximity, ma_spread, price_to_sma,
                          validate_strategy, volume_ratio)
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

    async def test_saved_snapshot_replays_without_calling_market_provider(self):
        first = await AnalysisEngine(MarketDataService([FixtureProvider("primary")])).analyze(
            AnalysisRequest(symbol="000001", strategy=SAMPLE_STRATEGY))

        replay = await AnalysisEngine(MarketDataService([])).analyze(AnalysisRequest(
            symbol="000001", strategy=SAMPLE_STRATEGY, snapshot=first["_inputSnapshot"]))

        self.assertEqual(
            {key: value for key, value in first.items() if key != "_inputSnapshot"},
            {key: value for key, value in replay.items() if key != "_inputSnapshot"},
        )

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

    def test_high_priority_block_cannot_be_overridden_and_limits_take_minimum(self):
        rules = [
            {"id": "block", "priority": 100, "when": {"fact": "risk", "op": "gt", "value": 0.8},
             "then": [{"action": "block_conclusion", "reason": "high_risk"}]},
            {"id": "allow", "priority": 10, "when": {"fact": "trend", "op": "gt", "value": 0},
             "then": [{"action": "set_permission", "value": "PLAN_ALLOWED"},
                      {"action": "limit_position", "value": 20}]},
            {"id": "tighter", "priority": 5, "when": {"fact": "volatility", "op": "gt", "value": 0.1},
             "then": [{"action": "limit_position", "value": 8}]},
        ]
        result = evaluate_rules(rules, {"risk": 0.9, "trend": 0.1, "volatility": 0.2})
        self.assertEqual("BLOCKED", result["permission"])
        self.assertTrue(result["blocked"])
        self.assertEqual(8, result["positionLimitPct"])
        self.assertEqual([True, True, True], [item["matched"] for item in result["ruleExecutionTrace"]])


if __name__ == "__main__":
    unittest.main()
