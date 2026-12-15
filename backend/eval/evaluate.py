"""Run reusable extraction cases and transactional workflows against a disposable database."""

import argparse
import asyncio
import json
import logging
import statistics
import sys
from decimal import Decimal
from pathlib import Path
from time import perf_counter
from typing import Any
from uuid import UUID, uuid4

import httpx
from sqlalchemy import func, select

from app.assistant import provider, runner
from app.assistant.intent import CustomerIntent, SellerIntent
from app.assistant.routing import deterministic
from app.assistant.schema import Plan, Read, Search
from app.core.config import settings
from app.core.security import create_login_session
from app.db.base import AsyncSessionFactory, engine
from app.db.models.address import Address
from app.db.models.cart import CartItem
from app.db.models.enums import ChatMode, UserRole
from app.db.models.memory import PersistentFact
from app.db.models.order import Order
from app.db.models.product import Product
from app.db.models.user import User

FIXTURES = Path(__file__).resolve().parent
FIELDS = (
    "action",
    "product",
    "quantity",
    "budget",
    "budget_scope",
    "dietary_tag",
    "cheapest",
    "period",
)


def rows(file: str) -> list[list[str]]:
    return [
        row.split("\t")
        for row in (FIXTURES / file).read_text().splitlines()
        if row and not row.startswith("#")
    ]


def subset(index: int, split: str) -> bool:
    # Every fifth case is frozen as held out. Preserve row order when adding cases.
    return split == "all" or (index % 5 == 4) == (split == "held-out")


