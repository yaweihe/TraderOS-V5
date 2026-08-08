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


class AnalysisRequest(BaseModel):
    symbol: str
    strategy: StrategySpec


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


PLUGINS: Dict[str, Plugin] = {
    "sma": Plugin(sma),
    "rate_of_change": Plugin(rate_of_change),
    "normalized_range": Plugin(normalized_range),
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
        datasets = {}
        quality_scores = []
        evidence = []
        for period in periods:
            envelope = await self.market_data.klines(request.symbol, period, 120)
            datasets[period] = envelope.data
            quality_scores.append(envelope.quality.overall)
            evidence.append({"timeframe": period.value, **envelope.evidence.model_dump(mode="json")})

        overall_quality = min(quality_scores)
        if overall_quality < request.strategy.minimumDataQuality:
            return {
                "status": "INSUFFICIENT_DATA",
                "symbol": request.symbol,
                "dataQuality": overall_quality,
                "decisionAllowed": False,
                "explanation": [{"type": "quality_gate", "passed": False}],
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
        return {
            "status": "COMPLETED",
            "symbol": request.symbol,
            "score": total,
            "rating": "A" if total >= 85 else "B" if total >= 70 else "C" if total >= 55 else "D",
            "confidence": round(overall_quality, 4),
            "decisionAllowed": True,
            "dataQuality": round(overall_quality, 4),
            "strategy": {"key": request.strategy.key, "version": request.strategy.version},
            "dimensions": dimensions,
            "multiTimeframe": self._multi_timeframe(datasets),
            "dataEvidence": evidence,
            "explanation": trace,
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
