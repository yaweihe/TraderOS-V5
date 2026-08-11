import unittest

from app.operational_state import RedisOperationalStateStore


class FakeRedis:
    def __init__(self, fail=False):
        self.value = None
        self.fail = fail

    async def get(self, key):
        if self.fail:
            raise ConnectionError("unavailable")
        return self.value

    async def set(self, key, value):
        if self.fail:
            raise ConnectionError("unavailable")
        self.value = value


class RedisOperationalStateStoreTest(unittest.IsolatedAsyncioTestCase):
    async def test_round_trip(self):
        store = RedisOperationalStateStore(client=FakeRedis())

        saved = await store.save({"providers": [{"provider": "eastmoney"}]},
                                 {"active": [], "history": []})
        restored = await store.load()

        self.assertTrue(saved)
        self.assertEqual(1, restored["schemaVersion"])
        self.assertEqual("eastmoney", restored["metrics"]["providers"][0]["provider"])

    async def test_redis_failure_is_non_blocking(self):
        store = RedisOperationalStateStore(client=FakeRedis(fail=True))

        self.assertFalse(await store.save({}, {}))
        self.assertIsNone(await store.load())
        self.assertFalse(store.status()["available"])


if __name__ == "__main__":
    unittest.main()
