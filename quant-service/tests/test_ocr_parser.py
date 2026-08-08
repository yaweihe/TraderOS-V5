import unittest

from app.ocr import OcrLine, TradeScreenshotParser


def line(text, confidence=0.97, x=20, y=20):
    return OcrLine(text=text, confidence=confidence, x=x, y=y)


class TradeScreenshotParserTest(unittest.TestCase):
    def test_market_and_trade_pages_are_merged(self):
        market = [line("示例科技", y=10), line("688888 融 沪股通", y=30), line("分时", y=50)]
        trade = [
            line("示例科技", y=10), line("交易记录", y=100), line("建仓", y=120),
            line("2026-08-07 09:34:48", y=140), line("价格", x=20, y=160), line("210.770", x=220, y=160),
            line("金额", x=400, y=160), line("42154.00", x=600, y=160), line("数量", x=20, y=220), line("200", x=220, y=220),
            line("费用", x=400, y=220), line("5.42", x=600, y=220),
        ]
        result = TradeScreenshotParser().parse([market, trade])
        self.assertEqual("READY", result["status"])
        self.assertTrue(result["autoSaveEligible"])
        self.assertEqual("BUY", result["fields"]["side"])
        self.assertEqual("688888", result["fields"]["symbol"])

    def test_market_page_alone_never_creates_trade(self):
        result = TradeScreenshotParser().parse([[line("示例科技"), line("688888"), line("分时")]])
        self.assertEqual("NEEDS_CONFIRMATION", result["status"])
        self.assertFalse(result["autoSaveEligible"])

    def test_trade_detail_ignores_chart_sell_marker_and_reads_same_row_values(self):
        trade = [
            line("光迅科技", x=400, y=80), line("卖出", x=700, y=700),
            line("交易记录", x=20, y=1500), line("建仓", x=30, y=1600),
            line("2026-08-07 14:04:26", x=120, y=1600),
            line("价格", x=30, y=1700), line("193.040", x=330, y=1695),
            line("金额", x=500, y=1700), line("38608.00", x=780, y=1698),
            line("数量", x=30, y=1780), line("200", x=330, y=1778),
            line("费用", x=500, y=1780), line("5.39", x=780, y=1776),
        ]
        result = TradeScreenshotParser().parse([trade])
        self.assertEqual("BUY", result["fields"]["side"])
        self.assertEqual("193.040", result["fields"]["price"])
        self.assertEqual("38608.00", result["fields"]["amount"])
        self.assertEqual("200", result["fields"]["quantity"])
        self.assertEqual("5.39", result["fields"]["fee"])

    def test_volume_number_is_not_used_as_symbol(self):
        trade = [line("光迅科技", y=80), line("交易记录", y=1500), line("建仓", y=1600), line("699800", y=1300)]
        result = TradeScreenshotParser().parse([trade])
        self.assertIsNone(result["fields"]["symbol"])
        self.assertEqual("光迅科技", result["fields"]["name"])


if __name__ == "__main__":
    unittest.main()
