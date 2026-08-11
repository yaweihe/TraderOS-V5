from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Callable, Dict, List, Set

from pydantic import BaseModel, Field, model_validator

from .models import KLine, Period
from .service import MarketDataService


class IndicatorSpec(BaseModel):
    id: str
    plugin: str
    timeframe: Period = Period.DAY_1
    params: Dict[str, float] = {}
    dependsOn: List[str] = []


class TransformSpec(BaseModel):
    type: str = "linear"
    min: float
    max: float

    @model_validator(mode="after")
    def validate_range(self):
        if self.max <= self.min:
            raise ValueError("transform max must be greater than min")
        if self.type not in {"linear", "inverse_linear"}:
            raise ValueError("unsupported transform")
        return self


class ComponentSpec(BaseModel):
    indicator: str
    weight: float = Field(default=1, gt=0)
    transform: TransformSpec


class DimensionSpec(BaseModel):
    id: str
    weight: float = Field(gt=0)
    components: List[ComponentSpec] = Field(min_length=1)


class StrategySpec(BaseModel):
    key: str
    version: int = Field(ge=1)
    minimumDataQuality: float = Field(default=0.5, ge=0, le=1)
    indicators: List[IndicatorSpec] = Field(min_length=1)
    dimensions: List[DimensionSpec] = Field(min_length=1)
    rules: List[Dict[str, Any]] = []


class AnalysisRequest(BaseModel):
    symbol: str
    strategy: StrategySpec
    snapshot: "AnalysisSnapshot | None" = None


class AnalysisSnapshot(BaseModel):
    """重放所需的标准化行情与质量证据，不包含供应商原始响应。"""
    datasets: Dict[Period, List[KLine]]
    qualityScores: Dict[Period, float]
    qualityAllowed: Dict[Period, bool]
    evidence: List[Dict[str, Any]]


@dataclass(frozen=True)
class Plugin:
    calculate: Callable[[List[KLine], Dict[str, float], Dict[str, float]], float]


def _window(params: Dict[str, float], default: int) -> int:
    value = int(params.get("window", default))
    if value < 2:
        raise ValueError("window must be at least 2")
    return value


def sma(rows: List[KLine], params: Dict[str, float], _: Dict[str, float]) -> float:
    window = _window(params, 20)
    if len(rows) < window:
        raise ValueError("insufficient rows for sma")
    return float(sum((row.close for row in rows[-window:]), Decimal(0)) / window)


def rate_of_change(rows: List[KLine], params: Dict[str, float], _: Dict[str, float]) -> float:
    window = _window(params, 10)
    if len(rows) <= window:
        raise ValueError("insufficient rows for rate_of_change")
    start = rows[-window - 1].close
    return float((rows[-1].close - start) / start)


def normalized_range(rows: List[KLine], params: Dict[str, float], _: Dict[str, float]) -> float:
    window = _window(params, 14)
    if len(rows) < window:
        raise ValueError("insufficient rows for normalized_range")
    sample = rows[-window:]
    high = max(row.high for row in sample)
    low = min(row.low for row in sample)
    return float((high - low) / sample[-1].close)


def price_to_sma(rows: List[KLine], params: Dict[str, float], _: Dict[str, float]) -> float:
    """返回最新收盘价相对指定均线的偏离率，跨股票可比较。"""
    window = _window(params, 20)
    if len(rows) < window:
        raise ValueError("insufficient rows for price_to_sma")
    average = sum((row.close for row in rows[-window:]), Decimal(0)) / window
    return float(rows[-1].close / average - 1)


def ma_proximity(rows: List[KLine], params: Dict[str, float], _: Dict[str, float]) -> float:
    """返回价格到均线的绝对距离，用于描述回踩接近程度而非预测方向。"""
    return abs(price_to_sma(rows, params, _))


