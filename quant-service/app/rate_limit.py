from __future__ import annotations

import asyncio
import time
from collections import defaultdict
from typing import Awaitable, Callable


class UpstreamRateLimiter:
    """Apply a non-bursting request rate independently to each provider."""

    def __init__(self, requests_per_second: float = 5.0,
                 clock: Callable[[], float] = time.monotonic,
                 sleeper: Callable[[float], Awaitable[None]] = asyncio.sleep):
        self.requests_per_second = max(0.1, requests_per_second)
        self.interval_seconds = 1.0 / self.requests_per_second
        self.clock = clock
        self.sleeper = sleeper
        self._next_allowed: dict[str, float] = {}
        self._locks: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

    async def wait(self, provider: str) -> float:
        """Wait for one provider slot and return the actual planned delay in ms."""
        async with self._locks[provider]:
            now = self.clock()
            delay = max(0.0, self._next_allowed.get(provider, now) - now)
            if delay:
                await self.sleeper(delay)
            current = self.clock()
            self._next_allowed[provider] = max(current, self._next_allowed.get(provider, current)) \
                + self.interval_seconds
            return delay * 1000

    def status(self) -> dict:
        return {"enabled": True, "scope": "provider",
                "requestsPerSecond": self.requests_per_second, "burst": 1}
