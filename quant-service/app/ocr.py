from __future__ import annotations

import re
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
    """把一组同花顺截图合并为一条结构化成交草稿。

    解析器只使用白名单字段，不保留或返回 OCR 全文。行情页可补充证券代码，
    交易详情页提供成交方向、时间、价格、数量、金额和费用。
    """

    REQUIRED_FIELDS = ("side", "price", "quantity", "tradedAt")

    def parse(self, pages: Sequence[List[OcrLine]]) -> Dict[str, Any]:
        lines = [line for page in pages for line in page]
        page_types = [self._classify(page) for page in pages]
        trade_lines = [line for page, page_type in zip(pages, page_types) if page_type == "TRADE_DETAIL" for line in page]
        symbol = self._symbol(lines)
        name = self._name(lines)
        action_line = self._action_line(trade_lines)
        side = self._side(action_line.text if action_line else "")
        traded_at = self._datetime(trade_lines)
        price = self._value_after_label(trade_lines, "价格")
        amount = self._value_after_label(trade_lines, "金额")
        quantity = self._value_after_label(trade_lines, "数量", integer=True)
        fee = self._value_after_label(trade_lines, "费用")

        field_confidence = {
            "symbol": self._confidence_for(lines, symbol),
            "name": self._confidence_for(lines, name),
            "side": action_line.confidence if action_line else 0.0,
            "tradedAt": traded_at[1],
            "price": price[1],
            "amount": amount[1],
            "quantity": quantity[1],
            "fee": fee[1],
        }
        parsed = {
            "symbol": symbol,
            "name": name,
            "side": side,
            "tradedAt": traded_at[0],
            "price": price[0],
            "amount": amount[0],
            "quantity": quantity[0],
            "fee": fee[0] or "0",
        }
        required_confidences = [field_confidence[field] for field in self.REQUIRED_FIELDS]
        complete = all(parsed.get(field) is not None for field in self.REQUIRED_FIELDS) and bool(symbol or name)
        overall = round(min(required_confidences + [max(field_confidence["symbol"], field_confidence["name"])]), 4)
        auto_save = complete and overall >= 0.85 and "TRADE_DETAIL" in page_types
        return {
            "status": "READY" if auto_save else "NEEDS_CONFIRMATION",
            "autoSaveEligible": auto_save,
            "confidence": overall,
            "pageTypes": page_types,
            "fields": parsed,
            "fieldConfidence": field_confidence,
            "warnings": self._warnings(parsed, page_types),
        }

    @staticmethod
    def _classify(lines: List[OcrLine]) -> str:
        text = " ".join(line.text for line in lines)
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
            match = re.search(r"(?<!\d)([03668]\d{5})(?!\d)", line.text.replace(" ", ""))
            if match:
                return match.group(1)
        return None

    @staticmethod
    def _name(lines: Sequence[OcrLine]) -> Optional[str]:
        ignored = ("含", "ETF", "分析", "查看")
        for line in sorted(lines, key=lambda item: item.y):
            text = line.text.strip()
            if 2 <= len(text) <= 12 and re.fullmatch(r"[\u4e00-\u9fffA-Za-z]+", text) and not any(word in text for word in ignored):
                if any(marker in text for marker in ("科技", "银行", "股份", "证券", "药业", "能源")):
                    return text
        return None

    @staticmethod
    def _action_line(lines: Sequence[OcrLine]) -> Optional[OcrLine]:
        actions = ("建仓", "加仓", "买入", "清仓", "减仓", "卖出")
        # 交易动作必须是详情区中的独立字段，不采纳 K 线图上的历史买卖标记。
        record_headers = [line.y for line in lines if "交易记录" in line.text]
        detail_top = min(record_headers) if record_headers else 0
        return next((line for line in sorted(lines, key=lambda item: (item.y, item.x)) if line.y >= detail_top
                     if any(line.text.strip().startswith(word) for word in actions)), None)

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
    def _value_after_label(lines: Sequence[OcrLine], label: str, integer: bool = False) -> Tuple[Optional[str], float]:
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
                match = re.search(r"\d+(?:\.\d+)?", candidate.text.replace(",", ""))
                if not match:
                    continue
                try:
                    value = Decimal(match.group())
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


class ScreenshotOcrService:
    """调用跨平台 OCR 模型，并立即丢弃非白名单原始文本。"""

    def __init__(self):
        self.engine = RapidOCR()
        self.parser = TradeScreenshotParser()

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
            pages.append(page)
        return self.parser.parse(pages)
