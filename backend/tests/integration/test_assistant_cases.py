import argparse
import asyncio
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select, update

from app.assistant import runner
from app.assistant.intent import CustomerIntent, SellerIntent
from app.core.security import create_login_session
from app.db.models.enums import ChatMode, UserRole
from app.db.models.product import Product
from app.db.models.user import User
from eval import evaluate

pytestmark = pytest.mark.postgres


@pytest.fixture(autouse=True)
async def clean_evaluation_fixtures(sessions):
    yield
    async with sessions.begin() as db:
        await db.execute(
            update(Product)
            .where(
                Product.seller_id.in_(
                    select(User.id).where(User.google_sub.like("eval-seller:%"))
                )
            )
            .values(is_active=False)
        )


async def test_offline_workflow_bank(sessions, monkeypatch):
    monkeypatch.setattr(runner, "AsyncSessionFactory", sessions)
    monkeypatch.setattr(evaluate, "AsyncSessionFactory", sessions)

    async def unavailable(*_):
        return None

    monkeypatch.setattr(runner, "interpret", unavailable)
    results = await evaluate.workflows(
        argparse.Namespace(provider="offline", subset="all")
    )
    assert len(results) == 59
    bad = [entry for entry in results if not entry["pass"]]
    assert not bad


async def test_model_resolves_entities_and_holds_state(sessions, monkeypatch):
    monkeypatch.setattr(runner, "AsyncSessionFactory", sessions)
    monkeypatch.setattr(evaluate, "AsyncSessionFactory", sessions)
    seller, products = await evaluate.catalog()
    queue = iter(
        [
            CustomerIntent(action="add_cart", product="milk", quantity=2, budget=110),
            CustomerIntent(action="add_cart", product="butter", quantity=100_000),
            CustomerIntent(action="add_cart", product=""),
            SellerIntent(action="add_stock", product="demo butter"),
            SellerIntent(action="report", period="week"),
        ]
    )

    async def provider(text, role):
        return next(queue)

    monkeypatch.setattr(runner, "interpret", provider)
    user, token, conversation = await evaluate.begin_case(
        UserRole.customer, "empty", seller, products
    )

    async def customer(text):
        return await runner.run_turn(conversation, user, token, text)

    assert (await customer("Get two packs at my stated budget")).choices
    assert "per package" in (await customer("unknown")).text
    result = await customer("total")
    assert result.confirmation_id
    assert await evaluate.verify_turn(result, "cart=0", user, products)
    await customer("yes")
    assert await evaluate.verify_turn(result, "cart=2", user, products)
    assert "1,000" in (await customer("Put a large amount in my cart")).text
    assert "Which product?" in (await customer("I want to add a product")).text
    assert (await customer("rice")).confirmation_id

    user, token, conversation = await evaluate.begin_case(
        UserRole.seller, "seller", seller, products
    )

    async def merchant(text):
        return await runner.run_turn(conversation, user, token, text)

    assert "How many" in (await merchant("Add some to the butter stock")).text
    assert "positive" in (await merchant("0")).text
    result = await merchant("four")
    assert result.confirmation_id
    await merchant("yes")
    assert await evaluate.verify_turn(result, "stock=24", user, products)
    assert "gross profit" in (await merchant("Can you summarize the week?")).text


async def test_turn_lease_cancellation_restores_conversation(sessions, monkeypatch):
    monkeypatch.setattr(runner, "AsyncSessionFactory", sessions)
    started = asyncio.Event()

    async def waiting(*_):
        started.set()
        await asyncio.Future()

    monkeypatch.setattr(runner, "interpret", waiting)
    async with sessions.begin() as db:
        user = User(
            google_sub=f"cancel:{uuid4()}",
            name="Cancelled turn",
            email=f"{uuid4()}@example.invalid",
            role=UserRole.customer,
        )
        db.add(user)
        await db.flush()
        token = create_login_session(db, user)
        conversation = await runner.open_conversation(db, user.id, None, ChatMode.text)
    first = await runner.run_turn(
        conversation, user.id, token, "Remember that I prefer carrots"
    )
    assert first.confirmation_id
    active = asyncio.create_task(
        runner.run_turn(
            conversation, user.id, token, "Tell me what I am planning to buy"
        )
    )
    await asyncio.wait_for(started.wait(), timeout=3)
    with pytest.raises(HTTPException) as error:
        await runner.run_turn(conversation, user.id, token, "show my cart")
    assert error.value.status_code == 409
    active.cancel()
    with pytest.raises(asyncio.CancelledError):
        await active
    confirmed = await runner.run_turn(
        conversation, user.id, token, "Confirm", first.confirmation_id, True
    )
    assert "Completed" in confirmed.text