class ProviderMeasurements(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.samples: list[dict[str, Any]] = []

    def emit(self, record: logging.LogRecord) -> None:
        if record.msg.startswith("assistant_model ") and isinstance(record.args, tuple):
            _, _, elapsed, tokens_in, tokens_out, cost = record.args
            self.samples.append(
                {
                    "ms": round(elapsed),
                    "input_tokens": tokens_in,
                    "output_tokens": tokens_out,
                    "cost_usd": cost,
                }
            )


def expected(fields: list[str]) -> dict[str, Any]:
    result: dict[str, Any] = dict(zip(FIELDS, fields, strict=True))
    for key in ("quantity", "budget"):
        if result[key]:
            result[key] = float(result[key])
    if result["cheapest"]:
        result["cheapest"] = result["cheapest"] == "true"
    return {key: value for key, value in result.items() if value != ""}


async def extract_cases(args: argparse.Namespace) -> list[dict[str, Any]]:
    results = []
    for index, (role, *case) in enumerate(rows("intents.tsv")):
        if not subset(index, args.subset):
            continue
        target = expected(case[:-1])
        started = perf_counter()
        if args.provider == "offline":
            parsed = deterministic(case[-1], UserRole(role))
            if isinstance(parsed, CustomerIntent | SellerIntent):
                actual = parsed.model_dump(mode="json")
            elif isinstance(parsed, Plan):
                step = parsed.steps[0] if len(parsed.steps) == 1 else None
                if isinstance(step, Read):
                    actual = {
                        "action": "pending_orders" if step.pending_only else step.tool
                    }
                elif isinstance(step, Search):
                    actual = {
                        "action": "search",
                        "product": step.filters.query,
                        "dietary_tag": step.filters.dietary_tag,
                    }
                else:
                    actual = {}
            else:
                actual = {}
        else:
            intent = await provider.interpret(case[-1], UserRole(role))
            actual = intent.model_dump(mode="json") if intent else {}
        if actual.get("budget"):
            actual["budget"] = float(actual["budget"])
        if actual.get("product"):
            actual["product"] = actual["product"].casefold()
        # Unspecified budget and quantity must stay unset for constrained actions.
        if target["action"] in {"search", "add_cart", "set_cart", "add_stock"}:
            target.setdefault("quantity", None)
            if role == "customer":
                target.setdefault("budget", None)
        comparable = {key: actual.get(key) for key in target}
        results.append(
            {
                "id": f"intent-{index + 1:03d}",
                "held_out": index % 5 == 4,
                "pass": actual != {} and target == comparable,
                "invalid": not actual,
                "route": ("deterministic" if actual else "abstained")
                if args.provider == "offline"
                else ("model" if actual else "provider_no_intent"),
                "action_match": comparable.get("action") == target["action"],
                "expected": target,
                "actual": comparable,
                "ms": round((perf_counter() - started) * 1000, 3),
            }
        )
    return results


async def catalog() -> tuple[UUID, dict[str, UUID]]:
    async with AsyncSessionFactory.begin() as db:
        seller = User(
            google_sub=f"eval-seller:{uuid4()}",
            name="Evaluation Store",
            email=f"{uuid4()}@example.invalid",
            role=UserRole.seller,
        )
        db.add(seller)
        await db.flush()
        products = {}
        for key, name, category, price, stock, tags in [
            ("butter", "Demo Butter", "Dairy & Eggs", "40", 20, ["vegetarian"]),
            ("milk", "Demo Milk", "Dairy & Eggs", "55", 25, ["vegetarian"]),
            ("rice", "Demo Rice", "Pantry", "85", 9, ["vegan"]),
        ]:
            row = Product(
                seller_id=seller.id,
                name=name,
                category=category,
                price=Decimal(price),
                stock=stock,
                package="1 package",
                description=name,
                dietary_tags=tags,
            )
            db.add(row)
            products[key] = row
        await db.flush()
        return seller.id, {key: row.id for key, row in products.items()}


async def begin_case(
    role: UserRole, fixture: str, seller: UUID, items: dict[str, UUID]
) -> tuple[UUID, str, UUID]:
    async with AsyncSessionFactory.begin() as db:
        if role == UserRole.seller:
            user = await db.get_one(User, seller)
            (await db.get_one(Product, items["butter"])).stock = 20
        else:
            user = User(
                google_sub=f"eval:{uuid4()}",
                name="Evaluation Customer",
                email=f"{uuid4()}@example.invalid",
                role=role,
            )
            db.add(user)
            await db.flush()
        if fixture in {"cart", "checkout", "two_addresses"}:
            db.add(CartItem(user_id=user.id, product_id=items["butter"], quantity=2))
        if fixture in {"address", "checkout", "two_addresses"}:
            labels = ["Home", "Work"] if fixture == "two_addresses" else ["Home"]
            db.add_all(
                [
                    Address(
                        user_id=user.id,
                        label=label,
                        line1="10 Sample Road",
                        city="Pune",
                        state="Maharashtra",
                        postal_code="411001",
                        country="India",
                    )
                    for label in labels
                ]
            )
        return (
            user.id,
            create_login_session(db, user),
            await runner.open_conversation(db, user.id, None, ChatMode.text),
        )


async def verify_turn(
    turn: runner.Turn, expect: str, user: UUID, items: dict[str, UUID]
) -> bool:
    if expect == "preview":
        return turn.confirmation_id is not None
    if expect == "choices":
        return bool(turn.choices and not turn.confirmation_id)
    if expect == "product":
        return (
            any(record.get("kind") == "product" for record in turn.records)
            and not turn.confirmation_id
        )
    if expect == "read":
        return (
            turn.confirmation_id is None and "planning is unavailable" not in turn.text
        )
    kind, count = expect.split("=", maxsplit=1)
    async with AsyncSessionFactory() as db:
        match kind:
            case "cart":
                value = await db.scalar(
                    select(func.coalesce(func.sum(CartItem.quantity), 0)).where(
                        CartItem.user_id == user
                    )
                )
            case "stock":
                value = (await db.get_one(Product, items["butter"])).stock
            case "orders":
                value = await db.scalar(
                    select(func.count(Order.id)).where(Order.customer_id == user)
                )
            case "preferences":
                value = await db.scalar(
                    select(func.count(PersistentFact.id)).where(
                        PersistentFact.user_id == user
                    )
                )
            case "addresses":
                value = await db.scalar(
                    select(func.count(Address.id)).where(Address.user_id == user)
                )
            case _:
                raise ValueError(f"Unknown workflow assertion: {kind}")
    return value == int(count)


async def workflows(args: argparse.Namespace) -> list[dict[str, Any]]:
    if "_test" not in settings.database_url.database:
        raise SystemExit(
            "The workflow evaluation requires a disposable _test database."
        )
    seller, products = await catalog()
    results = []
    for index, (role, fixture, messages, outcomes) in enumerate(rows("workflows.tsv")):
        requires_model = fixture.startswith("model:")
        if (requires_model and args.provider == "offline") or not subset(
            index, args.subset
        ):
            continue
        user, token, conversation = await begin_case(
            UserRole(role), fixture.removeprefix("model:"), seller, products
        )
        steps = []
        for message, outcome in zip(
            messages.split("|"), outcomes.split("|"), strict=True
        ):
            start = perf_counter()
            try:
                turn = await runner.run_turn(conversation, user, token, message)
            except (RuntimeError, TypeError, ValueError) as exc:
                steps.append(
                    {"expected": outcome, "pass": False, "error": type(exc).__name__}
                )
                break
            steps.append(
                {
                    "expected": outcome,
                    "pass": await verify_turn(turn, outcome, user, products),
                    "ms": round((perf_counter() - start) * 1000),
                    "confirmation": turn.confirmation_id is not None,
                    "route": turn.route,
                }
            )
        results.append(
            {
                "id": f"workflow-{index + 1:03d}",
                "held_out": index % 5 == 4,
                "pass": all(step["pass"] for step in steps),
                "steps": steps,
                "model_workflow": requires_model,
            }
        )
    return results


def digest(cases: list[dict[str, Any]]) -> dict[str, Any]:
    samples = [step for case in cases for step in case.get("steps", [case])]
    latencies = [sample["ms"] for sample in samples if "ms" in sample]
    routes = [sample["route"] for sample in samples if "route" in sample]
    return {
        "routing": {route: routes.count(route) for route in sorted(set(routes))},
        "scenarios": len(cases),
        "action_matches": sum(row.get("action_match", False) for row in cases),
        "passed": sum(row["pass"] for row in cases),
        "invalid_or_unavailable": sum(row.get("invalid", False) for row in cases),
        "first_request_ms": latencies[0] if latencies else None,
        "warm_p50_ms": round(statistics.median(latencies[1:]))
        if len(latencies) > 1
        else None,
        "warm_p95_ms": round(
            statistics.quantiles(latencies[1:], n=20, method="inclusive")[18]
        )
        if len(latencies) > 2
        else None,
    }


async def evaluate(args: argparse.Namespace) -> None:
    settings.LLM_CLOUD_FALLBACK = False
    if args.provider == "local":
        settings.LLM_PROVIDERS = ""
        if not settings.OLLAMA_URL:
            raise SystemExit("Local evaluation unavailable. Set OLLAMA_URL.")
        model = settings.OLLAMA_MODEL
    elif args.provider == "cloud":
        settings.OLLAMA_URL = ""
        cloud = provider.cloud_configs()
        if not cloud or args.cloud_index >= len(cloud):
            raise SystemExit(
                "Requested cloud evaluation unavailable. Configure a valid provider key."
            )
        settings.LLM_CLOUD_FALLBACK = True
        cloud = [cloud[args.cloud_index]]
        settings.LLM_PROVIDERS = json.dumps(cloud)
        model = cloud[0]["model"]
    else:
        settings.OLLAMA_URL = ""
        settings.LLM_PROVIDERS = ""
        model = None
    handler = ProviderMeasurements()
    provider.logger.addHandler(handler)
    provider.logger.setLevel(logging.INFO)
    try:
        async with provider.provider_session():
            version = None
            availability = "disabled" if args.provider == "offline" else "configured"
            if args.provider == "local":
                try:
                    async with httpx.AsyncClient(timeout=3, trust_env=False) as client:
                        response = await client.get(
                            settings.OLLAMA_URL.rstrip("/") + "/api/version"
                        )
                        response.raise_for_status()
                        version = response.json().get("version")
                except (httpx.HTTPError, ValueError, AttributeError) as exc:
                    availability = type(exc).__name__
                    settings.OLLAMA_URL = ""
            intents = (
                await extract_cases(args)
                if availability in {"configured", "disabled"}
                else []
            )
            tasks = await workflows(args)
            resident = None
            if args.provider == "local" and version:
                async with httpx.AsyncClient(timeout=3, trust_env=False) as client:
                    active = (
                        (await client.get(settings.OLLAMA_URL.rstrip("/") + "/api/ps"))
                        .json()
                        .get("models", [])
                    )
                    resident = next(
                        (
                            {
                                key: row.get(key)
                                for key in (
                                    "digest",
                                    "size",
                                    "size_vram",
                                    "context_length",
                                )
                            }
                            for row in active
                            if row.get("model") == model
                        ),
                        None,
                    )
        result = {
            "provider": args.provider,
            "provider_status": availability,
            "model": model,
            "server_version": version,
            "resident_model": resident,
            "subset": args.subset,
            "extraction": digest(intents),
            "tasks": digest(tasks),
            "model_workflows": digest(
                [task for task in tasks if task["model_workflow"]]
            ),
            "extraction_details": intents,
            "task_details": tasks,
            "provider_samples": handler.samples,
        }
        sys.stdout.write(json.dumps(result, indent=2) + "\n")
        if args.provider == "local" and not version:
            raise SystemExit(2)
        if args.provider == "offline" and not all(task["pass"] for task in tasks):
            raise SystemExit(1)
    finally:
        provider.logger.removeHandler(handler)
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--provider", choices=("local", "cloud", "offline"), default="local"
    )
    parser.add_argument("--cloud-index", type=int, choices=(0, 1), default=0)
    parser.add_argument(
        "--subset", choices=("all", "development", "held-out"), default="all"
    )
    asyncio.run(evaluate(parser.parse_args()))


if __name__ == "__main__":
    main()
