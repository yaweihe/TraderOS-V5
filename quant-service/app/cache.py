from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Protocol

from .models import DataEnvelope


class CacheUnavailable(RuntimeError):
    """Raised when a shared cache cannot complete an operation."""


class MarketDataCache(Protocol):
    name: str

    async def get(self, key: str) -> DataEnvelope | None: ...

    async def set(self, key: str, value: DataEnvelope, ttl_seconds: int) -> None: ...

    def status(self) -> dict: ...


@dataclass
class _MemoryEntry:
    value: DataEnvelope
    expires_at: float


class InMemoryMarketDataCache:
    """Process-local fallback used in tests and when Redis is not configured."""

    name = "memory"

    def __init__(self):
        self.entries: dict[str, _MemoryEntry] = {}

    async def get(self, key: str) -> DataEnvelope | None:
        entry = self.entries.get(key)
        return entry.value if entry and entry.expires_at > time.monotonic() else None

    async def set(self, key: str, value: DataEnvelope, ttl_seconds: int) -> None:
        self.entries[key] = _MemoryEntry(value, time.monotonic() + ttl_seconds)

    def status(self) -> dict:
        return {"backend": self.name, "shared": False, "available": True}


class RedisMarketDataCache:
    """Redis-backed cache containing only normalized market-data envelopes."""

    name = "redis"

    def __init__(self, url: str | None = None, client=None, key_prefix: str = "traderos:market-data:"):
        if client is None:
            try:
                import redis.asyncio as redis
                client = redis.from_url(url, decode_responses=True)
            except (ImportError, ValueError) as exc:
                raise CacheUnavailable("redis client unavailable") from exc
        self.client = client
        self.key_prefix = key_prefix

    async def get(self, key: str) -> DataEnvelope | None:
        try:
            payload = await self.client.get(f"{self.key_prefix}{key}")
            return DataEnvelope.model_validate_json(payload) if payload else None
        except Exception as exc:
            raise CacheUnavailable("redis read failed") from exc

    async def set(self, key: str, value: DataEnvelope, ttl_seconds: int) -> None:
        try:
            await self.client.setex(f"{self.key_prefix}{key}", max(1, ttl_seconds),
                                    value.model_dump_json())
        except Exception as exc:
            raise CacheUnavailable("redis write failed") from exc

    def status(self) -> dict:
        return {"backend": self.name, "shared": True, "available": True}


class ResilientMarketDataCache:
    """Use Redis when available and preserve service availability with memory fallback."""

    name = "redis+memory-fallback"

    def __init__(self, primary: MarketDataCache, fallback: MarketDataCache):
        self.primary = primary
        self.fallback = fallback
        self.primary_available = True

    async def get(self, key: str) -> DataEnvelope | None:
        try:
            value = await self.primary.get(key)
            self.primary_available = True
            if value is not None:
                return value
        except CacheUnavailable:
            self.primary_available = False
        return await self.fallback.get(key)

    async def set(self, key: str, value: DataEnvelope, ttl_seconds: int) -> None:
        await self.fallback.set(key, value, ttl_seconds)
        try:
            await self.primary.set(key, value, ttl_seconds)
            self.primary_available = True
        except CacheUnavailable:
            self.primary_available = False

    def status(self) -> dict:
        return {"backend": self.name, "shared": True,
                "available": self.primary_available,
                "fallback": self.fallback.name}
