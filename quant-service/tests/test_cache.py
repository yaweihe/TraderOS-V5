import unittest

from app.cache import (InMemoryMarketDataCache, RedisMarketDataCache,
                       ResilientMarketDataCache)
from app.providers import FixtureProvider
from app.service import MarketDataService


class FakeRedis:
    def __init__(self, fail=False):
        self.values = {}
        self.fail = fail

    async def get(self, key):
        if self.fail:
            raise ConnectionError("unavailable")
        return self.values.get(key)

    async def setex(self, key, ttl, value):
        if self.fail:
            raise ConnectionError("unavailable")
        self.values[key] = value


class MarketDataCacheTest(unittest.IsolatedAsyncioTestCase):
    async def test_redis_cache_is_shared_between_service_instances(self):
        redis = FakeRedis()
        first_provider = FixtureProvider("first")
        first = MarketDataService(
            [first_provider], cache=RedisMarketDataCache(client=redis), ttl_seconds=60)
        expected = await first.quote("000001")

        second_provider = FixtureProvider("second", {"000001"})
        second = MarketDataService(
            [second_provider], cache=RedisMarketDataCache(client=redis), ttl_seconds=60)
        actual = await second.quote("000001")

        self.assertEqual(expected, actual)
        self.assertEqual("first", actual.evidence.source)

    async def test_redis_failure_uses_memory_without_blocking_market_data(self):
        cache = ResilientMarketDataCache(
            RedisMarketDataCache(client=FakeRedis(fail=True)), InMemoryMarketDataCache())
        service = MarketDataService([FixtureProvider("primary")], cache=cache, ttl_seconds=60)

        first = await service.quote("000001")
        second = await service.quote("000001")

        self.assertEqual(first, second)
        self.assertFalse(service.cache_status()["available"])


if __name__ == "__main__":
    unittest.main()
