import unittest

from app.models import Period
from app.providers import FixtureProvider
from app.service import MarketDataService


class MarketDataServiceTest(unittest.IsolatedAsyncioTestCase):
    async def test_primary_provider(self):
        service = MarketDataService([FixtureProvider("primary"), FixtureProvider("secondary")])
        result = await service.quote("000001")
        self.assertEqual("primary", result.evidence.source)
        self.assertFalse(result.evidence.fallbackUsed)
        self.assertTrue(result.quality.decisionAllowed)

    async def test_fallback_keeps_quality_evidence(self):
        service = MarketDataService([
            FixtureProvider("primary", {"000002"}),
            FixtureProvider("secondary"),
        ])
        result = await service.klines("000002", Period.DAY_1, 20)
        self.assertEqual("secondary", result.evidence.source)
        self.assertTrue(result.evidence.fallbackUsed)
        self.assertIn("provider_failed:primary", result.quality.flags)
        self.assertEqual(20, len(result.data))


if __name__ == "__main__":
    unittest.main()

