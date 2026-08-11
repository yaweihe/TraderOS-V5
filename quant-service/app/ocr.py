from __future__ import annotations

import re
import cv2
import numpy as np
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional, Sequence, Tuple

from rapidocr_onnxruntime import RapidOCR


@dataclass(frozen=True)
class OcrLine:
    """OCR 单行结果；坐标仅用于恢复同花顺页面的视觉阅读顺序。"""

    text: str
    confidence: float
    x: float
    y: float


class TradeScreenshotParser:
    """把一组同花顺截图按标的分组并解析为结构化成交草稿。

    解析器只使用白名单字段，不保留或返回 OCR 全文。行情页可补充证券代码，
    交易详情页提供成交方向、时间、价格、数量、金额和费用。
    """

    REQUIRED_FIELDS = ("side", "price", "quantity", "tradedAt")

    def parse(self, pages: Sequence[List[OcrLine]]) -> Dict[str, Any]:
        history_pages = [page for page in pages if self._classify(page) == "TRADE_HISTORY_TABLE"]
        if history_pages:
            return self._parse_history_tables(history_pages, pages)
        groups = self._trade_groups(pages)
        if len(groups) <= 1:
            return self._parse_group(groups[0] if groups else pages)
        results = [self._parse_group(group) for group in groups]
        trades = [trade for result in results for trade in result["trades"]]
        complete = bool(trades) and all(result["autoSaveEligible"] for result in results)
        confidence = round(min((result["confidence"] for result in results), default=0.0), 4)
        warnings = [warning for result in results for warning in result["warnings"]]
        warnings.append(f"已按证券身份拆分为 {len(results)} 个标的")
        return {
            "documentType": "MULTI_TRADE_DETAIL", "status": "READY" if complete else "NEEDS_CONFIRMATION",
            "autoSaveEligible": complete, "confidence": confidence,
            "pageTypes": [self._classify(page) for page in pages],
            "fields": trades[0] if trades else {}, "trades": trades,
            "fieldConfidence": results[0]["fieldConfidence"] if results else {},
            "warnings": warnings,
        }

    def _parse_history_tables(self, history_pages: Sequence[List[OcrLine]],
                              all_pages: Sequence[List[OcrLine]]) -> Dict[str, Any]:
        """解析同花顺 PC 端历史成交宽表，每个证券代码所在行生成一笔普通证券成交。"""
        trades: List[Dict[str, Any]] = []
        ignored = 0
        for lines in history_pages:
            headers = self._table_headers(lines)
            symbol_x = headers.get("证券代码")
            if symbol_x is None:
                continue
            symbol_lines = [line for line in lines
                            if re.fullmatch(r"\d{6}", line.text.replace(" ", ""))
                            and abs(line.x - symbol_x) < 90]
            for symbol_line in sorted(symbol_lines, key=lambda item: item.y):
                row = [line for line in lines if abs(line.y - symbol_line.y) < 18]
                action_line = self._table_cell(row, headers, "操作")
                action = action_line.text.replace(" ", "") if action_line else ""
                if action not in ("证券买入", "证券卖出"):
                    ignored += 1
                    continue
                date_line = self._table_cell(row, headers, "成交日期")
                time_line = self._table_cell(row, headers, "成交时间")
                name_line = self._table_cell(row, headers, "证券名称")
                quantity_line = self._table_cell(row, headers, "成交数量")
                price_line = self._table_cell(row, headers, "成交均价")
                amount_line = self._table_cell(row, headers, "成交金额")
                date = re.sub(r"\D", "", date_line.text) if date_line else ""
                time_match = re.search(r"(\d{1,2}):(\d{2}):(\d{2})", time_line.text if time_line else "")
                traded_at = None
                if len(date) == 8 and time_match:
                    traded_at = f"{date[:4]}-{date[4:6]}-{date[6:]}T{int(time_match.group(1)):02d}:{time_match.group(2)}:{time_match.group(3)}"
                price = self._number(price_line)
                quantity = self._number(quantity_line, integer=True, absolute=True)
                amount = self._number(amount_line, absolute=True)
                fee_lines = [self._table_cell(row, headers, label)
                             for label in ("手续费", "印花税", "过户费", "清算费")]
                fee_values = [Decimal(value) for value in
                              (self._number(line, absolute=True) for line in fee_lines) if value is not None]
                confidence = {
                    "symbol": symbol_line.confidence, "name": name_line.confidence if name_line else 0.0,
                    "side": action_line.confidence if action_line else 0.0,
                    "tradedAt": min(date_line.confidence if date_line else 0.0,
                                    time_line.confidence if time_line else 0.0),
                    "price": price_line.confidence if price_line and price else 0.0,
                    "quantity": quantity_line.confidence if quantity_line and quantity else 0.0,
                    "amount": amount_line.confidence if amount_line and amount else 0.0,
                    "fee": min((line.confidence for line in fee_lines if line), default=0.0),
                }
                trades.append({
                    "symbol": symbol_line.text.replace(" ", ""),
                    "name": name_line.text.strip() if name_line else None,
                    "side": "BUY" if action == "证券买入" else "SELL",
                    "tradedAt": traded_at, "price": price, "quantity": quantity,
                    "amount": amount, "fee": format(sum(fee_values, Decimal("0")), "f"),
                    "fieldConfidence": confidence,
                })
        complete = bool(trades) and all(all(trade.get(field) is not None for field in self.REQUIRED_FIELDS)
                                        for trade in trades)
        required_confidences = [trade["fieldConfidence"][field] for trade in trades
                                for field in self.REQUIRED_FIELDS]
        overall = round(min(required_confidences), 4) if required_confidences else 0.0
        auto_save = complete and overall >= 0.85
        fields = dict(trades[0]) if trades else {}
        field_confidence = fields.pop("fieldConfidence", {}) if fields else {}
        for trade in trades:
            trade.pop("fieldConfidence", None)
        warnings = []
        if ignored:
            warnings.append(f"已忽略 {ignored} 条非普通证券买卖记录")
        return {
            "documentType": "TRADE_HISTORY_TABLE",
            "status": "READY" if auto_save else "NEEDS_CONFIRMATION",
            "autoSaveEligible": auto_save, "confidence": overall,
            "pageTypes": [self._classify(page) for page in all_pages],
            "fields": fields, "trades": trades, "fieldConfidence": field_confidence,
            "warnings": warnings,
        }

    @staticmethod
    def _table_headers(lines: Sequence[OcrLine]) -> Dict[str, float]:
        labels = ("成交日期", "成交时间", "证券代码", "证券名称", "操作", "成交数量", "成交均价",
                  "成交金额", "手续费", "印花税", "过户费", "清算费")
        return {label: line.x for label in labels for line in lines if line.text.strip() == label}

    @staticmethod
    def _table_cell(row: Sequence[OcrLine], headers: Dict[str, float], label: str) -> Optional[OcrLine]:
        x = headers.get(label)
        if x is None:
            return None
        candidates = [line for line in row if line.text.strip() != label]
        return min(candidates, key=lambda line: abs(line.x - x), default=None)

    @staticmethod
    def _number(line: Optional[OcrLine], integer: bool = False, absolute: bool = False) -> Optional[str]:
        if not line:
            return None
        match = re.search(r"-?\d+(?:\.\d+)?", line.text.replace(",", ""))
        if not match:
            return None
        try:
            value = Decimal(match.group())
            value = abs(value) if absolute else value
            if integer and value != value.to_integral_value():
                return None
            return str(int(value)) if integer else format(value, "f")
        except InvalidOperation:
            return None

    def _parse_group(self, pages: Sequence[List[OcrLine]]) -> Dict[str, Any]:
        lines = [line for page in pages for line in page]
        page_types = [self._classify(page) for page in pages]
        trade_lines = [line for page, page_type in zip(pages, page_types) if page_type == "TRADE_DETAIL" for line in page]
        symbol = self._symbol(lines)
        name = self._name(lines)
        trades = []
        trade_confidences = []
        actions = self._action_lines(trade_lines)
        for index, action_line in enumerate(actions):
            end_y = actions[index + 1].y if index + 1 < len(actions) else float("inf")
            block = [line for line in trade_lines if line.y >= action_line.y - 20 and line.y < end_y - 10]
            traded_at = self._datetime(block)
            price = self._value_after_label(block, "价格")
            amount = self._value_after_label(block, "金额")
            quantity = self._value_after_label(block, "数量", integer=True, absolute=True)
            fee = self._value_after_label(block, "费用")
            if fee[0] is None:
                fee = self._value_after_label(block, "税费")
            confidence = {
                "symbol": self._confidence_for(lines, symbol), "name": self._confidence_for(lines, name),
                "side": action_line.confidence, "tradedAt": traded_at[1], "price": price[1],
                "amount": amount[1], "quantity": quantity[1], "fee": fee[1],
            }
            trades.append({
                "symbol": symbol, "name": name, "side": self._side(action_line.text),
                "tradedAt": traded_at[0], "price": price[0], "amount": amount[0],
                "quantity": quantity[0], "fee": fee[0] or "0", "fieldConfidence": confidence,
            })
        complete_trades = [trade for trade in trades if all(trade.get(field) is not None for field in self.REQUIRED_FIELDS)]
        skipped_count = len(trades) - len(complete_trades)
        if complete_trades:
            trades = complete_trades
        trade_confidences = [trade["fieldConfidence"][field] for trade in trades for field in self.REQUIRED_FIELDS]
        parsed = trades[0] if trades else {"symbol": symbol, "name": name}
        field_confidence = parsed.pop("fieldConfidence", {}) if trades else {}
        for trade in trades[1:]:
            trade.pop("fieldConfidence", None)
        complete = bool(trades) and all(all(trade.get(field) is not None for field in self.REQUIRED_FIELDS) for trade in trades) and bool(symbol or name)
        identity_confidence = max(self._confidence_for(lines, symbol), self._confidence_for(lines, name))
        overall = round(min(trade_confidences + [identity_confidence]), 4) if trade_confidences else 0.0
        auto_save = complete and overall >= 0.85 and "TRADE_DETAIL" in page_types
        warnings = self._warnings(parsed, page_types)
        if skipped_count:
            warnings.append(f"已忽略 {skipped_count} 条截图边缘的不完整成交")
        return {
            "documentType": "TRADE_DETAIL",
            "status": "READY" if auto_save else "NEEDS_CONFIRMATION",
            "autoSaveEligible": auto_save,
            "confidence": overall,
            "pageTypes": page_types,
            "fields": parsed,
            "trades": trades,
            "fieldConfidence": field_confidence,
            "warnings": warnings,
        }

    def _trade_groups(self, pages: Sequence[List[OcrLine]]) -> List[List[List[OcrLine]]]:
        """每个交易详情页匹配同名行情页；缺少名称时使用最近且尚未使用的前置行情页。"""
        contexts = [(index, page, self._name(page)) for index, page in enumerate(pages)
                    if self._classify(page) == "MARKET_CONTEXT"]
        used_contexts: set[int] = set()
        groups: List[List[List[OcrLine]]] = []
        for detail_index, detail in enumerate(pages):
            if self._classify(detail) != "TRADE_DETAIL":
                continue
            detail_name = self._name(detail)
            exact = next(((index, page) for index, page, name in contexts
                          if index not in used_contexts and detail_name and name == detail_name), None)
            preceding = [(index, page) for index, page, _ in contexts
                         if index not in used_contexts and index < detail_index]
            context = exact or (preceding[-1] if preceding else None)
            if context:
                used_contexts.add(context[0])
                groups.append([context[1], detail])
            else:
                groups.append([detail])
        return groups

    @staticmethod
    def _classify(lines: List[OcrLine]) -> str:
        text = " ".join(line.text for line in lines)
        if all(word in text for word in ("成交日期", "成交时间", "证券代码", "成交数量", "成交均价")):
            return "TRADE_HISTORY_TABLE"
        if "交易记录" in text and any(word in text for word in ("建仓", "清仓", "买入", "卖出")):
            return "TRADE_DETAIL"
        if "分时" in text or "五档" in text:
            return "MARKET_CONTEXT"
        return "UNKNOWN"

    @staticmethod
    def _symbol(lines: Sequence[OcrLine]) -> Optional[str]:
        # 同花顺详情页通常不展示代码；只在顶部证券信息区或带市场标识的文本中取值，
        # 避免把日期、成交量及图表坐标误判为证券代码。
        candidates = [line for line in lines if line.y < 450 or any(marker in line.text for marker in ("沪", "深", "京", "股通"))]
        for line in sorted(candidates, key=lambda item: item.y):
            match = re.search(r"(?<!\d)([0345689]\d{5})(?!\d)", line.text.replace(" ", ""))
            if match:
                return match.group(1)
        return None

    @staticmethod
    def _name(lines: Sequence[OcrLine]) -> Optional[str]:
        ignored = ("含", "ETF", "分析", "查看", "交易记录", "浮动盈亏", "当日盈亏", "持股天数",
                   "实现盈亏", "价格", "金额", "数量", "费用", "税费", "买入", "卖出", "建仓")
        for line in sorted(lines, key=lambda item: item.y):
            text = line.text.strip()
            if line.y < 450 and 2 <= len(text) <= 12 and re.fullmatch(r"[\u4e00-\u9fff]+", text) \
                    and not any(word in text for word in ignored):
                return text
        return None

    @staticmethod
    def _action_line(lines: Sequence[OcrLine]) -> Optional[OcrLine]:
        actions = TradeScreenshotParser._action_lines(lines)
        return actions[0] if actions else None

    @staticmethod
    def _action_lines(lines: Sequence[OcrLine]) -> List[OcrLine]:
        actions = ("建仓", "加仓", "买入", "清仓", "减仓", "卖出")
        # 交易动作必须是详情区中的独立字段，不采纳 K 线图上的历史买卖标记。
        record_headers = [line.y for line in lines if "交易记录" in line.text]
        detail_top = min(record_headers) if record_headers else 0
        return [line for line in sorted(lines, key=lambda item: (item.y, item.x)) if line.y >= detail_top
                if any(line.text.strip().startswith(word) for word in actions)]

    @staticmethod
    def _side(action: str) -> Optional[str]:
        if any(word in action for word in ("建仓", "加仓", "买入")):
            return "BUY"
        if any(word in action for word in ("清仓", "减仓", "卖出")):
            return "SELL"
        return None

    @staticmethod
    def _datetime(lines: Sequence[OcrLine]) -> Tuple[Optional[str], float]:
        pattern = re.compile(r"(20\d{2})[-/.](\d{1,2})[-/.](\d{1,2})\s*(\d{1,2}):(\d{2}):(\d{2})")
        for line in lines:
            match = pattern.search(line.text)
            if match:
                year, month, day, hour, minute, second = map(int, match.groups())
                return f"{year:04d}-{month:02d}-{day:02d}T{hour:02d}:{minute:02d}:{second:02d}", line.confidence
        return None, 0.0

    @staticmethod
    def _value_after_label(lines: Sequence[OcrLine], label: str, integer: bool = False,
                           absolute: bool = False) -> Tuple[Optional[str], float]:
        ordered = sorted(lines, key=lambda item: (item.y, item.x))
        for line in ordered:
            if label not in line.text:
                continue
            # 同花顺把标签和值排在同一视觉行；选择同行右侧最近的数字。
            candidates = sorted(
                (item for item in ordered if item.x > line.x and abs(item.y - line.y) < 65),
                key=lambda item: (item.x - line.x, abs(item.y - line.y)),
            )
            for candidate in candidates:
                match = re.search(r"-?\d+(?:\.\d+)?", candidate.text.replace(",", ""))
                if not match:
                    continue
                try:
                    value = Decimal(match.group())
                    if absolute:
                        value = abs(value)
                    if integer and value != value.to_integral_value():
                        continue
                    return str(int(value)) if integer else format(value, "f"), candidate.confidence
                except InvalidOperation:
                    continue
        return None, 0.0

    @staticmethod
    def _confidence_for(lines: Sequence[OcrLine], value: Optional[str]) -> float:
        if not value:
            return 0.0
        return max((line.confidence for line in lines if value in line.text.replace(" ", "")), default=0.0)

    @staticmethod
    def _warnings(fields: Dict[str, Any], page_types: Sequence[str]) -> List[str]:
        warnings = []
        if "TRADE_DETAIL" not in page_types:
            warnings.append("未检测到交易详情页")
        if not fields.get("symbol"):
            warnings.append("截图未显示证券代码，将尝试按名称匹配")
        for field in TradeScreenshotParser.REQUIRED_FIELDS:
            if fields.get(field) is None:
                warnings.append(f"缺少关键字段：{field}")
        return warnings


