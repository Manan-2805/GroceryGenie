"""Benchmark assistant turns and catalog query plans in a disposable seeded PostgreSQL."""

import argparse
import asyncio
import json
import math
import statistics
import sys
from collections import defaultdict
from time import perf_counter

from fastapi import HTTPException
from sqlalchemy import func, select, text, update
from sqlalchemy.dialects import postgresql

from app.assistant.runner import run_turn
from app.catalog.products import (
    SearchFilters,
    fuzzy_product_query,
    increase_stock,
    product_query,
    seller_product,
)
from app.core.config import settings
from app.db.base import AsyncSessionFactory, engine
from app.db.models.enums import UserRole
from app.db.models.product import Product
from eval.evaluate import begin_case, catalog


def distribution(samples: list[float]) -> dict[str, float | int | None]:
    values = sorted(samples)
    if not values:
        return {"n": 0}
    n = len(values)
    return {
        "n": n,
        "min_ms": round(values[0], 2),
        "mean_ms": round(statistics.mean(values), 2),
        "p50_ms": round(statistics.median(values), 2),
        "p90_ms": round(values[math.ceil(n * 0.90) - 1], 2) if n >= 10 else None,
        "p95_ms": round(values[math.ceil(n * 0.95) - 1], 2) if n >= 20 else None,
        "p99_ms": round(values[math.ceil(n * 0.99) - 1], 2) if n >= 100 else None,
        "max_ms": round(values[-1], 2),
    }


async def catalog_queries(samples: int) -> dict:
    async with AsyncSessionFactory() as db:
        count, sample_name = (
            await db.execute(select(func.count(Product.id), func.min(Product.name)))
        ).one()
        index_size = await db.scalar(
            text("SELECT pg_relation_size('ix_products_name_brand_trgm')")
        )
        queries = {
            "exact": product_query(SearchFilters(query=sample_name)),
            "full_text": product_query(SearchFilters(query="milk", stock_quantity=1)),
            "filtered": product_query(
                SearchFilters(query="milk", max_price=100, stock_quantity=1)
            ),
            "fuzzy": fuzzy_product_query(
                SearchFilters(query="milkk", stock_quantity=1)
            ),
            "fuzzy_no_match": fuzzy_product_query(
                SearchFilters(query="mlik", stock_quantity=1)
            ),
        }
        report = {"products": count, "trigram_index_bytes": index_size}
        for name, query in queries.items():
            assert query is not None
            statement = query.limit(20)
            metrics = []
            for _ in range(samples):
                started = perf_counter()
                found = (await db.scalars(statement)).all()
                metrics.append((perf_counter() - started) * 1000)
            compiled = statement.compile(
                dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
            )
            plan = (
                await db.execute(text(f"EXPLAIN (FORMAT JSON) {compiled}"))
            ).scalar_one()
            report[name] = {
                "latency": distribution(metrics),
                "first_ms": round(metrics[0], 2),
                "rows": len(found),
                "plan": plan,
            }
        return report


COMMANDS = [
    ("deterministic_read", "Show my cart"),
    ("search", "Find dairy products"),
    ("contextual_read", "What about the first option?"),
    ("mutation_preview", "Add one packet of benchgrains rice to my cart"),
    ("confirmation", "Confirm"),
    (
        "multi_action_preview",
        "Add one benchgrains rice and one benchgrains butter to my cart",
    ),
    ("confirmation", "Confirm"),
    ("checkout_preview", "Show my cart and then help me checkout"),
    ("checkout_confirmation", "Confirm"),
]
PREVIEWS = {"mutation_preview", "multi_action_preview", "checkout_preview"}


