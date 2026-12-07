"""Provider-facing requests contain user concepts. Database identifiers stay server-side."""

import json
import re
from decimal import ROUND_DOWN, Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.assistant.local import LocalPlan, address_plan
from app.assistant.schema import Cart, Plan, Read, Report, Search, Stock
from app.catalog.products import SearchFilters, search_products
from app.db.models.enums import UserRole
from app.db.models.product import Product

ReadAction = Literal["orders", "pending_orders", "search", "clarify", "unsupported"]
CustomerAction = (
    ReadAction | Literal["view_cart", "add_cart", "set_cart", "remove_cart", "checkout"]
)
SellerAction = ReadAction | Literal["inventory", "low_stock", "report", "add_stock"]


class Parameters(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    product: str = Field(default="", max_length=120)
    quantity: int | None = Field(default=None, ge=1, le=1_000_000, strict=True)


class CustomerIntent(Parameters):
    action: CustomerAction
    budget: Decimal | None = Field(default=None, ge=0, max_digits=8, decimal_places=2)
    budget_exclusive: bool = False
    budget_scope: Literal["total", "per_package"] | None = None
    dietary_tag: Literal["vegan", "vegetarian", "gluten-free", "organic"] | None = None
    cheapest: bool = False


class SellerIntent(Parameters):
    action: SellerAction
    period: Literal["day", "week", "month", "year"] = "month"


Intent = CustomerIntent | SellerIntent
CHOICE_NAMES = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "first": 1,
    "second": 2,
    "third": 3,
    "fourth": 4,
    "fifth": 5,
}
MUTATION_VERBS = {
    "add_cart": r"\b(add|put|buy|get)\b",
    "set_cart": r"\b(set|change|update|make|adjust)\b",
    "remove_cart": r"\b(remove|delete|drop|take)\b",
    "checkout": r"\b(check\s*out|order|finish|complete)\b",
    "add_stock": r"\b(add|restock|increase|received|stock|replenish|bump)\b",
}


PRICE = re.compile(
    r"(?:₹|\b(?:rs\.?|inr)\s*|\b(?:at most|up to|under|below|within|budget of|ceiling of|no more than|beyond)\s+)"
    r"\s*(\d{1,6}(?:\.\d{1,2})?)(?![\d.])|\b(\d{1,6}(?:\.\d{1,2})?)\s*rupees?\b",
    re.I,
)
TOTAL = re.compile(r"\b(total|altogether|combined|together|all in|cover both)\b", re.I)
PER_PACKAGE = re.compile(
    r"\b(each|per (?:pack(?:age)?|bag|carton|jar|box|bottle|unit)|a pack)\b", re.I
)
CHEAPEST = re.compile(r"\b(cheapest|least expensive|lowest(?:-priced| price))\b", re.I)
DIET = re.compile(r"\b(vegan|vegetarian|gluten-free|organic)\b", re.I)
UNIT_SUFFIX = re.compile(r"\s+(?:packs?|packages?|bags?|cartons?|jars?)$", re.I)


def grounded_intent(intent: Intent, text: str) -> Intent:
    """Apply explicit price and diet constraints using the original request."""
    intent.product = UNIT_SUFFIX.sub("", intent.product)
    if not isinstance(intent, CustomerIntent) or intent.action not in {
        "search",
        "add_cart",
        "set_cart",
    }:
        return intent
    price = PRICE.search(text)
    if price:
        intent.budget = Decimal(price[1] or price[2])
    intent.budget_exclusive = bool(
        re.search(r"\b(under|below|less than)\b", text, re.I)
    )
    if intent.budget is not None:
        intent.budget_scope = (
            "total"
            if TOTAL.search(text)
            else "per_package"
            if PER_PACKAGE.search(text)
            else None
        )
    tag = DIET.search(text)
    if tag:
        intent = CustomerIntent.model_validate(
            intent.model_dump() | {"dietary_tag": tag[1].lower()}
        )
        intent.product = DIET.sub("", intent.product).strip()
    if CHEAPEST.search(text):
        intent.cheapest = True
    return intent


