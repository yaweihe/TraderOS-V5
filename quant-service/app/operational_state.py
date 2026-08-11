from __future__ import annotations

import json
from copy import deepcopy


class RedisOperationalStateStore:
    """Persist aggregate market-data telemetry without business payloads."""

    name = "redis"

    def __init__(self, url: str | None = None, client=None,
                 key: str = "traderos:operational:market-data-state"):
        if client is None:
            import redis.asyncio as redis
            client = redis.from_url(url, decode_responses=True)
        self.client = client
        self.key = key
        self.available = True

    async def load(self) -> dict | None:
        try:
            payload = await self.client.get(self.key)
            self.available = True
            return json.loads(payload) if payload else None
        except (Exception, json.JSONDecodeError):
            self.available = False
            return None

    async def save(self, metrics: dict, alerts: dict) -> bool:
        payload = {"schemaVersion": 1, "metrics": metrics, "alerts": alerts}
        try:
            await self.client.set(self.key, json.dumps(payload, ensure_ascii=False))
            self.available = True
            return True
        except Exception:
            self.available = False
            return False

    def status(self) -> dict:
        return {"backend": self.name, "shared": True, "available": self.available}


class InMemoryOperationalStateStore:
    """Test store with the same semantics as the Redis implementation."""

    name = "memory"

    def __init__(self):
        self.value: dict | None = None

    async def load(self) -> dict | None:
        return deepcopy(self.value)

    async def save(self, metrics: dict, alerts: dict) -> bool:
        self.value = {"schemaVersion": 1, "metrics": deepcopy(metrics),
                      "alerts": deepcopy(alerts)}
        return True

    def status(self) -> dict:
        return {"backend": self.name, "shared": False, "available": True}
