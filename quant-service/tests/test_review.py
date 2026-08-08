import unittest
from decimal import Decimal

from app.review import DailyReviewEngine, DailyReviewFacts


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
        self.assertEqual("daily-review-v1", result["promptVersion"])

    def test_same_facts_produce_same_review(self):
        facts = DailyReviewFacts(reviewDate="2026-08-08", tradeCount=0, buyAmount=0, sellAmount=0,
                                 totalFee=0, plannedTradeCount=0, holdingCount=0,
                                 holdingMarketValue=0, holdingProfitLoss=0)
        engine = DailyReviewEngine()
        self.assertEqual(engine.generate(facts), engine.generate(facts))


if __name__ == "__main__":
    unittest.main()
