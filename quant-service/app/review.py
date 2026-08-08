from __future__ import annotations

from collections import defaultdict, deque
from datetime import datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import List, Optional

from pydantic import BaseModel, Field


ZERO = Decimal("0")
MONEY = Decimal("0.01")


class ReviewTrade(BaseModel):
    """复盘所需的脱敏成交事实，不包含账户、备注或截图信息。"""

    symbol: str
    name: str
    side: str
    price: Decimal = Field(gt=0)
    quantity: Decimal = Field(gt=0)
    fee: Decimal = Field(ge=0)
    tradedAt: datetime
    tradePlanId: Optional[int] = None
    plannedPositionPct: Optional[Decimal] = None
    amount: Optional[Decimal] = None
    accountTotalAssets: Optional[Decimal] = None
    accountPositionPct: Optional[Decimal] = None
    snapshotPositionPct: Optional[Decimal] = None
    positionDataQuality: str = "UNAVAILABLE"


class ReviewBar(BaseModel):
    timestamp: datetime
    high: Decimal
    low: Decimal
    close: Decimal


class DailyReviewFacts(BaseModel):
    """Java 侧脱敏后的每日事实，不包含用户身份、截图或自由文本备注。"""

    reviewDate: str
    reviewEndDate: Optional[str] = None
    reviewType: str = "DAILY"
    tradeCount: int = Field(ge=0)
    buyAmount: Decimal = Field(ge=0)
    sellAmount: Decimal = Field(ge=0)
    totalFee: Decimal = Field(ge=0)
    plannedTradeCount: int = Field(ge=0)
    holdingCount: int = Field(ge=0)
    holdingMarketValue: Decimal = Field(ge=0)
    holdingProfitLoss: Decimal
    trades: list[ReviewTrade] = Field(default_factory=list)
    priorTrades: list[ReviewTrade] = Field(default_factory=list)
    marketBars: dict[str, list[ReviewBar]] = Field(default_factory=dict)


