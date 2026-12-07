"""Measure concurrent catalog requests against a running local GroceryGenie stack."""

import argparse
import asyncio
import json
import sys
from time import perf_counter
from urllib.parse import urlsplit

import httpx

QUERIES = ("butter", "milk", "rice", "spinach", "juice", "biscuits", "almonds")


async def request(client: httpx.AsyncClient, index: int) -> tuple[float, bool]:
    started = perf_counter()
    try:
        response = await client.get(
            "/api/v1/products",
            params={
                "search": QUERIES[index % len(QUERIES)],
                "only_in_stock": "true",
                "limit": 20,
            },
        )
        response.raise_for_status()
        items = response.json()["items"]
        ok = bool(items) and all(
            product["is_active"] and product["stock"] > 0 for product in items
        )
    except (httpx.HTTPError, ValueError, KeyError):
        ok = False
    return perf_counter() - started, ok


async def measure(args: argparse.Namespace) -> int:
    async with httpx.AsyncClient(
        base_url=args.url,
        trust_env=False,
        timeout=10,
        limits=httpx.Limits(
            max_connections=args.clients, max_keepalive_connections=args.clients
        ),
    ) as client:
        cold, cold_ok = await request(client, 0)
        warmup = [await request(client, index) for index in range(1, len(QUERIES))]
        capacity = asyncio.Semaphore(args.clients)

        async def limited(index: int) -> tuple[float, bool]:
            async with capacity:
                return await request(client, index)

        start = perf_counter()
        results = await asyncio.gather(
            *(limited(index) for index in range(args.requests))
        )
        elapsed = perf_counter() - start
    values = sorted(duration * 1000 for duration, _ in results)
    failures = sum(not ok for _, ok in results)
    warmup_failures = sum(not ok for _, ok in warmup)
    report = {
        "cold_request_ms": cold * 1000,
        "cold_request_ok": cold_ok,
        "warmup_failures": warmup_failures,
        "clients": args.clients,
        "requests": args.requests,
        "failures": failures,
        "p50_ms": values[len(values) // 2],
        "p95_ms": values[int(len(values) * 0.95) - 1],
        "responses_per_second": len(results) / elapsed,
        "successful_requests_per_second": (len(results) - failures) / elapsed,
    }
    sys.stdout.write(json.dumps(report, indent=2) + "\n")
    return int(bool(failures or not cold_ok or warmup_failures))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://localhost:8080")
    parser.add_argument("--clients", type=int, default=100)
    parser.add_argument("--requests", type=int, default=400)
    args = parser.parse_args()
    if urlsplit(args.url).hostname not in {"localhost", "127.0.0.1", "::1"}:
        parser.error("Use a loopback GroceryGenie instance.")
    if not 1 <= args.clients <= 150 or not args.clients <= args.requests <= 10_000:
        parser.error(
            "Set 1–150 clients and at least one request per client, up to 10,000."
        )
    raise SystemExit(asyncio.run(measure(args)))


if __name__ == "__main__":
    main()
