import unittest

from app.ocr import OcrLine, TradeScreenshotParser


def line(text, confidence=0.97, x=20, y=20):
    return OcrLine(text=text, confidence=confidence, x=x, y=y)


class TradeScreenshotParserTest(unittest.TestCase):
    def test_market_and_trade_pages_are_merged(self):
        market = [line("示例科技", y=10), line("688888 融 沪股通", y=30), line("分时", y=50)]
        trade = [
            line("示例科技", y=10), line("交易记录", y=100), line("建仓", y=120),
            line("2026-08-07 09:34:48", y=140), line("价格", y=160), line("210.770", y=170),
            line("金额", y=190), line("42154.00", y=200), line("数量", y=220), line("200", y=230),
            line("费用", y=250), line("5.42", y=260),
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


if __name__ == "__main__":
    unittest.main()