class DailyReviewEngine:
    """生成可追溯的成交配对、择时诊断和确定性操作评分。"""

    MODEL = "local-deterministic-review-v2"
    PROMPT_VERSION = "daily-review-v3"

    def generate(self, facts: DailyReviewFacts) -> dict:
        turnover = facts.buyAmount + facts.sellAmount
        fee_rate = facts.totalFee / turnover if turnover else ZERO
        plan_coverage = Decimal(facts.plannedTradeCount) / Decimal(facts.tradeCount) if facts.tradeCount else ZERO
        pairs, unmatched = self._pair_trades(facts.trades)
        cross_day_pairs, unmatched = self._pair_cross_day(facts.priorTrades, unmatched)
        timing = self._analyze_timing(facts)
        metrics = self._metrics(pairs, cross_day_pairs, turnover, fee_rate, plan_coverage)
        score = self._score(facts, pairs, cross_day_pairs, timing, plan_coverage)
        findings, actions = self._findings(facts, metrics, timing, pairs, cross_day_pairs)

        period_name = {"DAILY": "当日", "WEEKLY": "本周", "MONTHLY": "本月"}.get(facts.reviewType, "本周期")
        if facts.tradeCount == 0:
            summary = f"{period_name}无成交，未生成交易行为评分。"
        else:
            summary = (
                f"{period_name} {facts.tradeCount} 笔成交，完成 {len(pairs)} 组区间配对，"
                f"T 操作净盈亏 {metrics['tNetProfit']} 元，跨日交易净盈亏 {metrics['crossDayNetProfit']} 元，"
                f"{period_name}操作评分 {score['total']} 分。"
            )
        return {
            "status": "COMPLETED",
            "model": self.MODEL,
            "promptVersion": self.PROMPT_VERSION,
            "summary": summary,
            "metrics": metrics,
            "tradePairs": pairs,
            "crossDayPairs": cross_day_pairs,
            "unmatchedTrades": unmatched,
            "timingAnalysis": timing,
            "operationScore": score,
            "findings": findings,
            "actions": actions,
            "factRefs": ["tradeCount", "trades", "totalFee", "plannedTradeCount", "marketBars", "holdingProfitLoss"],
            "disclaimer": "复盘结果仅用于交易纪律管理，不构成投资建议。历史持仓成本缺失时，未配对卖出的实际盈亏不计算。",
        }

    def _pair_trades(self, trades: list[ReviewTrade]) -> tuple[list[dict], list[dict]]:
        """按股票和时间使用 FIFO 配对；先买后卖为正 T，先卖后买为倒 T。"""
        pairs: list[dict] = []
        unmatched: list[dict] = []
        grouped: dict[str, list[ReviewTrade]] = defaultdict(list)
        for trade in trades:
            grouped[trade.symbol].append(trade)

        for symbol, rows in grouped.items():
            buys: deque[dict] = deque()
            sells: deque[dict] = deque()
            for trade in sorted(rows, key=lambda item: item.tradedAt):
                own = buys if trade.side == "BUY" else sells
                opposite = sells if trade.side == "BUY" else buys
                remaining = trade.quantity
                while remaining > 0 and opposite:
                    opened = opposite[0]
                    quantity = min(remaining, opened["remaining"])
                    buy = trade if trade.side == "BUY" else opened["trade"]
                    sell = opened["trade"] if trade.side == "BUY" else trade
                    kind = "PERIOD_CROSS_DAY" if buy.tradedAt.date() != sell.tradedAt.date() \
                        else "REVERSE_T" if trade.side == "BUY" else "NORMAL_T"
                    buy_fee = buy.fee / buy.quantity * quantity
                    sell_fee = sell.fee / sell.quantity * quantity
                    gross = (sell.price - buy.price) * quantity
                    net = gross - buy_fee - sell_fee
                    pairs.append({
                        "symbol": symbol, "name": trade.name, "type": kind,
                        "quantity": str(quantity), "buyTime": buy.tradedAt.isoformat(),
                        "sellTime": sell.tradedAt.isoformat(), "buyPrice": str(buy.price),
                        "sellPrice": str(sell.price), "grossProfit": self._money(gross),
                        "allocatedFee": self._money(buy_fee + sell_fee), "netProfit": self._money(net),
                        "result": "SUCCESS" if net > 0 else "FAILED",
                    })
                    remaining -= quantity
                    opened["remaining"] -= quantity
                    if opened["remaining"] == 0:
                        opposite.popleft()
                if remaining > 0:
                    own.append({"trade": trade, "remaining": remaining})
            for queue in (buys, sells):
                for item in queue:
                    trade = item["trade"]
                    unmatched.append({"symbol": symbol, "name": trade.name, "side": trade.side,
                                      "quantity": str(item["remaining"]), "price": str(trade.price),
                                      "tradedAt": trade.tradedAt.isoformat(),
                                      "allocatedFee": self._money(trade.fee / trade.quantity * item["remaining"])})
        return pairs, unmatched

    def _pair_cross_day(self, prior_trades: list[ReviewTrade], unmatched: list[dict]) -> tuple[list[dict], list[dict]]:
        """先还原历史 FIFO 持仓，再把当日未配对卖出与历史买入配成跨日交易。"""
        lots: dict[str, deque[dict]] = defaultdict(deque)
        for trade in sorted(prior_trades, key=lambda item: item.tradedAt):
            if trade.side == "BUY":
                lots[trade.symbol].append({"trade": trade, "remaining": trade.quantity})
                continue
            remaining = trade.quantity
            while remaining > 0 and lots[trade.symbol]:
                opened = lots[trade.symbol][0]
                quantity = min(remaining, opened["remaining"])
                remaining -= quantity
                opened["remaining"] -= quantity
                if opened["remaining"] == 0:
                    lots[trade.symbol].popleft()

        pairs: list[dict] = []
        remaining_unmatched: list[dict] = []
        for current in sorted(unmatched, key=lambda item: item["tradedAt"]):
            if current["side"] != "SELL":
                remaining_unmatched.append(current)
                continue
            remaining = Decimal(current["quantity"])
            sell_fee_per_unit = Decimal(current["allocatedFee"]) / remaining if remaining else ZERO
            while remaining > 0 and lots[current["symbol"]]:
                # 跨日 T 归因优先匹配最近一次未平仓买入，而不是历史底仓的最早成本。
                opened = lots[current["symbol"]][-1]
                buy = opened["trade"]
                quantity = min(remaining, opened["remaining"])
                buy_fee = buy.fee / buy.quantity * quantity
                sell_fee = sell_fee_per_unit * quantity
                gross = (Decimal(current["price"]) - buy.price) * quantity
                net = gross - buy_fee - sell_fee
                sell_time = datetime.fromisoformat(current["tradedAt"])
                pairs.append({"symbol": current["symbol"], "name": current["name"], "type": "CROSS_DAY",
                              "quantity": str(quantity), "buyTime": buy.tradedAt.isoformat(),
                              "sellTime": current["tradedAt"], "buyPrice": str(buy.price),
                              "sellPrice": current["price"], "holdingDays": (sell_time.date() - buy.tradedAt.date()).days,
                              "grossProfit": self._money(gross), "allocatedFee": self._money(buy_fee + sell_fee),
                              "netProfit": self._money(net), "result": "SUCCESS" if net > 0 else "FAILED"})
                remaining -= quantity
                opened["remaining"] -= quantity
                if opened["remaining"] == 0:
                    lots[current["symbol"]].pop()
            if remaining > 0:
                copy = dict(current)
                copy["quantity"] = str(remaining)
                copy["allocatedFee"] = self._money(sell_fee_per_unit * remaining)
                remaining_unmatched.append(copy)
        return pairs, remaining_unmatched

    def _analyze_timing(self, facts: DailyReviewFacts) -> list[dict]:
        """用当日分钟线评估成交区间位置及成交前后走势；无同日行情时明确降级。"""
        results: list[dict] = []
        for trade in sorted(facts.trades, key=lambda item: item.tradedAt):
            bars = sorted([bar for bar in facts.marketBars.get(trade.symbol, [])
                           if bar.timestamp.date() == trade.tradedAt.date()], key=lambda item: item.timestamp)
            if not bars:
                results.append(self._timing_row(trade, "UNAVAILABLE", None, None, None))
                continue
            day_high, day_low = max(bar.high for bar in bars), min(bar.low for bar in bars)
            if trade.price < day_low * Decimal("0.95") or trade.price > day_high * Decimal("1.05"):
                results.append(self._timing_row(trade, "UNAVAILABLE", None, None, None))
                continue
            position = (trade.price - day_low) / (day_high - day_low) if day_high > day_low else Decimal("0.5")
            trade_time = trade.tradedAt.replace(tzinfo=None)
            prior = [bar for bar in bars if trade_time - timedelta(minutes=15) <= bar.timestamp.replace(tzinfo=None) < trade_time]
            future = [bar for bar in bars if trade_time < bar.timestamp.replace(tzinfo=None) <= trade_time + timedelta(minutes=30)]
            momentum = (prior[-1].close / prior[0].close - 1) if len(prior) >= 2 and prior[0].close else ZERO
            future_return = (future[-1].close / trade.price - 1) if future else None
            label = "NEUTRAL"
            if trade.side == "BUY" and position >= Decimal("0.7") and momentum >= Decimal("0.01"):
                label = "CHASE_SUCCESS" if future_return is not None and future_return > 0 else "CHASE_FAILED"
            elif trade.side == "SELL" and position <= Decimal("0.3") and momentum <= Decimal("-0.01"):
                label = "STOP_EFFECTIVE" if future_return is not None and future_return < 0 else "PANIC_SELL"
            elif (trade.side == "BUY" and position <= Decimal("0.3")) or (trade.side == "SELL" and position >= Decimal("0.7")):
                label = "GOOD_TIMING"
            results.append(self._timing_row(trade, label, position, momentum, future_return))
        cumulative_buy_pct: dict[str, Decimal] = defaultdict(lambda: ZERO)
        for item in results:
            impact = Decimal(item["accountPositionPct"]) if item["accountPositionPct"] is not None else None
            snapshot_pct = Decimal(item["snapshotPositionPct"]) if item["snapshotPositionPct"] is not None else None
            planned_pct = Decimal(item["plannedPositionPct"]) if item["plannedPositionPct"] is not None else None
            if impact is None:
                item["positionLabel"] = "POSITION_UNAVAILABLE"
                continue
            if item["side"] == "BUY":
                cumulative_buy_pct[item["symbol"]] += impact
            if planned_pct is not None and snapshot_pct is not None and snapshot_pct > planned_pct:
                item["positionLabel"] = "PLAN_EXCEEDED"
            elif impact > Decimal("30"):
                item["positionLabel"] = "OVERWEIGHT_TRADE"
            elif item["side"] == "BUY" and cumulative_buy_pct[item["symbol"]] > Decimal("30"):
                item["positionLabel"] = "DAILY_OVERWEIGHT"
            elif snapshot_pct is not None and snapshot_pct > Decimal("30"):
                item["positionLabel"] = "HIGH_CONCENTRATION"
            elif impact >= Decimal("20") or (snapshot_pct is not None and snapshot_pct >= Decimal("20")):
                item["positionLabel"] = "HIGH_POSITION"
            elif impact >= Decimal("10"):
                item["positionLabel"] = "MODERATE_POSITION"
            else:
                item["positionLabel"] = "CONTROLLED_POSITION"
        return results

    def _metrics(self, pairs: list[dict], cross_day_pairs: list[dict], turnover: Decimal, fee_rate: Decimal,
                 plan_coverage: Decimal) -> dict:
        normal = sum(1 for pair in pairs if pair["type"] == "NORMAL_T")
        reverse = sum(1 for pair in pairs if pair["type"] == "REVERSE_T")
        period_cross = sum(1 for pair in pairs if pair["type"] == "PERIOD_CROSS_DAY")
        successes = sum(1 for pair in pairs if pair["result"] == "SUCCESS")
        net = sum((Decimal(pair["netProfit"]) for pair in pairs), ZERO)
        cross_day_net = sum((Decimal(pair["netProfit"]) for pair in cross_day_pairs), ZERO)
        return {"turnover": self._money(turnover), "feeRate": str(fee_rate.quantize(Decimal("0.000001"))),
                "planCoverage": str(plan_coverage.quantize(Decimal("0.0001"))), "normalTCount": normal,
                "reverseTCount": reverse, "periodCrossDayCount": period_cross,
                "tPairCount": len(pairs), "tSuccessCount": successes,
                "tSuccessRate": str((Decimal(successes) / len(pairs) if pairs else ZERO).quantize(Decimal("0.0001"))),
                "tNetProfit": self._money(net), "crossDayPairCount": len(cross_day_pairs),
                "crossDayNetProfit": self._money(cross_day_net)}

    def _score(self, facts: DailyReviewFacts, pairs: list[dict], cross_day_pairs: list[dict], timing: list[dict],
               plan_coverage: Decimal) -> dict:
        if not facts.tradeCount:
            return {"total": None, "grade": "NO_TRADE", "profitability": 0, "tExecution": 0,
                    "timing": 0, "discipline": 0, "explanation": "当日无成交，不评分。"}
        all_pairs = pairs + cross_day_pairs
        net = sum((Decimal(pair["netProfit"]) for pair in all_pairs), ZERO)
        success_rate = Decimal(sum(pair["result"] == "SUCCESS" for pair in all_pairs)) / len(all_pairs) if all_pairs else Decimal("0.5")
        available = [item for item in timing if item["label"] != "UNAVAILABLE"]
        good = sum(item["label"] in {"GOOD_TIMING", "CHASE_SUCCESS", "STOP_EFFECTIVE", "NEUTRAL"} for item in available)
        profitability = 30 if net > 0 else (10 if net < 0 else 20)
        execution = int((success_rate * 30).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        timing_score = 15 if not available else round(good / len(available) * 25)
        position_warnings = sum(item["positionLabel"] in
                                {"PLAN_EXCEEDED", "DAILY_OVERWEIGHT", "OVERWEIGHT_TRADE", "HIGH_CONCENTRATION"}
                                for item in timing)
        discipline = max(0, round(min(plan_coverage, Decimal("1")) * 15) - min(5, position_warnings * 2))
        total = profitability + execution + timing_score + discipline
        grade = "A" if total >= 85 else "B" if total >= 70 else "C" if total >= 60 else "D"
        return {"total": total, "grade": grade, "profitability": profitability, "tExecution": execution,
                "timing": timing_score, "discipline": discipline,
                "explanation": "总分由 T 盈亏30分、T执行30分、买卖点25分、计划纪律15分构成；行情缺失时择时按中性15分。"}

    def _findings(self, facts: DailyReviewFacts, metrics: dict, timing: list[dict],
                  pairs: list[dict], cross_day_pairs: list[dict]) -> tuple[List[dict], List[str]]:
        findings: List[dict] = []
        actions: List[str] = []
        if facts.tradeCount == 0:
            findings.append({"level": "INFO", "category": "执行", "message": "当日无成交。", "factRefs": ["tradeCount"]})
        elif Decimal(metrics["planCoverage"]) < 1:
            details = [item for item in timing if not item["planned"]]
            findings.append({"level": "WARNING", "category": "纪律", "message": "存在计划外成交，需要补充交易依据。", "factRefs": ["plannedTradeCount", "trades"], "details": details})
            actions.append("为计划外成交补充入场依据、止损条件和复盘结论。")
        if metrics["tPairCount"]:
            level = "GOOD" if Decimal(metrics["tNetProfit"]) > 0 else "WARNING"
            findings.append({"level": level, "category": "T操作", "message": f"日内配对 {metrics['tPairCount']} 组，扣费后净盈亏 {metrics['tNetProfit']} 元。", "factRefs": ["trades", "totalFee"], "details": pairs})
        if metrics["crossDayPairCount"]:
            level = "GOOD" if Decimal(metrics["crossDayNetProfit"]) > 0 else "WARNING"
            findings.append({"level": level, "category": "跨日交易", "message": f"跨日配对 {metrics['crossDayPairCount']} 组，扣费后净盈亏 {metrics['crossDayNetProfit']} 元。", "factRefs": ["priorTrades", "trades"], "details": cross_day_pairs})
        chase_failed = sum(item["label"] == "CHASE_FAILED" for item in timing)
        panic = sum(item["label"] == "PANIC_SELL" for item in timing)
        if chase_failed:
            findings.append({"level": "WARNING", "category": "追涨", "message": f"发现 {chase_failed} 次追涨后回落。", "factRefs": ["trades", "marketBars"], "details": [item for item in timing if item["label"] == "CHASE_FAILED"]})
            actions.append("追涨前明确突破确认条件和失败退出位置。")
        if panic:
            findings.append({"level": "WARNING", "category": "杀跌", "message": f"发现 {panic} 次低位卖出后价格修复。", "factRefs": ["trades", "marketBars"], "details": [item for item in timing if item["label"] == "PANIC_SELL"]})
            actions.append("区分计划止损与盘中恐慌卖出，预先设置触发条件。")
        position_warnings = sum(item["positionLabel"] in
                                {"PLAN_EXCEEDED", "DAILY_OVERWEIGHT", "OVERWEIGHT_TRADE", "HIGH_CONCENTRATION"}
                                for item in timing)
        if position_warnings:
            details = [item for item in timing if item["positionLabel"] in
                       {"PLAN_EXCEEDED", "DAILY_OVERWEIGHT", "OVERWEIGHT_TRADE", "HIGH_CONCENTRATION"}]
            findings.append({"level": "WARNING", "category": "仓位",
                             "message": f"发现 {position_warnings} 笔仓位偏重或超过计划的操作。",
                             "factRefs": ["trades", "holdingSnapshots"], "details": details})
            actions.append("下单前核对单笔资金占比、单股总仓位和计划仓位上限。")
        missing_positions = sum(item["positionLabel"] == "POSITION_UNAVAILABLE" for item in timing)
        if missing_positions:
            findings.append({"level": "INFO", "category": "仓位数据",
                             "message": f"有 {missing_positions} 笔成交缺少当日资产快照，无法评价仓位。",
                             "factRefs": ["trades", "holdingSnapshots"],
                             "details": [item for item in timing if item["positionLabel"] == "POSITION_UNAVAILABLE"]})
            actions.append("补充对应交易日收盘后的最新资产快照，并填写快照实际生成时间。")
        if not actions:
            actions.append("继续完整记录成交时间、手续费和计划依据。")
        return findings, actions

    @staticmethod
    def _timing_row(trade: ReviewTrade, label: str, position: Optional[Decimal],
                    momentum: Optional[Decimal], future_return: Optional[Decimal]) -> dict:
        return {"symbol": trade.symbol, "name": trade.name, "side": trade.side,
                "tradedAt": trade.tradedAt.isoformat(), "price": str(trade.price), "label": label,
                "planned": trade.tradePlanId is not None,
                "amount": DailyReviewEngine._money(trade.amount or trade.price * trade.quantity),
                "accountPositionPct": None if trade.accountPositionPct is None else str(trade.accountPositionPct.quantize(Decimal("0.0001"))),
                "snapshotPositionPct": None if trade.snapshotPositionPct is None else str(trade.snapshotPositionPct.quantize(Decimal("0.0001"))),
                "plannedPositionPct": None if trade.plannedPositionPct is None else str(trade.plannedPositionPct.quantize(Decimal("0.0001"))),
                "positionDataQuality": trade.positionDataQuality,
                "rangePosition": None if position is None else str(position.quantize(Decimal("0.0001"))),
                "pre15mReturn": None if momentum is None else str(momentum.quantize(Decimal("0.0001"))),
                "post30mReturn": None if future_return is None else str(future_return.quantize(Decimal("0.0001")))}

    @staticmethod
    def _money(value: Decimal) -> str:
        return str(value.quantize(MONEY, rounding=ROUND_HALF_UP))
