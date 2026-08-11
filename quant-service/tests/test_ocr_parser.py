import unittest

from app.ocr import HoldingScreenshotParser, OcrLine, TradeScreenshotParser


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

    def test_beijing_exchange_920_symbol_is_recognized(self):
        market = [line("示例北交所", y=10), line("920510 京股", y=30), line("分时", y=50)]
        trade = [
            line("示例北交所", y=10), line("交易记录", y=100), line("买入", y=120),
            line("2026-08-07 10:00:00", x=100, y=120),
            line("价格", y=160), line("22.960", x=220, y=160),
            line("数量", y=195), line("100", x=220, y=195),
            line("费用", x=400, y=195), line("5.00", x=600, y=195),
        ]
        result = TradeScreenshotParser().parse([market, trade])
        self.assertEqual("920510", result["fields"]["symbol"])

    def test_multiple_trade_blocks_are_all_parsed(self):
        trade = [line("中钨高新", x=400, y=20), line("交易记录", x=20, y=100)]
        actions = [("买入", "15:00:00", "67.010", "100", "5.07"),
                   ("卖出", "10:15:40", "65.330", "-300", "15.00"),
                   ("买入", "09:40:26", "64.520", "100", "5.06"),
                   ("买入", "09:32:26", "64.150", "100", "5.06")]
        for index, (side, time, price, quantity, fee) in enumerate(actions):
            y = 140 + index * 120
            trade.extend([
                line(side, x=20, y=y), line(f"2026-08-07 {time}", x=100, y=y),
                line("价格", x=20, y=y + 40), line(price, x=220, y=y + 40),
                line("金额", x=400, y=y + 40), line("1000.00", x=600, y=y + 40),
                line("数量", x=20, y=y + 75), line(quantity, x=220, y=y + 75),
                line("费用" if side == "买入" else "税费", x=400, y=y + 75), line(fee, x=600, y=y + 75),
            ])
        result = TradeScreenshotParser().parse([trade])
        self.assertEqual(4, len(result["trades"]))
        self.assertEqual(["BUY", "SELL", "BUY", "BUY"], [item["side"] for item in result["trades"]])
        self.assertEqual("300", result["trades"][1]["quantity"])

    def test_four_pages_are_grouped_into_two_symbols(self):
        kang_market = [line("康龙化成", y=20), line("300759 深股通", y=40), line("分时", y=60)]
        kang_trade = [line("康龙化成", y=20), line("交易记录", y=100)]
        for index, (action, time, price) in enumerate((("买入", "15:00:00", "45.280"),
                                                       ("建仓", "10:25:51", "43.570"))):
            y = 140 + index * 120
            kang_trade.extend([line(action, y=y), line(f"2026-08-07 {time}", x=100, y=y),
                               line("价格", y=y + 40), line(price, x=220, y=y + 40),
                               line("金额", x=400, y=y + 40), line("9000", x=600, y=y + 40),
                               line("数量", y=y + 75), line("200", x=220, y=y + 75),
                               line("费用", x=400, y=y + 75), line("5.09", x=600, y=y + 75)])
        changxin_market = [line("长鑫科技", y=20), line("688825 沪股通", y=40), line("分时", y=60)]
        changxin_trade = [line("长鑫科技", y=20), line("交易记录", y=100),
                          line("卖出", y=140), line("2026-08-07 13:28:53", x=100, y=140),
                          line("价格", y=180), line("52.930", x=220, y=180),
                          line("金额", x=400, y=180), line("10586", x=600, y=180),
                          line("数量", y=215), line("-200", x=220, y=215),
                          line("税费", x=400, y=215), line("10.40", x=600, y=215),
                          line("买入", y=260), line("2026-08-06 14:10:47", x=100, y=260),
                          line("价格", y=300), line("51.330", x=220, y=300),
                          line("金额", x=400, y=300), line("10266", x=600, y=300),
                          line("数量", y=335), line("200", x=220, y=335),
                          line("费用", x=400, y=335), line("5.10", x=600, y=335)]
        result = TradeScreenshotParser().parse([kang_market, kang_trade, changxin_market, changxin_trade])
        self.assertTrue(result["autoSaveEligible"])
        self.assertEqual(4, len(result["trades"]))
        self.assertEqual(["300759", "300759", "688825", "688825"],
                         [trade["symbol"] for trade in result["trades"]])
        self.assertEqual("2026-08-06T14:10:47", result["trades"][3]["tradedAt"])

    def test_pc_trade_history_table_parses_all_normal_security_rows(self):
        headers = [
            line("成交日期", x=10, y=100), line("成交时间", x=90, y=100),
            line("证券代码", x=180, y=100), line("证券名称", x=270, y=100),
            line("操作", x=380, y=100), line("成交数量", x=470, y=100),
            line("成交均价", x=560, y=100), line("成交金额", x=650, y=100),
            line("手续费", x=740, y=100), line("印花税", x=820, y=100),
            line("清算费", x=900, y=100), line("过户费", x=980, y=100),
        ]
        rows = [
            (140, "300759", "康龙化成", "证券买入", "200", "45.280", "9056.00", "5.000", "0", "0", "0.090", "15:00:00"),
            (180, "688825", "长鑫科技", "证券卖出", "200", "52.930", "10586.00", "5.000", "5.290", "0", "0.110", "13:28:53"),
            (220, "204001", "GC001", "融资买回", "1190", "0.880", "11900.00", "1.190", "0", "0", "0", "15:00:16"),
        ]
        page = list(headers)
        for y, symbol, name, action, quantity, price, amount, commission, stamp, clearing, transfer, time in rows:
            values = [(10, "20260807"), (90, time), (180, symbol), (270, name), (380, action),
                      (470, quantity), (560, price), (650, amount), (740, commission),
                      (820, stamp), (900, clearing), (980, transfer)]
            page.extend(line(value, x=x, y=y) for x, value in values)
        result = TradeScreenshotParser().parse([page])
        self.assertEqual("TRADE_HISTORY_TABLE", result["documentType"])
        self.assertEqual(2, len(result["trades"]))
        self.assertEqual(["BUY", "SELL"], [trade["side"] for trade in result["trades"]])
        self.assertEqual("2026-08-07T13:28:53", result["trades"][1]["tradedAt"])
        self.assertEqual("10.400", result["trades"][1]["fee"])
        self.assertIn("已忽略 1 条非普通证券买卖记录", result["warnings"])


