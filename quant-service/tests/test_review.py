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
        self.assertEqual("daily-review-v3", result["promptVersion"])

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

    def test_trade_amount_and_snapshot_position_are_in_timing_analysis(self):
        trade = ReviewTrade(symbol="300759", name="康龙化成", side="BUY", price="43.57", quantity=200,
                            fee="5.09", tradedAt="2026-08-07T10:25:51", tradePlanId=1,
                            plannedPositionPct="4", amount="8714", accountTotalAssets="380138.32",
                            accountPositionPct="2.2923", snapshotPositionPct="4.76",
                            positionDataQuality="ESTIMATED")
        facts = DailyReviewFacts(reviewDate="2026-08-07", tradeCount=1, buyAmount="8714", sellAmount=0,
                                 totalFee="5.09", plannedTradeCount=1, holdingCount=1,
                                 holdingMarketValue="18112", holdingProfitLoss="331.82", trades=[trade])
        result = DailyReviewEngine().generate(facts)
        timing = result["timingAnalysis"][0]
        self.assertEqual("8714.00", timing["amount"])
        self.assertEqual("2.2923", timing["accountPositionPct"])
        self.assertEqual("4.7600", timing["snapshotPositionPct"])
        self.assertEqual("PLAN_EXCEEDED", timing["positionLabel"])
        finding = next(item for item in result["findings"] if item["category"] == "仓位")
        self.assertEqual(1, len(finding["details"]))
        self.assertEqual("300759", finding["details"][0]["symbol"])
        self.assertEqual("PLAN_EXCEEDED", finding["details"][0]["positionLabel"])

    def test_position_thresholds_only_warn_above_thirty_percent(self):
        moderate = ReviewTrade(symbol="002281", name="示例一", side="BUY", price="10", quantity=100,
                               fee="5", tradedAt="2026-08-07T10:00:00", amount="1000",
                               accountPositionPct="10.1563", snapshotPositionPct="10.16")
        overweight = ReviewTrade(symbol="002282", name="示例二", side="BUY", price="31", quantity=100,
                                 fee="5", tradedAt="2026-08-07T11:00:00", amount="3100",
                                 accountPositionPct="31", snapshotPositionPct="31")
        facts = DailyReviewFacts(reviewDate="2026-08-07", tradeCount=2, buyAmount="4100", sellAmount=0,
                                 totalFee="10", plannedTradeCount=0, holdingCount=2,
                                 holdingMarketValue="4100", holdingProfitLoss=0,
                                 trades=[moderate, overweight])
        result = DailyReviewEngine().generate(facts)
        self.assertEqual("MODERATE_POSITION", result["timingAnalysis"][0]["positionLabel"])
        self.assertEqual("OVERWEIGHT_TRADE", result["timingAnalysis"][1]["positionLabel"])
        position_finding = next(item for item in result["findings"] if item["category"] == "仓位")
        self.assertEqual(["002282"], [item["symbol"] for item in position_finding["details"]])

    def test_screenshot_trade_sequence_keeps_local_times_and_reverse_t_order(self):
        trades = [
            ReviewTrade(symbol="000657", name="中钨高新", side="BUY", price="64.150", quantity=100,
                        fee="5.06", tradedAt="2026-08-07T09:32:26"),
            ReviewTrade(symbol="000657", name="中钨高新", side="BUY", price="64.520", quantity=100,
                        fee="5.06", tradedAt="2026-08-07T09:40:26"),
            ReviewTrade(symbol="000657", name="中钨高新", side="SELL", price="65.330", quantity=300,
                        fee="15.00", tradedAt="2026-08-07T10:15:40"),
            ReviewTrade(symbol="000657", name="中钨高新", side="BUY", price="67.010", quantity=100,
                        fee="5.07", tradedAt="2026-08-07T15:00:00"),
        ]
        facts = DailyReviewFacts(reviewDate="2026-08-07", tradeCount=4, buyAmount="19568",
                                 sellAmount="19599", totalFee="30.19", plannedTradeCount=0,
                                 holdingCount=0, holdingMarketValue=0, holdingProfitLoss=0, trades=trades)
        pairs = DailyReviewEngine().generate(facts)["tradePairs"]
        self.assertEqual(["NORMAL_T", "NORMAL_T", "REVERSE_T"], [item["type"] for item in pairs])
        self.assertEqual("2026-08-07T09:32:26", pairs[0]["buyTime"])
        self.assertEqual("2026-08-07T10:15:40", pairs[2]["sellTime"])
        self.assertEqual("2026-08-07T15:00:00", pairs[2]["buyTime"])

    def test_previous_day_latest_buy_is_matched_as_cross_day_trade(self):
        prior = [
            ReviewTrade(symbol="688825", name="长鑫科技", side="BUY", price="49", quantity=100,
                        fee="5", tradedAt="2026-08-05T09:35:36"),
            ReviewTrade(symbol="688825", name="长鑫科技", side="BUY", price="51.330", quantity=200,
                        fee="5.10", tradedAt="2026-08-06T14:10:47"),
        ]
        sell = ReviewTrade(symbol="688825", name="长鑫科技", side="SELL", price="52.930", quantity=200,
                           fee="10.40", tradedAt="2026-08-07T13:28:53")
        facts = DailyReviewFacts(reviewDate="2026-08-07", tradeCount=1, buyAmount=0,
                                 sellAmount="10586", totalFee="10.40", plannedTradeCount=0,
                                 holdingCount=1, holdingMarketValue=0, holdingProfitLoss=0,
                                 trades=[sell], priorTrades=prior)
        result = DailyReviewEngine().generate(facts)
        self.assertEqual(1, len(result["crossDayPairs"]))
        self.assertEqual("2026-08-06T14:10:47", result["crossDayPairs"][0]["buyTime"])
        self.assertEqual("304.50", result["crossDayPairs"][0]["netProfit"])

    def test_weekly_review_pairs_trades_across_days_inside_week(self):
        trades = [
            ReviewTrade(symbol="688825", name="长鑫科技", side="BUY", price="51.330", quantity=200,
                        fee="5.10", tradedAt="2026-08-06T14:10:47"),
            ReviewTrade(symbol="688825", name="长鑫科技", side="SELL", price="52.930", quantity=200,
                        fee="10.40", tradedAt="2026-08-07T13:28:53"),
        ]
        facts = DailyReviewFacts(reviewDate="2026-08-03", reviewEndDate="2026-08-09", reviewType="WEEKLY",
                                 tradeCount=2, buyAmount="10266", sellAmount="10586", totalFee="15.50",
                                 plannedTradeCount=0, holdingCount=0, holdingMarketValue=0,
                                 holdingProfitLoss=0, trades=trades)
        result = DailyReviewEngine().generate(facts)
        self.assertEqual("PERIOD_CROSS_DAY", result["tradePairs"][0]["type"])
        self.assertEqual(1, result["metrics"]["periodCrossDayCount"])
        self.assertIn("本周", result["summary"])


if __name__ == "__main__":
    unittest.main()