class HoldingScreenshotParser:
    """解析券商持仓表格；每个证券代码所在行对应一条持仓，不推导成交记录。"""

    COLUMNS = {
        "symbol": "证券代码", "name": "证券名称", "quantity": "持仓数量",
        "availableQuantity": "可用数量", "frozenQuantity": "冻结数量",
        "costPrice": "参考成本价", "currentPrice": "当前价", "profitLoss": "浮动盈亏",
        "profitLossPct": "盈亏比例", "marketValue": "最新市值", "positionPct": "仓位占比",
        "holdingDays": "持股天数",
    }
    REQUIRED = ("symbol", "name", "quantity", "costPrice", "currentPrice", "marketValue")

    def parse(self, pages: Sequence[List[OcrLine]]) -> Dict[str, Any]:
        items = []
        confidences = []
        total_assets = None
        closed_rows = 0
        for page in pages:
            if total_assets is None:
                total_assets = TradeScreenshotParser._value_after_label(page, "总资产")[0]
            headers = self._headers(page)
            if not all(key in headers for key in self.REQUIRED):
                continue
            header_y = max(line.y for line in headers.values())
            code_lines = [line for line in page if line.y > header_y and re.fullmatch(r"\d{6}", line.text.strip())]
            for code_line in sorted(code_lines, key=lambda line: line.y):
                row = self._row(page, headers, code_line)
                if not row:
                    continue
                quantity = row[0].get("quantity")
                market_value = row[0].get("marketValue")
                # 只有数量和市值都明确为 0 才是已清仓行；字段漏识别时仍保留并触发确认。
                if quantity is not None and market_value is not None \
                        and Decimal(quantity) == 0 and Decimal(market_value) == 0:
                    closed_rows += 1
                    continue
                items.append(row[0])
                confidences.extend(row[1])
        complete = bool(items) and all(
            all(item.get(field) is not None for field in self.REQUIRED)
            and Decimal(item["quantity"]) > 0 for item in items)
        confidence = round(min(confidences), 4) if confidences else 0.0
        warnings = (["未识别到账户总资产，仓位比例将使用持仓市值和仓位占比估算"]
                    if total_assets is None else [])
        if closed_rows:
            warnings.append(f"已忽略 {closed_rows} 条数量和市值均为 0 的已清仓行")
        if complete and confidence < 0.80:
            warnings.append("部分持仓字段识别置信度较低，请在持仓历史中核对")
        return {
            "documentType": "HOLDING_SNAPSHOT",
            "status": "READY" if complete else "NEEDS_CONFIRMATION",
            "autoSaveEligible": complete and confidence >= 0.65,
            "confidence": confidence,
            "fields": {"capturedAt": None, "totalAssets": total_assets, "positions": items},
            "fieldConfidence": {},
            "warnings": warnings + ["持仓截图不包含逐笔成交时间和手续费，请手工补充或上传成交明细"],
        }

    def _headers(self, lines: Sequence[OcrLine]) -> Dict[str, OcrLine]:
        found = {}
        for key, label in self.COLUMNS.items():
            match = next((line for line in lines if label in line.text.replace(" ", "")), None)
            if match:
                found[key] = match
        return found

    def _row(self, lines: Sequence[OcrLine], headers: Dict[str, OcrLine], code_line: OcrLine):
        ordered_headers = sorted(headers.items(), key=lambda entry: entry[1].x)
        centers = [entry[1].x for entry in ordered_headers]
        boundaries = [-float("inf")] + [(a + b) / 2 for a, b in zip(centers, centers[1:])] + [float("inf")]
        row_lines = [line for line in lines if abs(line.y - code_line.y) < 18]
        item: Dict[str, Optional[str]] = {}
        confidence = []
        numeric_fields = set(self.COLUMNS) - {"symbol", "name"}
        for index, (key, _) in enumerate(ordered_headers):
            if key in numeric_fields:
                # 数值在券商表格中通常右对齐。用表头左边缘划分列，避免相邻列的单个 0
                # 因离表头文字更近而覆盖真实成本价或持仓数量。
                left = centers[index] - 12
                right = centers[index + 1] - 12 if index + 1 < len(centers) else float("inf")
                candidates = [line for line in row_lines if left <= line.x < right]
            else:
                candidates = [line for line in row_lines if boundaries[index] <= line.x < boundaries[index + 1]]
            if not candidates:
                item[key] = None
                continue
            value_line = min(candidates, key=lambda line: abs(line.x - centers[index]))
            value = value_line.text.strip().replace(",", "").replace("%", "")
            if key == "symbol":
                value = value if re.fullmatch(r"\d{6}", value) else None
            elif key in numeric_fields:
                match = re.search(r"-?\d+(?:\.\d+)?", value)
                value = match.group() if match else None
            item[key] = value
            if value is not None and key in self.REQUIRED:
                confidence.append(value_line.confidence)
        return (item, confidence) if item.get("symbol") else None


