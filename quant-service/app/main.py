import os

from fastapi import FastAPI, File, HTTPException, Query, UploadFile

from .models import DataEnvelope, Period
from .providers import FixtureProvider, ProviderUnavailable, TdxProvider
from .service import MarketDataService
from .analysis import AnalysisEngine, AnalysisRequest, SAMPLE_STRATEGY, StrategySpec, validate_strategy
from .ocr import ScreenshotOcrService
from .review import DailyReviewEngine, DailyReviewFacts, ReviewBar

app = FastAPI(title="TraderOS Data Platform", version="5.0.0")
tdx_base_url = os.getenv("TDX_BASE_URL")
providers = ([TdxProvider(
    tdx_base_url,
    float(os.getenv("TDX_TIMEOUT_SECONDS", "3")),
)] if tdx_base_url else []) + [FixtureProvider("fixture-fallback")]
service = MarketDataService(providers)
analysis_engine = AnalysisEngine(service)
ocr_service = ScreenshotOcrService()
review_engine = DailyReviewEngine()


@app.get("/health")
async def health() -> dict:
    return {"status": "UP", "service": "quant-service",
            "marketDataProviders": [provider.code for provider in service.providers]}


@app.get("/internal/v1/market-data/{symbol}/quote", response_model=DataEnvelope)
async def quote(symbol: str) -> DataEnvelope:
    try:
        return await service.quote(symbol)
    except ProviderUnavailable as exc:
        raise HTTPException(status_code=503, detail={"code": "UPSTREAM_UNAVAILABLE"}) from exc


@app.get("/internal/v1/market-data/{symbol}/klines", response_model=DataEnvelope)
async def klines(
    symbol: str,
    period: Period = Period.DAY_1,
    limit: int = Query(default=60, ge=1, le=500),
) -> DataEnvelope:
    try:
        return await service.klines(symbol, period, limit)
    except ProviderUnavailable as exc:
        raise HTTPException(status_code=503, detail={"code": "UPSTREAM_UNAVAILABLE"}) from exc


@app.get("/internal/v1/engine/capabilities")
async def capabilities() -> dict:
    return {"plugins": ["sma", "rate_of_change", "normalized_range", "price_to_sma",
                        "ma_proximity", "ma_spread", "volume_ratio"],
            "ruleOperators": ["eq", "ne", "gt", "gte", "lt", "lte", "between", "in", "exists"],
            "ruleActions": ["block_conclusion", "set_permission", "reduce_confidence", "limit_position"],
            "engineVersion": "5.0.0-phase4"}


@app.get("/internal/v1/strategies/sample")
async def sample_strategy() -> StrategySpec:
    return SAMPLE_STRATEGY


@app.post("/internal/v1/configs/validate")
async def validate_config(strategy: StrategySpec) -> dict:
    errors = validate_strategy(strategy)
    return {"valid": not errors, "errors": errors}


@app.post("/internal/v1/analyses")
async def analyze(request: AnalysisRequest) -> dict:
    try:
        return await analysis_engine.analyze(request)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={"code": "INVALID_STRATEGY", "message": str(exc)}) from exc


@app.post("/internal/v1/ocr/trade-screenshots")
async def recognize_trade_screenshots(files: list[UploadFile] = File(...)) -> dict:
    """识别一至四张同一笔交易截图；不返回 OCR 原始全文。"""
    if not 1 <= len(files) <= 4:
        raise HTTPException(status_code=422, detail={"code": "INVALID_FILE_COUNT"})
    images = []
    for file in files:
        if file.content_type not in {"image/png", "image/jpeg"}:
            raise HTTPException(status_code=415, detail={"code": "UNSUPPORTED_FILE_TYPE"})
        content = await file.read()
        if not content or len(content) > 10 * 1024 * 1024:
            raise HTTPException(status_code=422, detail={"code": "INVALID_FILE_SIZE"})
        images.append(content)
    return ocr_service.recognize(images)


@app.post("/internal/v1/review-tasks")
async def create_review(request: DailyReviewFacts) -> dict:
    """补充可用的分钟行情后，根据脱敏结构化事实生成可追溯复盘。"""
    for symbol in {trade.symbol for trade in request.trades}:
        if request.marketBars.get(symbol):
            continue
        try:
            envelope = await service.klines(symbol, Period.MIN_5, 120)
            request.marketBars[symbol] = [ReviewBar.model_validate(row.model_dump()) for row in envelope.data]
        except ProviderUnavailable:
            request.marketBars[symbol] = []
    return review_engine.generate(request)