async def test_low_stock_and_resolution_choices_never_cross_seller(
    sessions, monkeypatch
):
    monkeypatch.setattr(runner, "AsyncSessionFactory", sessions)
    monkeypatch.setattr(evaluate, "AsyncSessionFactory", sessions)
    seller, products = await evaluate.catalog()
    _, competitor = await evaluate.catalog()
    async with sessions.begin() as db:
        (await db.get_one(Product, products["butter"])).stock = 2
        (await db.get_one(Product, competitor["butter"])).stock = 3
    user, token, conversation = await evaluate.begin_case(
        UserRole.seller, "empty", seller, products
    )
    async with sessions.begin() as db:
        (await db.get_one(Product, products["butter"])).stock = 2
    low = await runner.run_turn(conversation, user, token, "low stock")
    assert str(competitor["butter"]) not in [record["id"] for record in low.records]
    assert str(products["butter"]) in [record["id"] for record in low.records]
    async with sessions() as db:
        sellers = await db.scalars(
            select(Product.seller_id).where(Product.id.in_(products.values()))
        )
        assert set(sellers) == {user}


async def test_context_reorder_fulfillment_and_mode_isolation(sessions, monkeypatch):
    from app.db.models.enums import OrderStatus
    from app.db.models.fulfillment import Fulfillment

    monkeypatch.setattr(runner, "AsyncSessionFactory", sessions)
    monkeypatch.setattr(evaluate, "AsyncSessionFactory", sessions)
    seller, products = await evaluate.catalog()
    buyer, token, conversation = await evaluate.begin_case(
        UserRole.customer, "checkout", seller, products
    )

    async def ask(message):
        return await runner.run_turn(conversation, buyer, token, message)

    assert (
        await ask("Find the cheapest available butter and show its details")
    ).records
    assert (await ask("Only show vegetarian ones")).records
    assert (await ask("Change my budget to 200 rupees")).records
    assert "No products" in (await ask("Find something cheaper")).text
    assert (await ask("Find dairy products")).records
    assert "Ingredients" in (await ask("What about the first option?")).text
    assert (await ask("Add the second one")).confirmation_id
    assert (await ask("Make it three")).confirmation_id
    assert (await ask("Cancel that")).text.startswith("Cancelled")
    assert (await ask("Show my cart and then help me checkout")).confirmation_id
    assert (await ask("Confirm")).text.startswith("Placed simulated order")
    assert (await ask("Show my orders")).records
    assert (await ask("Reorder the first order")).confirmation_id
    assert (await ask("Confirm")).text.startswith("Completed.")
    assert await evaluate.verify_turn(
        await ask("Show my cart total"), "cart=2", buyer, products
    )

    seller_user, seller_token, seller_chat = await evaluate.begin_case(
        UserRole.seller, "seller", seller, products
    )

    async def merchant(message):
        return await runner.run_turn(seller_chat, seller_user, seller_token, message)

    assert (
        "Which fulfillment"
        in (await merchant("Mark the first fulfillment as packed")).text
    )
    assert (await merchant("Mark the first fulfillment as packed")).confirmation_id
    assert (await merchant("Confirm")).text.startswith("Completed.")
    async with sessions.begin() as db:
        child = await db.scalar(
            select(Fulfillment).where(Fulfillment.seller_id == seller)
        )
        assert child is not None and child.status == OrderStatus.packed
        account = await db.get_one(User, buyer)
        account.role = UserRole.seller
        account.mode_version += 1
    assert (
        "Which fulfillment"
        in (await ask("Mark the first fulfillment as delivered")).text
    )
    assert (await merchant("Show products with low stock")).records
    assert (await merchant("Restock the first by 20")).confirmation_id
    assert (await merchant("Start over")).text.startswith("Started over.")
    assert (
        "replaced" in (await merchant("Confirm")).text
        or not (await merchant("Confirm")).confirmation_id
    )


async def test_multi_cart_and_fuzzy_match_require_exact_confirmation(
    sessions, monkeypatch
):
    monkeypatch.setattr(runner, "AsyncSessionFactory", sessions)
    monkeypatch.setattr(evaluate, "AsyncSessionFactory", sessions)
    seller, products = await evaluate.catalog()
    async with sessions.begin() as db:
        db.add(
            Product(
                seller_id=seller,
                name="Chocolate",
                brand="Demo",
                category="Pantry",
                price=30,
                stock=9,
                package="1 bag",
                description="Chocolate",
            )
        )
    buyer, token, conversation = await evaluate.begin_case(
        UserRole.customer, "empty", seller, products
    )

    async def ask(message):
        return await runner.run_turn(conversation, buyer, token, message)

    result = await ask("Add two butter and one milk to my cart")
    assert result.confirmation_id
    assert await evaluate.verify_turn(result, "cart=0", buyer, products)
    assert (await ask("Confirm")).text.startswith("Completed.")
    assert await evaluate.verify_turn(result, "cart=3", buyer, products)
    result = await ask("Add milk and bananas to my cart")
    assert not result.confirmation_id
    assert await evaluate.verify_turn(result, "cart=3", buyer, products)
    assert "similar" in (await ask("Find choclate")).text
    assert (await ask("Add choclate to my cart")).choices
    assert (await ask("Add the first one")).confirmation_id
    assert (await ask("Confirm")).text.startswith("Completed.")
    assert "Chocolate" in (await ask("What did I just add?")).text
    assert (await ask("Remember my usual budget is 75 rupees")).confirmation_id
    assert (await ask("Confirm")).text.startswith("Completed.")
    assert "75 rupees" in (await ask("Show my saved preferences")).text
    assert (await ask("Find products using my preferences")).records
    assert (await ask("Find rice up to 100 rupees")).records
