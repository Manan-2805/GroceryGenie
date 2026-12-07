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