def ma_spread(rows: List[KLine], params: Dict[str, float], _: Dict[str, float]) -> float:
    """以最新价格归一化两条均线的距离，用于识别收敛状态。"""
    fast = int(params.get("fastWindow", 5))
    slow = int(params.get("slowWindow", 20))
    if fast < 2 or slow <= fast or len(rows) < slow:
        raise ValueError("invalid or insufficient rows for ma_spread")
    fast_ma = sum((row.close for row in rows[-fast:]), Decimal(0)) / fast
    slow_ma = sum((row.close for row in rows[-slow:]), Decimal(0)) / slow
    return float(abs(fast_ma - slow_ma) / rows[-1].close)


def volume_ratio(rows: List[KLine], params: Dict[str, float], _: Dict[str, float]) -> float:
    """最新一根成交量相对历史窗口均量的比例；小于1表示相对缩量。"""
    window = _window(params, 20)
    if len(rows) <= window:
        raise ValueError("insufficient rows for volume_ratio")
    baseline = sum(row.volume for row in rows[-window - 1:-1]) / window
    return float(rows[-1].volume / baseline) if baseline else 0.0


PLUGINS: Dict[str, Plugin] = {
    "sma": Plugin(sma),
    "rate_of_change": Plugin(rate_of_change),
    "normalized_range": Plugin(normalized_range),
    "price_to_sma": Plugin(price_to_sma),
    "ma_proximity": Plugin(ma_proximity),
    "ma_spread": Plugin(ma_spread),
    "volume_ratio": Plugin(volume_ratio),
}


def validate_strategy(strategy: StrategySpec) -> List[str]:
    """发布前静态校验策略引用、插件存在性和依赖图完整性。"""
    errors: List[str] = []
    ids = [item.id for item in strategy.indicators]
    if len(ids) != len(set(ids)):
        errors.append("indicator ids must be unique")
    known = set(ids)
    for item in strategy.indicators:
        if item.plugin not in PLUGINS:
            errors.append(f"unknown plugin: {item.plugin}")
        for dependency in item.dependsOn:
            if dependency not in known:
                errors.append(f"unknown dependency: {dependency}")
    for dimension in strategy.dimensions:
        for component in dimension.components:
            if component.indicator not in known:
                errors.append(f"unknown indicator: {component.indicator}")
    try:
        topological_order(strategy.indicators)
    except ValueError as exc:
        errors.append(str(exc))
    errors.extend(validate_rules(strategy.rules))
    return errors


RULE_OPERATORS = {"eq", "ne", "gt", "gte", "lt", "lte", "between", "in", "exists"}
RULE_ACTIONS = {"block_conclusion", "set_permission", "reduce_confidence", "limit_position"}


def validate_rules(rules: List[Dict[str, Any]]) -> List[str]:
    """只接受结构化白名单 DSL，禁止动态表达式和任意代码。"""
    errors: List[str] = []
    ids = [rule.get("id") for rule in rules]
    if any(not value for value in ids) or len(ids) != len(set(ids)):
        errors.append("rule ids must be present and unique")

    def validate_condition(value: Any, path: str) -> None:
        if not isinstance(value, dict):
            errors.append(f"{path} must be an object")
            return
        combinators = [key for key in ("all", "any", "not") if key in value]
        if combinators:
            if len(combinators) != 1 or len(value) != 1:
                errors.append(f"{path} must contain one logical operator")
                return
            key = combinators[0]
            children = value[key]
            if key == "not":
                validate_condition(children, f"{path}.not")
            elif not isinstance(children, list) or not children:
                errors.append(f"{path}.{key} must be a non-empty list")
            else:
                for index, child in enumerate(children):
                    validate_condition(child, f"{path}.{key}[{index}]")
            return
        if not isinstance(value.get("fact"), str) or not value["fact"]:
            errors.append(f"{path}.fact is required")
        if value.get("op") not in RULE_OPERATORS:
            errors.append(f"{path}.op is unsupported")
        if value.get("op") != "exists" and "value" not in value:
            errors.append(f"{path}.value is required")

    for index, rule in enumerate(rules):
        if not isinstance(rule.get("priority"), int):
            errors.append(f"rules[{index}].priority must be an integer")
        validate_condition(rule.get("when"), f"rules[{index}].when")
        actions = rule.get("then")
        if not isinstance(actions, list) or not actions:
            errors.append(f"rules[{index}].then must be a non-empty list")
            continue
        for action_index, action in enumerate(actions):
            if not isinstance(action, dict) or action.get("action") not in RULE_ACTIONS:
                errors.append(f"rules[{index}].then[{action_index}].action is unsupported")
                continue
            action_type = action["action"]
            value = action.get("value")
            if action_type == "set_permission" and value not in {"BLOCKED", "OBSERVE", "PLAN_ALLOWED"}:
                errors.append(f"rules[{index}].then[{action_index}].value is an invalid permission")
            if action_type == "reduce_confidence" and (not isinstance(value, (int, float)) or not 0 <= value <= 1):
                errors.append(f"rules[{index}].then[{action_index}].value must be between 0 and 1")
            if action_type == "limit_position" and (not isinstance(value, (int, float)) or not 0 < value <= 100):
                errors.append(f"rules[{index}].then[{action_index}].value must be between 0 and 100")
    return errors


