from __future__ import annotations

from decimal import Decimal
from typing import List

from pydantic import BaseModel, Field


class DailyReviewFacts(BaseModel):
    """Java 侧脱敏后的每日事实，不包含用户身份、截图或自由文本备注。"""

    reviewDate: str
    tradeCount: int = Field(ge=0)
    buyAmount: Decimal = Field(ge=0)
    sellAmount: Decimal = Field(ge=0)
    totalFee: Decimal = Field(ge=0)
    plannedTradeCount: int = Field(ge=0)
    holdingCount: int = Field(ge=0)
    holdingMarketValue: Decimal = Field(ge=0)
    holdingProfitLoss: Decimal


class DailyReviewEngine:
    """基于结构化事实生成确定性复盘；后续可替换 LLM Provider 而不改变结果契约。"""

    MODEL = "local-deterministic-review-v1"
    PROMPT_VERSION = "daily-review-v1"

    def generate(self, facts: DailyReviewFacts) -> dict:
        turnover = facts.buyAmount + facts.sellAmount
        plan_coverage = Decimal(facts.plannedTradeCount) / Decimal(facts.tradeCount) if facts.tradeCount else Decimal("0")
        fee_rate = facts.totalFee / turnover if turnover else Decimal("0")
        findings: List[dict] = []
        actions: List[str] = []

        if facts.tradeCount == 0:
            findings.append({"level": "INFO", "category": "执行", "message": "当日无成交，保持观察也是交易纪律的一部分。", "factRefs": ["tradeCount"]})
            actions.append("确认无交易是否符合当日计划和市场权限。")
        elif plan_coverage < Decimal("1"):
            findings.append({"level": "WARNING", "category": "纪律", "message": "成交笔数高于当日计划数，存在计划外执行，需要逐笔核对。", "factRefs": ["tradeCount", "plannedTradeCount"]})
            actions.append("为计划外成交补充入场依据、止损条件和复盘结论。")
        else:
            findings.append({"level": "GOOD", "category": "纪律", "message": "当日成交数量未超过计划覆盖范围。", "factRefs": ["tradeCount", "plannedTradeCount"]})

        if fee_rate > Decimal("0.003"):
            findings.append({"level": "WARNING", "category": "成本", "message": "交易费用占成交额比例偏高，需要检查交易频率或费用录入。", "factRefs": ["totalFee", "buyAmount", "sellAmount"]})
            actions.append("核对手续费，并评估是否存在可避免的频繁交易。")

        if facts.holdingCount and facts.holdingProfitLoss < 0:
            findings.append({"level": "INFO", "category": "持仓风险", "message": "最近持仓快照整体为浮亏，应逐项检查风险边界而非仅关注盈亏金额。", "factRefs": ["holdingCount", "holdingProfitLoss"]})
            actions.append("检查每项持仓是否仍满足原计划和止损条件。")

        if not actions:
            actions.append("继续记录计划、成交依据和手续费，保持复盘数据完整。")

        return {
            "status": "COMPLETED",
            "model": self.MODEL,
            "promptVersion": self.PROMPT_VERSION,
            "summary": f"当日共 {facts.tradeCount} 笔成交，计划覆盖 {facts.plannedTradeCount} 笔，最近快照包含 {facts.holdingCount} 项持仓。",
            "metrics": {
                "turnover": str(turnover),
                "feeRate": str(fee_rate.quantize(Decimal('0.000001'))),
                "planCoverage": str(plan_coverage.quantize(Decimal('0.0001'))),
            },
            "findings": findings,
            "actions": actions,
            "factRefs": ["tradeCount", "buyAmount", "sellAmount", "totalFee", "plannedTradeCount", "holdingCount", "holdingMarketValue", "holdingProfitLoss"],
            "disclaimer": "复盘结果仅用于交易纪律管理，不构成投资建议。",
        }
