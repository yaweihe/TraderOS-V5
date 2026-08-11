#!/usr/bin/env python3
"""Measure cached quote latency without intentionally load-testing public providers."""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import time

import httpx


def percentile(values: list[float], ratio: float) -> float:
    """Return the nearest-rank percentile for a non-empty latency sample."""
    ordered = sorted(values)
    return ordered[max(0, math.ceil(len(ordered) * ratio) - 1)]


async def run(base_url: str, symbol: str, requests: int,
              concurrency: int, target_p95_ms: float) -> dict:
    endpoint = f"{base_url.rstrip('/')}/internal/v1/market-data/{symbol}/quote"
    timeout = httpx.Timeout(10)
    limits = httpx.Limits(max_connections=concurrency)
    semaphore = asyncio.Semaphore(concurrency)
    latencies: list[float] = []
    errors = 0

    async with httpx.AsyncClient(timeout=timeout, limits=limits) as client:
        warmup = await client.get(endpoint)
        warmup.raise_for_status()

        async def one_request() -> None:
            nonlocal errors
            async with semaphore:
                started = time.perf_counter()
                try:
                    response = await client.get(endpoint)
                    response.raise_for_status()
                except httpx.HTTPError:
                    errors += 1
                finally:
                    latencies.append((time.perf_counter() - started) * 1000)

        started = time.perf_counter()
        await asyncio.gather(*(one_request() for _ in range(requests)))
        elapsed = time.perf_counter() - started

    p95 = percentile(latencies, 0.95)
    return {
        "endpoint": "/internal/v1/market-data/{symbol}/quote",
        "symbol": symbol,
        "requests": requests,
        "concurrency": concurrency,
        "errors": errors,
        "throughputPerSecond": round(requests / elapsed, 2),
        "latencyMs": {
            "average": round(sum(latencies) / len(latencies), 2),
            "p50": round(percentile(latencies, 0.50), 2),
            "p95": round(p95, 2),
            "max": round(max(latencies), 2),
        },
        "targetP95Ms": target_p95_ms,
        "passed": errors == 0 and p95 < target_p95_ms,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--symbol", default="000001")
    parser.add_argument("--requests", type=int, default=100)
    parser.add_argument("--concurrency", type=int, default=10)
    parser.add_argument("--target-p95-ms", type=float, default=300)
    args = parser.parse_args()
    if args.requests < 1 or args.concurrency < 1:
        parser.error("requests and concurrency must be positive")
    result = asyncio.run(run(args.base_url, args.symbol, args.requests,
                             args.concurrency, args.target_p95_ms))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
