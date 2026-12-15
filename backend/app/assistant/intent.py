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
    dietary_tags: list[str] = Field(default_factory=list, max_length=4)
    brand: str | None = Field(default=None, max_length=100)
    package: str | None = Field(default=None, max_length=100)
    choose_product: bool = False
    show_details: bool = False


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
    r"(?:₹|\b(?:rs\.?|inr)\s*|\b(?:at most|up to|under|less than|below|within|budget of|ceiling of|no more than|beyond)\s+)"
    r"\s*(\d{1,6}(?:\.\d{1,2})?)(?![\d.])|\b(\d{1,6}(?:\.\d{1,2})?)\s*rupees?\b",
    re.I,
)
TOTAL = re.compile(r"\b(total|altogether|combined|together|all in|cover both)\b", re.I)
PER_PACKAGE = re.compile(
    r"\b(each|per (?:pack(?:age)?|bag|carton|jar|box|bottle|unit)|a pack)\b", re.I
)
CHEAPEST = re.compile(r"\b(cheapest|least expensive|lowest(?:-priced| price))\b", re.I)
DIET = re.compile(r"\b(vegan|vegetarian|gluten-free|organic)\b", re.I)
UNIT_SUFFIX = re.compile(
    r"\s+(?:packs?|packets?|packages?|bags?|cartons?|jars?)$", re.I
)


def grounded_intent[T: Intent](intent: T, text: str) -> T:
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
    if CHEAPEST.search(text):
        intent.cheapest = True
    tags = list(dict.fromkeys(tag.casefold() for tag in DIET.findall(text)))
    if tags:
        intent.product = DIET.sub("", intent.product).strip()
        return intent.model_copy(update={"dietary_tag": tags[0], "dietary_tags": tags})
    return intent


def price_cap(intent: CustomerIntent) -> Decimal | None:
    if intent.budget is None:
        return None
    divisor = (intent.quantity or 1) if intent.budget_scope == "total" else 1
    budget = (
        intent.budget - Decimal("0.01") if intent.budget_exclusive else intent.budget
    )
    return (budget / divisor).quantize(Decimal("0.01"), rounding=ROUND_DOWN)


def search_step(intent: Intent) -> Search:
    customer = intent if isinstance(intent, CustomerIntent) else None
    return Search(
        tool="search",
        details=bool(customer and customer.show_details),
        filters=SearchFilters(
            query=intent.product,
            dietary_tag=customer.dietary_tag if customer else None,
            dietary_tags=list(
                dict.fromkeys(
                    [
                        *customer.dietary_tags,
                        *([customer.dietary_tag] if customer.dietary_tag else []),
                    ]
                )
            )
            if customer
            else [],
            brand=customer.brand if customer else None,
            package=customer.package if customer else None,
            max_price=max(Decimal(0), price_cap(customer) or Decimal(0))
            if customer and customer.budget is not None
            else None,
            stock_quantity=intent.quantity or 1,
            sort="cheapest"
            if customer and (customer.cheapest or customer.choose_product)
            else "relevance",
        ),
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
                require_line=intent.action in {"remove_cart", "set_cart"},
                dietary_tags=search_step(intent).filters.dietary_tags,
                brand=intent.brand,
                package=intent.package,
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
    if (
        isinstance(intent, CustomerIntent)
        and (cap := price_cap(intent)) is not None
        and cap < 0
    ):
        return LocalPlan(Plan(question="No product price can fit that budget."))
    if action == "search":
        return LocalPlan(Plan(steps=[search_step(intent)]))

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
    uncertain = False
    if role == UserRole.seller or action in {"remove_cart", "set_cart"}:
        from app.db.models.cart import CartItem

        name = intent.product.casefold()
        query = select(Product)
        if role == UserRole.seller:
            query = query.where(Product.seller_id == user_id)
        else:
            query = query.join(CartItem).where(CartItem.user_id == user_id)
        order = ((func.lower(Product.name) == name).desc(), Product.name, Product.id)
        products = list(
            await db.scalars(
                query.where(Product.name.icontains(name, autoescape=True))
                .order_by(*order)
                .limit(6)
            )
        )
        exact = [product for product in products if product.name.casefold() == name]
        if exact:
            products = exact
    elif isinstance(intent, CustomerIntent):
        from app.catalog.products import fallback_products

        filters = search_step(intent).filters
        products = await search_products(db, filters, limit=6)
        if not products and filters.query:
            products = await fallback_products(db, filters, limit=6)
            uncertain = bool(products)
        elif len(products) == 1:
            named = set(
                re.findall(r"\w+", f"{products[0].brand} {products[0].name}".casefold())
            )
            requested = set(re.findall(r"\w+", filters.query.casefold()))
            uncertain = not requested or not requested.issubset(named)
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
    if (
        len(products) == 1
        and not uncertain
        and not (isinstance(intent, CustomerIntent) and intent.choose_product)
    ):
        return LocalPlan(change_item(intent, products[0].id))
    choice_question = (
        "I found similar products. Which should I use?"
        if uncertain
        else "Which product should I use?"
    )
    choices = []
    lines = []
    for index, product in enumerate(products, 1):
        label = f"{product.name} · {product.package} · ₹{product.price}"
        choices.append((label, str(index)))
        if isinstance(intent, CustomerIntent) and intent.choose_product:
            total = product.price * (intent.quantity or 1)
            lines.append(f"{index}. {label} each · ₹{total:.2f} total")
    if lines:
        choice_question = "\n".join([*lines, choice_question])[:1200]
    return LocalPlan(
        Plan(question=choice_question),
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
            value = re.sub(
                r"^(?:(?:add|pick|choose)(?: the)?|option|number) ", "", reply
            )
            value = value.removesuffix(" one").removesuffix(" option")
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