def fast_intent(message: str, role: UserRole) -> Intent | None:
    command = message.casefold().strip(" .?!,;:")
    if role == UserRole.seller:
        if command in {"show low stock", "low stock"}:
            return SellerIntent(action="low_stock")
        stock = re.fullmatch(
            r"(?:restock|add stock for) (.+?) (?:by|with) (\d{1,6})", command
        )
        if stock:
            return (
                SellerIntent(
                    action="add_stock", product=stock[1], quantity=int(stock[2])
                )
                if int(stock[2])
                else None
            )
        if command in {"sales report", "show sales", "show sales report"}:
            return SellerIntent(action="report")
        return None

    add = re.fullmatch(
        r"(?:add|put) (?:(\d{1,3}|one|two|three|four|five) (?:packs? of |packages? of )?)?(.{1,100}?) to (?:my |the )?cart",
        command,
    )
    if add and not re.search(r"\b(and|under|within|below|if)\b", add[2]):
        value = add[1] or "1"
        quantity = int(value) if value.isdigit() else CHOICE_NAMES[value]
        return (
            CustomerIntent(action="add_cart", product=add[2], quantity=quantity)
            if quantity
            else None
        )
    remove = re.fullmatch(r"remove (.{1,100}) from (?:my |the )?cart", command)
    if remove:
        return CustomerIntent(action="remove_cart", product=remove[1])
    return None


def price_cap(intent: CustomerIntent) -> Decimal | None:
    if intent.budget is None:
        return None
    divisor = (intent.quantity or 1) if intent.budget_scope == "total" else 1
    budget = (
        intent.budget - Decimal("0.01") if intent.budget_exclusive else intent.budget
    )
    return max(
        Decimal(0), (budget / divisor).quantize(Decimal("0.01"), rounding=ROUND_DOWN)
    )


def change_item(intent: Intent, product_id: UUID) -> Plan:
    if isinstance(intent, SellerIntent):
        return Plan(
            steps=[
                Stock(
                    tool="add_stock",
                    product_id=product_id,
                    quantity=intent.quantity or 1,
                )
            ]
        )
    return Plan(
        steps=[
            Cart(
                tool="cart",
                product_id=product_id,
                quantity=0
                if intent.action == "remove_cart"
                else (intent.quantity or 1),
                operation="add" if intent.action == "add_cart" else "set",
                max_package_price=price_cap(intent),
            )
        ]
    )


async def resolve_intent(
    db: AsyncSession,
    user_id: UUID,
    role: UserRole,
    intent: Intent,
    message: str,
    *,
    trusted: bool = False,
) -> LocalPlan:
    action = intent.action
    if (
        action in MUTATION_VERBS
        and not trusted
        and not re.search(MUTATION_VERBS[action], message, re.I)
    ):
        return LocalPlan(Plan(question="What change would you like to make?"))
    if action in {"orders", "pending_orders"}:
        return LocalPlan(
            Plan(steps=[Read(tool="orders", pending_only=action == "pending_orders")])
        )
    if action in {"view_cart", "inventory", "low_stock"}:
        return LocalPlan(Plan(steps=[Read(tool=action)]))
    if isinstance(intent, SellerIntent) and action == "report":
        return LocalPlan(Plan(steps=[Report(tool="report", period=intent.period)]))
    if action == "checkout":
        checkout = await address_plan(db, user_id, "checkout", None)
        return checkout or LocalPlan(Plan(question="Unable to start checkout."))
    if action in {"unsupported", "clarify"}:
        return LocalPlan(
            Plan(
                question=(
                    "Tell me what you'd like to find or change in the marketplace."
                    if action == "clarify"
                    else "Use the marketplace pages for that. I can search, review orders, and help with cart or stock changes."
                )
            )
        )
    if (
        isinstance(intent, CustomerIntent)
        and intent.quantity
        and intent.quantity > 1000
    ):
        return LocalPlan(Plan(question="Enter a quantity from 1 to 1,000 packages."))
    if (
        isinstance(intent, CustomerIntent)
        and intent.budget is not None
        and (intent.quantity or 1) > 1
        and intent.budget_scope is None
    ):
        return LocalPlan(
            Plan(
                question=f"Is ₹{intent.budget} your total budget or your budget per package?"
            ),
            {"operation": "intent_budget", "intent": intent.model_dump_json()},
            choices=[("Total", "total"), ("Per package", "per package")],
        )
    if action == "search":
        customer = intent if isinstance(intent, CustomerIntent) else None
        return LocalPlan(
            Plan(
                steps=[
                    Search(
                        tool="search",
                        filters=SearchFilters(
                            query=intent.product,
                            dietary_tag=customer.dietary_tag if customer else None,
                            max_price=price_cap(customer) if customer else None,
                            stock_quantity=intent.quantity or 1,
                            sort="cheapest"
                            if customer and customer.cheapest
                            else "relevance",
                        ),
                    )
                ]
            )
        )

    if (
        not intent.product
        or action in {"add_stock", "set_cart"}
        and intent.quantity is None
    ):
        missing = "product" if not intent.product else "quantity"
        return LocalPlan(
            Plan(
                question="Which product?"
                if missing == "product"
                else "How many packages?"
            ),
            {
                "operation": "intent_parameter",
                "intent": intent.model_dump_json(),
                "missing": missing,
            },
        )
    if role == UserRole.seller or action == "remove_cart":
        from app.db.models.cart import CartItem

        query = select(Product).where(
            func.lower(Product.name) == intent.product.lower()
            if role == UserRole.seller
            else Product.name.icontains(intent.product, autoescape=True)
        )
        if role == UserRole.seller:
            query = query.where(Product.seller_id == user_id)
        else:
            query = query.join(CartItem).where(CartItem.user_id == user_id)
        products = list(
            await db.scalars(query.order_by(Product.name, Product.id).limit(6))
        )
    elif isinstance(intent, CustomerIntent):
        products = await search_products(
            db,
            SearchFilters(
                query=intent.product,
                stock_quantity=intent.quantity or 1,
                max_price=price_cap(intent),
                dietary_tag=intent.dietary_tag,
                sort="cheapest" if intent.cheapest else "relevance",
            ),
            limit=6,
        )
    else:
        return LocalPlan(
            Plan(question="Use your seller dashboard to change that listing.")
        )
    if not products:
        return LocalPlan(
            Plan(
                question="I couldn't find a matching product for that change. Check the product name, quantity, or budget."
            )
        )
    if len(products) == 1:
        return LocalPlan(change_item(intent, products[0].id))
    choices = [
        (f"{product.name} · {product.package} · ₹{product.price}", str(index))
        for index, product in enumerate(products, 1)
    ]
    return LocalPlan(
        Plan(question="Which product should I use?"),
        {
            "operation": "intent_selection",
            "intent": intent.model_dump_json(),
            "ids": ",".join(str(p.id) for p in products),
            "choices": json.dumps(choices),
        },
        choices=choices,
    )


