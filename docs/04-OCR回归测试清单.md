# OCR 回归测试清单

真实交易截图包含用户交易信息，不进入 Git 仓库。仓库只保存脱敏后的 OCR 行、坐标、
置信度和预期结构，用于稳定复现历史问题。

## 覆盖范围

| 历史问题 | 自动化测试 |
|---|---|
| K 线图中的卖出标记干扰“建仓”方向 | `test_trade_detail_ignores_chart_sell_marker_and_reads_same_row_values` |
| 成交量等六位数字被误识别为证券代码 | `test_volume_number_is_not_used_as_symbol` |
| 北交所 `920` 代码无法匹配 | `test_beijing_exchange_920_symbol_is_recognized` |
| 同一详情页遗漏多笔买卖 | `test_multiple_trade_blocks_are_all_parsed` |
| 四张图片包含两个标的而发生串单 | `test_four_pages_are_grouped_into_two_symbols` |
| PC 历史成交宽表只识别一行 | `test_pc_trade_history_table_parses_all_normal_security_rows` |
| 持仓宽表及持股天数漏识别 | `HoldingScreenshotParserTest` |
| OCR 名称错字未按证券代码纠正 | `recognizedTradesKeepReferencesToResponseTree` |
| 批次中部分重复导致整批跳过或重复入账 | `confirmationReusesOnlyExistingRowsAndCreatesMissingRows` |

## 执行方式

使用项目 Python 3.12 镜像运行量化 OCR 解析回归：

```bash
docker run --rm \
  -v "$PWD:/workspace:ro" \
  -w /workspace/quant-service \
  traderos-v5-quant-service \
  python -m unittest discover -s tests -p 'test_ocr_parser.py' -v
```

后端导入、主数据纠错和部分重复确认由 Maven 测试覆盖：

```bash
cd backend
mvn -Dtest=TradeImportControllerTest test
```

新增 OCR 规则时，必须先增加对应的脱敏回归案例，再修改解析器。
