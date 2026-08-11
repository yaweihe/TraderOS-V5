import unittest

from app.rate_limit import UpstreamRateLimiter


class FakeTime:
    def __init__(self):
        self.value = 100.0

    def now(self):
        return self.value

    async def sleep(self, seconds):
        self.value += seconds


class UpstreamRateLimiterTest(unittest.IsolatedAsyncioTestCase):
    async def test_each_provider_has_an_independent_non_bursting_limit(self):
        fake = FakeTime()
        limiter = UpstreamRateLimiter(2, fake.now, fake.sleep)

        self.assertEqual(0, await limiter.wait("eastmoney"))
        self.assertEqual(500, await limiter.wait("eastmoney"))
        self.assertEqual(0, await limiter.wait("tencent-sina"))
        self.assertEqual(2, limiter.status()["requestsPerSecond"])


if __name__ == "__main__":
    unittest.main()
