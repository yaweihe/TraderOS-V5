import unittest
from decimal import Decimal

from app.review import DailyReviewEngine, DailyReviewFacts, ReviewBar, ReviewTrade


class DailyReviewEngineTest(unittest.TestCase):
    def test_unplanned_trade_is_traceable(self):
        facts = DailyReviewFacts(reviewDate="2026-08-08", tradeCount=2, buyAmount=Decimal("1000"),
                                 sellAmount=Decimal("0"), totalFee=Decimal("5"), plannedTradeCount=1,
                                 holdingCount=1, holdingMarketValue=Decimal("1000"),
                                 holdingProfitLoss=Decimal("-10"))
        result = DailyReviewEngine().generate(facts)
        self.assertEqual("COMPLETED", result["status"])
        self.assertTrue(any(item["category"] == "纪律" for item in result["findings"]))
        self.assertIn("tradeCount", result["factRefs"])
        self.assertEqual("daily-review-v2", result["promptVersion"])

    def test_same_facts_produce_same_review(self):
        facts = DailyReviewFacts(reviewDate="2026-08-08", tradeCount=0, buyAmount=0, sellAmount=0,
                                 totalFee=0, plannedTradeCount=0, holdingCount=0,
                                 holdingMarketValue=0, holdingProfitLoss=0)
        engine = DailyReviewEngine()
        self.assertEqual(engine.generate(facts), engine.generate(facts))

    def test_normal_and_reverse_t_are_paired_with_allocated_fees(self):
        trades = [
            ReviewTrade(symbol="000001", name="示例", side="BUY", price="10", quantity=100,
                        fee="5", tradedAt="2026-08-08T09:35:00"),
            ReviewTrade(symbol="000001", name="示例", side="SELL", price="11", quantity=100,
                        fee="6", tradedAt="2026-08-08T10:00:00"),
            ReviewTrade(symbol="000002", name="示例二", side="SELL", price="20", quantity=200,
                        fee="8", tradedAt="2026-08-08T09:40:00"),
            ReviewTrade(symbol="000002", name="示例二", side="BUY", price="19", quantity=100,
                        fee="3", tradedAt="2026-08-08T10:10:00"),
        ]
        facts = DailyReviewFacts(reviewDate="2026-08-08", tradeCount=4, buyAmount=2900,
                                 sellAmount=5100, totalFee=22, plannedTradeCount=4,
                                 holdingCount=0, holdingMarketValue=0, holdingProfitLoss=0, trades=trades)
        result = DailyReviewEngine().generate(facts)
        self.assertEqual(["NORMAL_T", "REVERSE_T"], [item["type"] for item in result["tradePairs"]])
        self.assertEqual("89.00", result["tradePairs"][0]["netProfit"])
        self.assertEqual("93.00", result["tradePairs"][1]["netProfit"])
        self.assertEqual("182.00", result["metrics"]["tNetProfit"])
        self.assertEqual("100", result["unmatchedTrades"][0]["quantity"])

    def test_timing_flags_failed_chase_and_scores_operation(self):
        trade = ReviewTrade(symbol="000001", name="示例", side="BUY", price="10.90", quantity=100,
                            fee="5", tradedAt="2026-08-08T09:45:00", tradePlanId=1)
        bars = [
            ReviewBar(timestamp="2026-08-08T09:30:00", high="10.1", low="9.8", close="10"),
            ReviewBar(timestamp="2026-08-08T09:40:00", high="10.9", low="10", close="10.8"),
            ReviewBar(timestamp="2026-08-08T10:00:00", high="10.8", low="10.2", close="10.3"),
        ]
        facts = DailyReviewFacts(reviewDate="2026-08-08", tradeCount=1, buyAmount=1090,
                                 sellAmount=0, totalFee=5, plannedTradeCount=1,
                                 holdingCount=1, holdingMarketValue=1030, holdingProfitLoss=-65,
                                 trades=[trade], marketBars={"000001": bars})
        result = DailyReviewEngine().generate(facts)
        self.assertEqual("CHASE_FAILED", result["timingAnalysis"][0]["label"])
        self.assertIsInstance(result["operationScore"]["total"], int)
        self.assertTrue(any(item["category"] == "追涨" for item in result["findings"]))


if __name__ == "__main__":
    unittest.main()