class ScreenshotOcrService:
    """调用跨平台 OCR 模型，并立即丢弃非白名单原始文本。"""

    def __init__(self):
        self.engine = RapidOCR()
        self.parser = TradeScreenshotParser()
        self.holding_parser = HoldingScreenshotParser()

    def recognize(self, images: Sequence[bytes]) -> Dict[str, Any]:
        pages: List[List[OcrLine]] = []
        for image in images:
            result, _ = self.engine(image)
            page = []
            for box, text, confidence in result or []:
                page.append(OcrLine(
                    text=text,
                    confidence=float(confidence),
                    x=min(point[0] for point in box),
                    y=min(point[1] for point in box),
                ))
            self._enrich_holding_days(image, page)
            pages.append(page)
        normalized = " ".join(line.text.replace(" ", "") for page in pages for line in page)
        if all(label in normalized for label in ("证券代码", "证券名称", "持仓数量", "参考成本价")):
            return self.holding_parser.parse(pages)
        return self.parser.parse(pages)

    def _enrich_holding_days(self, image: bytes, lines: List[OcrLine]) -> None:
        """局部识别宽表最右侧的小字号持股天数，补足整图 OCR 容易漏掉的单数字。"""
        header = next((line for line in lines if "持股天数" in line.text.replace(" ", "")), None)
        if header is None:
            return
        matrix = cv2.imdecode(np.frombuffer(image, np.uint8), cv2.IMREAD_COLOR)
        if matrix is None:
            return
        height, width = matrix.shape[:2]
        code_lines = [line for line in lines if line.y > header.y and re.fullmatch(r"\d{6}", line.text.strip())]
        for code_line in code_lines:
            already_found = any(line.x >= header.x - 30 and abs(line.y - code_line.y) < 18
                                and re.fullmatch(r"\d+", line.text.strip()) for line in lines)
            if already_found:
                continue
            best: Tuple[Optional[str], float] = (None, 0.0)
            # 单数字受表格线和右边界影响较大，用少量紧裁剪组合直接调用识别器。
            for x_offset, y_top, y_bottom in ((35, -7, 20), (40, -5, 17), (20, -5, 20), (0, -5, 20)):
                top = max(0, int(code_line.y) + y_top)
                bottom = min(height, int(code_line.y) + y_bottom)
                left = max(0, int(header.x) + x_offset)
                crop = matrix[top:bottom, left:width]
                gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
                binary = cv2.cvtColor(cv2.threshold(gray, 220, 255, cv2.THRESH_BINARY)[1], cv2.COLOR_GRAY2BGR)
                recognized, _ = self.engine.text_rec([binary])
                text, confidence = recognized[0] if recognized else ("", 0.0)
                match = re.search(r"\d+", text)
                if match and float(confidence) > best[1]:
                    best = (match.group(), float(confidence))
            if best[0] is not None and best[1] >= 0.40:
                lines.append(OcrLine(best[0], best[1], header.x, code_line.y))
