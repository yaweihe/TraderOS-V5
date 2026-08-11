import asyncio
import os

from fastapi import FastAPI, File, HTTPException, Query, UploadFile

from .alerts import AlertEventTracker, MarketDataAlertEvaluator
from .cache import (CacheUnavailable, InMemoryMarketDataCache,
                    RedisMarketDataCache, ResilientMarketDataCache)
from .models import DataEnvelope, Period
from .monitoring import MarketDataMonitor
from .observability import RequestTracingMiddleware
from .operational_state import RedisOperationalStateStore
from .providers import (EastmoneyProvider, FixtureProvider, ProviderUnavailable,
                        QuantDashProvider, TdxProvider, TencentSinaProvider,
                        TonghuashunProvider, TushareProvider)
from .rate_limit import UpstreamRateLimiter
from .security import InternalServiceAuthMiddleware, SecurityHeadersMiddleware
from .uploads import valid_image_content
from .service import MarketDataService
from .analysis import AnalysisEngine, AnalysisRequest, SAMPLE_STRATEGY, StrategySpec, validate_strategy
from .ocr import ScreenshotOcrService
from .review import DailyReviewEngine, DailyReviewFacts, ReviewBar

app = FastAPI(title="TraderOS Data Platform", version="5.0.0")
app.add_middleware(
    InternalServiceAuthMiddleware,
    token=os.getenv("INTERNAL_SERVICE_TOKEN", ""),
)
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(RequestTracingMiddleware)
provider_timeout = float(os.getenv("MARKET_DATA_TIMEOUT_SECONDS", "5"))
providers = [
    TonghuashunProvider(provider_timeout),
    EastmoneyProvider(provider_timeout),
    QuantDashProvider(),
    TencentSinaProvider(provider_timeout),
    TushareProvider(),
]
tdx_base_url = os.getenv("TDX_BASE_URL", "").strip()
if tdx_base_url:
    providers.append(TdxProvider(tdx_base_url, provider_timeout))
if os.getenv("ENABLE_FIXTURE_FALLBACK", "false").lower() == "true":
    providers.append(FixtureProvider("fixture-fallback"))
memory_cache = InMemoryMarketDataCache()
redis_url = os.getenv("REDIS_URL", "").strip()
try:
    market_cache = (ResilientMarketDataCache(RedisMarketDataCache(redis_url), memory_cache)
                    if redis_url else memory_cache)
except CacheUnavailable:
    market_cache = memory_cache
service = MarketDataService(
    providers,
    ttl_seconds=int(os.getenv("MARKET_DATA_CACHE_TTL_SECONDS", "15")),
    circuit_failure_threshold=int(os.getenv("MARKET_DATA_CIRCUIT_FAILURE_THRESHOLD", "3")),
    circuit_cooldown_seconds=int(os.getenv("MARKET_DATA_CIRCUIT_COOLDOWN_SECONDS", "60")),
    cache=market_cache,
    rate_limiter=UpstreamRateLimiter(
        float(os.getenv("MARKET_DATA_PROVIDER_REQUESTS_PER_SECOND", "5"))),
)
analysis_engine = AnalysisEngine(service)
ocr_service = ScreenshotOcrService()
review_engine = DailyReviewEngine()
alert_evaluator = MarketDataAlertEvaluator(
    min_attempts=int(os.getenv("MARKET_DATA_ALERT_MIN_ATTEMPTS", "5")),
    warning_success_rate=float(os.getenv("MARKET_DATA_ALERT_WARNING_SUCCESS_RATE", "0.8")),
    critical_success_rate=float(os.getenv("MARKET_DATA_ALERT_CRITICAL_SUCCESS_RATE", "0.2")),
    warning_average_latency_ms=float(os.getenv("MARKET_DATA_ALERT_WARNING_LATENCY_MS", "2000")),
)
alert_tracker = AlertEventTracker(
    max_events=int(os.getenv("MARKET_DATA_ALERT_HISTORY_LIMIT", "200")))
monitor_enabled = os.getenv("MARKET_DATA_MONITOR_ENABLED", "false").lower() == "true"
monitor_symbols = [item.strip() for item in os.getenv(
    "MARKET_DATA_MONITOR_SYMBOLS", "000001").split(",")
    if len(item.strip()) == 6 and item.strip().isdigit()]
monitor_symbols = monitor_symbols or ["000001"]
monitor_periods = []
for item in os.getenv("MARKET_DATA_MONITOR_PERIODS", "5m,15m,2h,1d").split(","):
    try:
        monitor_periods.append(Period(item.strip()))
    except ValueError:
        continue
monitor_periods = monitor_periods or [Period.DAY_1]
operational_state = RedisOperationalStateStore(redis_url) if redis_url else None
market_monitor = MarketDataMonitor(
    service, alert_evaluator, alert_tracker, monitor_symbols, monitor_periods,
    interval_seconds=int(os.getenv("MARKET_DATA_MONITOR_INTERVAL_SECONDS", "300")),
    state_store=operational_state,
)
monitor_task: asyncio.Task | None = None


@app.on_event("startup")
async def start_market_monitor() -> None:
    global monitor_task
    await market_monitor.restore()
    if monitor_enabled:
        monitor_task = asyncio.create_task(market_monitor.run_forever())


@app.on_event("shutdown")
async def stop_market_monitor() -> None:
    await market_monitor.persist()
    market_monitor.stop()
    if monitor_task:
        await monitor_task


@app.get("/health")
async def health() -> dict:
    return {"status": "UP", "service": "quant-service",
            "marketDataProviders": [provider.code for provider in service.providers],
            "marketDataStatus": service.provider_status(),
            "marketDataCache": service.cache_status(),
            "marketDataRateLimit": service.rate_limit_status()}


@app.get("/internal/v1/market-data/{symbol}/quote", response_model=DataEnvelope)
async def quote(symbol: str) -> DataEnvelope:
    try:
        return await service.quote(symbol)
    except ProviderUnavailable as exc:
        raise HTTPException(status_code=503, detail={"code": "UPSTREAM_UNAVAILABLE"}) from exc


@app.get("/internal/v1/metrics/market-data")
async def market_data_metrics() -> dict:
    """Expose non-sensitive provider telemetry for monitoring and alert evaluation."""
    return service.metrics_snapshot()


@app.get("/internal/v1/alerts/market-data")
async def market_data_alerts() -> dict:
    """Evaluate current provider telemetry without sending external notifications."""
    return alert_evaluator.evaluate(service.metrics_snapshot(), service.provider_status())


@app.get("/internal/v1/alerts/market-data/history")
async def market_data_alert_history() -> dict:
    return alert_tracker.snapshot()


@app.get("/internal/v1/monitoring/market-data/status")
async def market_data_monitor_status() -> dict:
    return market_monitor.status(monitor_enabled)


@app.post("/internal/v1/monitoring/market-data/scan")
async def scan_market_data_now() -> dict:
    """Run one monitoring cycle for local drills without enabling the scheduler."""
    return await market_monitor.scan_once()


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


@app.get("/internal/v1/data-quality/{symbol}")
async def data_quality(symbol: str) -> dict:
    """Return one consolidated, partially degradable market-data quality report."""
    return await service.quality_report(symbol)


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
        if not valid_image_content(file.content_type, content):
            raise HTTPException(status_code=415, detail={"code": "IMAGE_CONTENT_TYPE_MISMATCH"})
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