async def turn_workload(clients: int, repetitions: int) -> dict:
    seller, products = await catalog()
    async with AsyncSessionFactory.begin() as db:
        for name, product_id in products.items():
            await db.execute(
                update(Product)
                .where(Product.id == product_id)
                .values(stock=100_000, name=f"Benchgrains {name}")
            )
    fixtures = [
        await begin_case(UserRole.customer, "checkout", seller, products)
        for _ in range(clients * repetitions)
    ]
    routes: dict[str, int] = defaultdict(int)
    outcomes: dict[str, int] = defaultdict(int)
    latencies: dict[str, list[float]] = defaultdict(list)
    started = perf_counter()

    async def run_fixture(fixture) -> None:
        user, token, chat = fixture
        for kind, message in COMMANDS:
            turn_started = perf_counter()
            try:
                async with asyncio.timeout(15):
                    turn = await run_turn(chat, user, token, message)
                routes[turn.route] += 1
                if kind in PREVIEWS:
                    ok = turn.confirmation_id is not None
                elif kind == "confirmation":
                    ok = turn.text.startswith("Completed.")
                elif kind == "checkout_confirmation":
                    ok = turn.text.startswith("Placed simulated order")
                else:
                    ok = bool(turn.records)
                outcomes["success" if ok else "failure"] += 1
            except TimeoutError:
                outcomes["timeout"] += 1
            except HTTPException as exc:
                outcomes[
                    "rejected" if exc.status_code in {409, 429, 503} else "failure"
                ] += 1
            latencies[kind].append((perf_counter() - turn_started) * 1000)

    for offset in range(0, len(fixtures), clients):
        await asyncio.gather(
            *(run_fixture(fixture) for fixture in fixtures[offset : offset + clients])
        )
    async with AsyncSessionFactory.begin() as db:
        await db.execute(
            update(Product).where(Product.seller_id == seller).values(is_active=False)
        )
    return {
        "clients": clients,
        "repetitions": repetitions,
        "turns_per_second": round(
            sum(outcomes.values()) / (perf_counter() - started), 2
        ),
        "outcomes": dict(outcomes),
        "routes": dict(routes),
        "latency": {kind: distribution(values) for kind, values in latencies.items()},
    }


async def inventory_workload(clients: int, repetitions: int) -> dict:
    seller, products = await catalog()
    product_id = products["butter"]
    async with AsyncSessionFactory.begin() as db:
        initial = (await db.get_one(Product, product_id)).stock

    async def replenish() -> float:
        start = perf_counter()
        async with AsyncSessionFactory.begin() as db:
            product = await seller_product(db, seller, product_id)
            increase_stock(product, 1)
        return (perf_counter() - start) * 1000

    start = perf_counter()
    samples = []
    for _ in range(repetitions):
        samples.extend(await asyncio.gather(*(replenish() for _ in range(clients))))
    elapsed = perf_counter() - start
    async with AsyncSessionFactory.begin() as db:
        final = (await db.get_one(Product, product_id)).stock
        await db.execute(
            update(Product).where(Product.seller_id == seller).values(is_active=False)
        )
    if final - initial != len(samples):
        raise RuntimeError("A concurrent seller stock increment was lost.")
    return {
        "clients": clients,
        "increments": len(samples),
        "initial_stock": initial,
        "final_stock": final,
        "latency": distribution(samples),
        "increments_per_second": round(len(samples) / elapsed, 2),
    }


async def benchmark(args) -> dict:
    try:
        return {
            "catalog": await catalog_queries(args.samples),
            "inventory": [
                await inventory_workload(clients, args.repetitions)
                for clients in args.clients
            ],
            "workloads": [
                await turn_workload(clients, args.repetitions)
                for clients in args.clients
            ],
        }
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clients", nargs="+", type=int, default=[1, 2, 5, 10, 20])
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument("--samples", type=int, default=30)
    args = parser.parse_args()
    if "test" not in (settings.database_url.database or ""):
        parser.error("Use a disposable seeded database.")
    if (
        any(not 1 <= count <= 20 for count in args.clients)
        or not 1 <= args.repetitions <= 20
        or not 1 <= args.samples <= 200
    ):
        parser.error("Use 1–20 clients, 1–20 repetitions and 1–200 query samples.")
    sys.stdout.write(json.dumps(asyncio.run(benchmark(args)), indent=2) + "\n")


if __name__ == "__main__":
    main()