async def resume_intent(
    db: AsyncSession, user_id: UUID, role: UserRole, draft: dict[str, str], message: str
) -> LocalPlan:
    reply = message.casefold().strip(" .?!,;:")
    if reply in {"cancel", "start over", "no"}:
        return LocalPlan(Plan(question="Cancelled. No changes were made."))
    intent = (
        CustomerIntent if role == UserRole.customer else SellerIntent
    ).model_validate_json(draft["intent"])
    match draft["operation"]:
        case "intent_selection":
            value = re.sub(r"^(?:option|pick|choose|number) ", "", reply)
            index = (
                int(value)
                if value.isdigit() and len(value) < 3
                else CHOICE_NAMES.get(value, 0)
            )
            products = draft["ids"].split(",")
            if 1 <= index <= len(products):
                return LocalPlan(change_item(intent, UUID(products[index - 1])))
            return LocalPlan(
                Plan(question="Choose a listed product number or say “cancel”."),
                draft,
                choices=json.loads(draft.get("choices", "[]")),
            )
        case "intent_budget":
            if reply not in {"total", "per package", "each"}:
                return LocalPlan(
                    Plan(question="Say “total” or “per package”, or say “cancel”."),
                    draft,
                    choices=[("Total", "total"), ("Per package", "per package")],
                )
            intent = intent.model_copy(
                update={"budget_scope": "total" if reply == "total" else "per_package"}
            )
        case "intent_parameter":
            if draft["missing"] == "quantity":
                number = (
                    int(reply)
                    if re.fullmatch(r"\d{1,7}", reply)
                    else CHOICE_NAMES.get(reply, 0)
                )
                if (
                    not 1
                    <= number
                    <= (1000 if role == UserRole.customer else 1_000_000)
                ):
                    return LocalPlan(
                        Plan(
                            question="Enter a valid positive package quantity or say “cancel”."
                        ),
                        draft,
                    )
                intent.quantity = number
            elif len(message) <= 120:
                intent.product = message
            else:
                return LocalPlan(
                    Plan(question="Enter a shorter product name or say “cancel”."),
                    draft,
                )
    return await resolve_intent(db, user_id, role, intent, message, trusted=True)