class HoldingScreenshotParserTest(unittest.TestCase):
    def test_multiple_holding_rows_are_parsed_without_creating_trades(self):
        headers = [
            line("总资产", x=20, y=40), line("380138.32", x=120, y=40),
            line("证券代码", x=40, y=100), line("证券名称", x=140, y=100),
            line("持仓数量", x=260, y=100), line("可用数量", x=350, y=100),
            line("冻结数量", x=440, y=100), line("参考成本价", x=540, y=100),
            line("当前价", x=640, y=100), line("浮动盈亏", x=740, y=100),
            line("盈亏比例(%)", x=840, y=100), line("最新市值", x=940, y=100),
            line("仓位占比(%)", x=1040, y=100),
            line("持股天数", x=1140, y=100),
        ]
        rows = [
            line("002281", x=40, y=140), line("光迅科技", x=140, y=140),
            line("200", x=260, y=140), line("200", x=350, y=140), line("0", x=440, y=140),
            line("193.067", x=540, y=140), line("193.040", x=640, y=140),
            line("-5.390", x=740, y=140), line("-0.01", x=840, y=140),
            line("38608.00", x=940, y=140), line("10.16", x=1040, y=140),
            line("1", x=1140, y=140),
        ]
        result = HoldingScreenshotParser().parse([headers + rows])
        self.assertEqual("HOLDING_SNAPSHOT", result["documentType"])
        self.assertTrue(result["autoSaveEligible"])
        self.assertEqual(1, len(result["fields"]["positions"]))
        self.assertEqual("002281", result["fields"]["positions"][0]["symbol"])
        self.assertEqual("1", result["fields"]["positions"][0]["holdingDays"])
        self.assertEqual("380138.32", result["fields"]["totalAssets"])
        self.assertIn("逐笔成交时间和手续费", result["warnings"][0])

    def test_complete_holding_table_with_moderate_confidence_can_be_saved(self):
        page = [
            line("证券代码", x=40, y=100), line("证券名称", x=140, y=100),
            line("持仓数量", x=260, y=100), line("参考成本价", x=540, y=100),
            line("当前价", x=640, y=100), line("最新市值", x=940, y=100),
            line("002281", x=40, y=140), line("光迅科技", x=140, y=140),
            line("200", x=260, y=140), line("193.067", x=540, y=140),
            line("193.040", confidence=0.69, x=640, y=140), line("38608.00", x=940, y=140),
        ]
        result = HoldingScreenshotParser().parse([page])
        self.assertTrue(result["autoSaveEligible"])
        self.assertIn("识别置信度较低", result["warnings"][1])

    def test_right_aligned_columns_do_not_replace_cost_and_closed_rows_are_ignored(self):
        page = [
            line("证券代码", x=47, y=174), line("证券名称", x=137, y=174),
            line("持仓数量", x=232, y=174), line("可用数量", x=305, y=174),
            line("冻结数量", x=377, y=174), line("参考成本价", x=450, y=174),
            line("当前价", x=538, y=174), line("最新市值", x=981, y=174),
            line("002407", x=46, y=231), line("多氟多", x=108, y=231),
            line("100", x=265, y=231), line("0", x=353, y=231), line("0", x=424, y=231),
            line("37.401", x=478, y=231), line("37.280", x=543, y=231),
            line("3728.000", x=990, y=231),
            line("300759", x=47, y=287), line("康龙化成", x=108, y=287),
            line("0", x=280, y=287), line("0", x=352, y=287), line("0", x=424, y=287),
            line("0.000", x=485, y=287), line("47.590", x=543, y=287),
            line("0.000", x=1010, y=287),
        ]

        result = HoldingScreenshotParser().parse([page])

        self.assertTrue(result["autoSaveEligible"])
        self.assertEqual(1, len(result["fields"]["positions"]))
        self.assertEqual("37.401", result["fields"]["positions"][0]["costPrice"])
        self.assertTrue(any("已忽略 1 条" in warning for warning in result["warnings"]))

    def test_missing_quantity_with_positive_market_value_still_requires_confirmation(self):
        page = [
            line("证券代码", x=47, y=174), line("证券名称", x=137, y=174),
            line("持仓数量", x=232, y=174), line("参考成本价", x=450, y=174),
            line("当前价", x=538, y=174), line("最新市值", x=981, y=174),
            line("002407", x=46, y=231), line("多氟多", x=108, y=231),
            line("37.401", x=478, y=231), line("37.280", x=543, y=231),
            line("3728.000", x=990, y=231),
        ]

        result = HoldingScreenshotParser().parse([page])

        self.assertFalse(result["autoSaveEligible"])
        self.assertEqual(1, len(result["fields"]["positions"]))


if __name__ == "__main__":
    unittest.main()