def topological_order(specs: List[IndicatorSpec]) -> List[IndicatorSpec]:
    """生成确定性的指标执行顺序，并在发现循环依赖时拒绝配置。"""
    by_id = {item.id: item for item in specs}
    temporary: Set[str] = set()
    permanent: Set[str] = set()
    result: List[IndicatorSpec] = []

    def visit(item_id: str) -> None:
        if item_id in permanent:
            return
        if item_id in temporary:
            raise ValueError("indicator dependency cycle detected")
        temporary.add(item_id)
        for dependency in by_id[item_id].dependsOn:
            if dependency in by_id:
                visit(dependency)
        temporary.remove(item_id)
        permanent.add(item_id)
        result.append(by_id[item_id])

    for item in specs:
        visit(item.id)
    return result


def _score(value: float, transform: TransformSpec) -> float:
    ratio = (value - transform.min) / (transform.max - transform.min)
    bounded = min(1.0, max(0.0, ratio))
    if transform.type == "inverse_linear":
        bounded = 1 - bounded
    return round(bounded * 100, 4)


def evaluate_rules(rules: List[Dict[str, Any]], facts: Dict[str, Any]) -> Dict[str, Any]:
    """按优先级执行白名单规则；阻断结论不可逆，仓位限制始终取最严格值。"""
    permission = "OBSERVE"
    permission_priority = None
    position_limit = None
    confidence_factor = 1.0
    blocked = False
    trace = []
    adjustments = []

    def condition(node: Dict[str, Any]) -> tuple[bool, Dict[str, Any]]:
        if "all" in node:
            children = [condition(child) for child in node["all"]]
            return all(value for value, _ in children), {"operator": "all", "children": [item for _, item in children]}
        if "any" in node:
            children = [condition(child) for child in node["any"]]
            return any(value for value, _ in children), {"operator": "any", "children": [item for _, item in children]}
        if "not" in node:
            value, child = condition(node["not"])
            return not value, {"operator": "not", "child": child}
        actual = facts.get(node["fact"])
        expected = node.get("value")
        operator = node["op"]
        if operator == "exists": matched = actual is not None
        elif operator == "eq": matched = actual == expected
        elif operator == "ne": matched = actual != expected
        elif operator == "gt": matched = actual is not None and actual > expected
        elif operator == "gte": matched = actual is not None and actual >= expected
        elif operator == "lt": matched = actual is not None and actual < expected
        elif operator == "lte": matched = actual is not None and actual <= expected
        elif operator == "between": matched = actual is not None and expected[0] <= actual <= expected[1]
        else: matched = actual in expected
        return matched, {"fact": node["fact"], "operator": operator, "actual": actual,
                         "expected": expected, "matched": matched}

    for rule in sorted(rules, key=lambda item: (-item["priority"], item["id"])):
        matched, evaluation = condition(rule["when"])
        executed = []
        if matched:
            for action in rule["then"]:
                action_type = action["action"]
                if action_type == "block_conclusion":
                    blocked = True
                    permission = "BLOCKED"
                    executed.append(action)
                elif action_type == "set_permission" and not blocked and permission_priority is None:
                    permission = action.get("value", "OBSERVE")
                    permission_priority = rule["priority"]
                    executed.append(action)
                elif action_type == "limit_position":
                    value = float(action.get("value", 0))
                    position_limit = value if position_limit is None else min(position_limit, value)
                    executed.append(action)
                elif action_type == "reduce_confidence":
                    confidence_factor *= max(0.0, min(1.0, float(action.get("value", 1))))
                    executed.append(action)
            adjustments.extend({"ruleId": rule["id"], **action} for action in executed)
        trace.append({"ruleId": rule["id"], "priority": rule["priority"], "matched": matched,
                      "evaluation": evaluation, "executedActions": executed})
    return {"permission": permission, "positionLimitPct": position_limit,
            "confidenceFactor": round(confidence_factor, 4), "blocked": blocked,
            "riskAdjustments": adjustments, "ruleExecutionTrace": trace}


