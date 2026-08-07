from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import List, Union

from pydantic import BaseModel, Field


class Period(str, Enum):
    MIN_5 = "5m"
    MIN_15 = "15m"
    HOUR_2 = "2h"
    DAY_1 = "1d"


class Quote(BaseModel):
    market: str = "CN"
    symbol: str
    price: Decimal
    changePercent: Decimal
    volume: int
    amount: Decimal
    observedAt: datetime


class KLine(BaseModel):
    timestamp: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: int


class SourceEvidence(BaseModel):
    source: str
    observedAt: datetime
    receivedAt: datetime
    stale: bool
    fallbackUsed: bool


class QualityReport(BaseModel):
    overall: float = Field(ge=0, le=1)
    completeness: float = Field(ge=0, le=1)
    freshness: float = Field(ge=0, le=1)
    consistency: float = Field(ge=0, le=1)
    decisionAllowed: bool
    flags: list[str] = []


class DataEnvelope(BaseModel):
    data: Union[Quote, List[KLine]]
    evidence: SourceEvidence
    quality: QualityReport
