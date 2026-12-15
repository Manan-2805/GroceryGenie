from decimal import Decimal
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.api.chat import ChatMessagePayload
from app.assistant.runner import Turn, fast_plan
from app.assistant.schema import Plan, Search
from app.db.models.enums import UserRole


def test_client_cannot_choose_confirmation_tool_or_payload():
    with pytest.raises(ValidationError):
        ChatMessagePayload.model_validate(
            {
                "message": "yes",
                "session_id": str(uuid4()),
                "approved_action": "stock",
                "approved_payload": {"quantity": 100},
            }
        )


def test_confirmation_has_opaque_id_and_requires_conversation():
    approval = uuid4()
    with pytest.raises(ValidationError):
        ChatMessagePayload(confirmation_id=approval, approved=True)
    with pytest.raises(ValidationError):
        ChatMessagePayload(session_id=uuid4(), confirmation_id=approval)
    assert Turn(text="Confirm the change?", confirmation_id=approval).event() == {
        "type": "permission_request",
        "summary": "Confirm the change?",
        "confirmation_id": str(approval),
    }


def test_fast_plan_preserves_stock_and_price_filters():
    plan = fast_plan("Find cheap butter under ₹400", UserRole.customer)
    assert plan and len(plan.steps) == 1
    step = plan.steps[0]
    assert isinstance(step, Search)
    assert step.filters.query == "butter"
    assert step.filters.stock_quantity == 1
    assert step.filters.max_price == Decimal("399.99")


def test_generated_plan_is_bounded_and_has_no_unregistered_operation():
    with pytest.raises(ValidationError):
        Plan.model_validate({"steps": [{"tool": "query", "sql": "SELECT 1"}]})
    with pytest.raises(ValidationError):
        Plan.model_validate({"steps": [{"tool": "orders"}] * 6})


@pytest.mark.parametrize(
    ("message", "product", "count", "cap", "tags"),
    [
        (
            "Find organic milk under 100 rupees",
            "milk",
            1,
            Decimal("99.99"),
            ["organic"],
        ),
        ("Find vegan products", "", 1, None, ["vegan"]),
        (
            "Find organic vegetarian milk at most 100 rupees",
            "milk",
            1,
            Decimal("100"),
            ["organic", "vegetarian"],
        ),
        ("Find two packets of rice below ₹200 total", "rice", 2, Decimal("99.99"), []),
        ("Find the cheapest available coffee", "coffee", 1, None, []),
        ("Find milk by Amul in 500 ml under 100", "milk", 1, Decimal("99.99"), []),
    ],
)
def test_catalog_grammar_preserves_constraints(message, product, count, cap, tags):
    plan = fast_plan(message, UserRole.customer)
    step = plan.steps[0]
    assert isinstance(step, Search)
    assert (
        step.filters.query,
        step.filters.stock_quantity,
        step.filters.max_price,
        step.filters.dietary_tags,
    ) == (product, count, cap, tags)
    if "Amul" in message:
        assert (step.filters.brand, step.filters.package) == ("amul", "500 ml")


def test_cart_language_and_seller_routing():
    from app.assistant.intent import CustomerIntent, SellerIntent
    from app.assistant.routing import deterministic

    customer = UserRole.customer
    seller = UserRole.seller
    intent = deterministic("Add two packets of rice to my cart.", customer)
    assert (
        isinstance(intent, CustomerIntent)
        and intent.product == "rice"
        and intent.quantity == 2
    )
    intent = deterministic("Set the quantity of rice in my cart to three", customer)
    assert (
        isinstance(intent, CustomerIntent)
        and intent.action == "set_cart"
        and intent.quantity == 3
    )
    intent = deterministic("Increase the stock of milk by 20", seller)
    assert (
        isinstance(intent, SellerIntent)
        and intent.quantity == 20
        and intent.product == "milk"
    )
    intent = deterministic("Show my sales report for this week", seller)
    assert isinstance(intent, SellerIntent) and intent.period == "week"
    intent = deterministic("Show products with low stock", seller)
    assert isinstance(intent, SellerIntent) and intent.action == "low_stock"
    for message in (
        "Do not add rice to my cart",
        "Add rice or bread to my cart",
        "Add six products to my cart if available",
    ):
        intent = deterministic(message, customer)
        assert isinstance(intent, Plan) and not intent.steps
    assert deterministic(
        "Add milk and bread and juice and toast and butter and biscuits to my cart",
        customer,
    ).question
    assert deterministic("Add two packets of rice to my cart", seller) is None
    assert deterministic("Find milk or coffee", customer) is None
    assert deterministic("Remember my address is 15 Pine Road", customer).question


def test_context_expiration_and_ambiguous_references():
    from datetime import timedelta

    from app.assistant.context import (
        CONTEXT_TTL,
        ConversationContext,
        Reference,
        contextual_plan,
    )
    from app.assistant.schema import Cart, Stock
    from app.db.base import utc_now

    now = utc_now()
    first, second = uuid4(), uuid4()
    state = ConversationContext(
        seen_at=now,
        references=[
            Reference(id=first, kind="product", price=Decimal("2")),
            Reference(id=second, kind="product", price=Decimal("1")),
        ],
    )
    assert ConversationContext.recover(state.model_dump(mode="json")) == state
    assert ConversationContext.recover({"seen_at": "invalid"}) is None
    assert (
        ConversationContext.recover(
            state.model_copy(
                update={"seen_at": now - CONTEXT_TTL - timedelta(seconds=1)}
            ).model_dump(mode="json")
        )
        is None
    )
    assert contextual_plan("Remove that product", UserRole.customer, state).question
    for text in ("Add the second one", "Add the cheapest one"):
        step = contextual_plan(text, UserRole.customer, state).steps[0]
        assert isinstance(step, Cart) and step.product_id == second
    assert contextual_plan("Find something cheaper", UserRole.customer, state).question
    assert contextual_plan("Show the next options", UserRole.customer, state).question
    assert contextual_plan("Make it three", UserRole.customer, state).question
    assert contextual_plan("Restock the first by 20", UserRole.seller, state).question
    state.references = [Reference(id=first, kind="inventory_product")]
    step = contextual_plan("Restock the first by 20", UserRole.seller, state).steps[0]
    assert isinstance(step, Stock) and step.product_id == first and step.quantity == 20