class AnalysisEngine:
    """执行数据质量门控、指标 DAG、维度评分和多周期摘要。

    引擎只消费统一 K 线模型，不感知具体行情供应商，也不执行用户脚本。
    """

    def __init__(self, market_data: MarketDataService):
        self.market_data = market_data

    async def analyze(self, request: AnalysisRequest) -> Dict[str, Any]:
        """使用指定策略快照分析标的，并返回可重放的解释轨迹。"""
        errors = validate_strategy(request.strategy)
        if errors:
            raise ValueError("; ".join(errors))

        periods = {item.timeframe for item in request.strategy.indicators}
        if request.snapshot is not None:
            missing = periods - set(request.snapshot.datasets)
            if missing:
                raise ValueError(f"snapshot missing periods: {','.join(sorted(item.value for item in missing))}")
            datasets = {period: request.snapshot.datasets[period] for period in periods}
            quality_scores = [request.snapshot.qualityScores[period] for period in periods]
            quality_allowed = [request.snapshot.qualityAllowed[period] for period in periods]
            evidence = request.snapshot.evidence
        else:
            datasets = {}
            quality_by_period = {}
            allowed_by_period = {}
            evidence = []
            for period in periods:
                required = max((int(max(item.params.values(), default=0)) for item in request.strategy.indicators
                                if item.timeframe == period), default=0)
                envelope = await self.market_data.klines(request.symbol, period, max(120, required + 5))
                datasets[period] = envelope.data
                quality_by_period[period] = envelope.quality.overall
                allowed_by_period[period] = envelope.quality.decisionAllowed
                evidence.append({"timeframe": period.value, **envelope.evidence.model_dump(mode="json")})
            quality_scores = [quality_by_period[period] for period in periods]
            quality_allowed = [allowed_by_period[period] for period in periods]

        snapshot = AnalysisSnapshot(
            datasets=datasets,
            qualityScores={period: quality_scores[index] for index, period in enumerate(periods)},
            qualityAllowed={period: quality_allowed[index] for index, period in enumerate(periods)},
            evidence=evidence,
        ).model_dump(mode="json")

        overall_quality = min(quality_scores)
        if not all(quality_allowed) or overall_quality < request.strategy.minimumDataQuality:
            return {
                "status": "INSUFFICIENT_DATA",
                "symbol": request.symbol,
                "dataQuality": overall_quality,
                "decisionAllowed": False,
                "explanation": [{"type": "quality_gate", "passed": False}],
                "_inputSnapshot": snapshot,
            }

        values: Dict[str, float] = {}
        trace = []
        for item in topological_order(request.strategy.indicators):
            value = PLUGINS[item.plugin].calculate(datasets[item.timeframe], item.params, values)
            values[item.id] = value
            trace.append({
                "type": "indicator",
                "id": item.id,
                "plugin": item.plugin,
                "timeframe": item.timeframe.value,
                "value": round(value, 8),
                "dependsOn": item.dependsOn,
            })

        dimensions = []
        weighted_total = 0.0
        total_weight = sum(item.weight for item in request.strategy.dimensions)
        for dimension in request.strategy.dimensions:
            component_weight = sum(item.weight for item in dimension.components)
            component_results = []
            dimension_score = 0.0
            for component in dimension.components:
                score = _score(values[component.indicator], component.transform)
                dimension_score += score * component.weight / component_weight
                component_results.append({"indicator": component.indicator, "score": score})
            dimension_score = round(dimension_score, 2)
            weighted_total += dimension_score * dimension.weight / total_weight
            dimensions.append({"id": dimension.id, "score": dimension_score, "components": component_results})

        total = round(weighted_total, 2)
        rule_facts = {"quality.overall": overall_quality, "score.total": total}
        rule_facts.update({f"indicator.{key}": value for key, value in values.items()})
        rule_facts.update({f"dimension.{item['id']}": item["score"] for item in dimensions})
        rules = evaluate_rules(request.strategy.rules, rule_facts)
        adjusted_confidence = round(overall_quality * rules["confidenceFactor"], 4)
        return {
            "status": "COMPLETED",
            "symbol": request.symbol,
            "score": total,
            "rating": "A" if total >= 85 else "B" if total >= 70 else "C" if total >= 55 else "D",
            "confidence": adjusted_confidence,
            "decisionAllowed": not rules["blocked"],
            "permission": rules["permission"],
            "positionLimitPct": rules["positionLimitPct"],
            "dataQuality": round(overall_quality, 4),
            "strategy": {"key": request.strategy.key, "version": request.strategy.version},
            "dimensions": dimensions,
            "multiTimeframe": self._multi_timeframe(datasets),
            "dataEvidence": evidence,
            "explanation": trace,
            "riskAdjustments": rules["riskAdjustments"],
            "ruleExecutionTrace": rules["ruleExecutionTrace"],
            "_inputSnapshot": snapshot,
        }

    @staticmethod
    def _multi_timeframe(datasets: Dict[Period, List[KLine]]) -> List[Dict[str, Any]]:
        """将各周期标准化为方向和强度；它是描述性摘要而非买卖信号。"""
        result = []
        for period, rows in sorted(datasets.items(), key=lambda item: item[0].value):
            start = rows[-20].close
            strength = float((rows[-1].close - start) / start)
            result.append({
                "timeframe": period.value,
                "trend": "UP" if strength > 0.01 else "DOWN" if strength < -0.01 else "SIDEWAYS",
                "strength": round(strength, 6),
            })
        return result


