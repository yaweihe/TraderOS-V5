#!/bin/sh
set -eu

repo_dir=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)
python_bin=${PYTHON_BIN:-python3}

cd "$repo_dir/quant-service"
echo "Running deterministic provider, cache, stale-data, and service-auth drills..."
"$python_bin" -m unittest -v \
  tests.test_market_data.MarketDataServiceTest.test_fallback_keeps_quality_evidence \
  tests.test_market_data.MarketDataServiceTest.test_circuit_opens_after_consecutive_capability_failures \
  tests.test_cache.MarketDataCacheTest.test_redis_failure_uses_memory_without_blocking_market_data \
  tests.test_tdx_provider.TdxProviderTest.test_stale_data_cannot_authorize_a_decision \
  tests.test_security.InternalServiceAuthMiddlewareTest.test_internal_endpoint_requires_matching_token
echo "Resilience drill passed. No external service or business data was modified."
