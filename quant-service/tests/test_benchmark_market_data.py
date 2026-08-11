import importlib.util
from pathlib import Path
import unittest


SCRIPT = Path(__file__).parents[1] / "scripts" / "benchmark_market_data.py"
SPEC = importlib.util.spec_from_file_location("benchmark_market_data", SCRIPT)
benchmark = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(benchmark)


class BenchmarkMarketDataTest(unittest.TestCase):
    def test_nearest_rank_percentile(self):
        values = list(range(1, 101))

        self.assertEqual(50, benchmark.percentile(values, 0.50))
        self.assertEqual(95, benchmark.percentile(values, 0.95))


if __name__ == "__main__":
    unittest.main()