SAMPLE_STRATEGY = StrategySpec.model_validate({
    "key": "phase2-balanced-demo",
    "version": 1,
    "minimumDataQuality": 0.65,
    "indicators": [
        {"id": "momentum_5m", "plugin": "rate_of_change", "timeframe": "5m", "params": {"window": 12}},
        {"id": "momentum_15m", "plugin": "rate_of_change", "timeframe": "15m", "params": {"window": 12}},
        {"id": "trend_2h", "plugin": "rate_of_change", "timeframe": "2h", "params": {"window": 20}},
        {"id": "daily_range", "plugin": "normalized_range", "timeframe": "1d", "params": {"window": 14}},
    ],
    "dimensions": [
        {"id": "trend", "weight": 0.7, "components": [
            {"indicator": "momentum_5m", "weight": 0.2, "transform": {"type": "linear", "min": -0.03, "max": 0.05}},
            {"indicator": "momentum_15m", "weight": 0.3, "transform": {"type": "linear", "min": -0.03, "max": 0.06}},
            {"indicator": "trend_2h", "weight": 0.5, "transform": {"type": "linear", "min": -0.05, "max": 0.12}},
        ]},
        {"id": "stability", "weight": 0.3, "components": [
            {"indicator": "daily_range", "transform": {"type": "inverse_linear", "min": 0.01, "max": 0.18}},
        ]},
    ],
})
