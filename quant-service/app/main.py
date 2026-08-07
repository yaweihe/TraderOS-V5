from fastapi import FastAPI, HTTPException, Query

from .models import DataEnvelope, Period
from .providers import FixtureProvider, ProviderUnavailable
from .service import MarketDataService

app = FastAPI(title="TraderOS Data Platform", version="5.0.0")
service = MarketDataService([
    FixtureProvider("fixture-primary", fail_symbols={"000002"}),
    FixtureProvider("fixture-secondary"),
])


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "UP", "service": "quant-service"}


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

