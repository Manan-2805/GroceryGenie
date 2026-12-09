"""Role-scoped references to the latest marketplace results."""

import re
from datetime import timedelta
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field, ValidationError

from app.assistant.intent import CHOICE_NAMES
from app.assistant.routing import COUNT, normalize, quantity
from app.assistant.schema import (
    Cart,
    Fulfill,
    Plan,
    ProductDetails,
    Read,
    Reorder,
    Search,
    Stock,
)
from app.catalog.products import SearchFilters
from app.db.base import utc_now
from app.db.models.enums import OrderStatus, UserRole

CONTEXT_TTL = timedelta(minutes=15)
DRAFT_TTL = timedelta(minutes=5)
REFERENCE = r"(?:(?:the )?(?:first|second|third|fourth|fifth|[1-9])(?: (?:one|option|product|order|fulfillment))?|that(?: (?:one|product|order|fulfillment))?|(?:the )?cheapest(?: one)?)"
PRODUCT_COMMAND = re.compile(
    rf"(add|remove|show|what about) ({REFERENCE})(?: to (?:my |the )?cart| from (?:my |the )?cart)?"
)
FULFILL = re.compile(
    rf"(?:mark|set|update) (?:(?:fulfillment|order) )?({REFERENCE}|[\da-f]{{8}}) (?:as |to )?(packed|out for delivery|delivered)"
)
RESTOCK = re.compile(rf"(?:restock|replenish) ({REFERENCE}) (?:by|with) ({COUNT})")
REORDER = re.compile(rf"reorder (?:from )?({REFERENCE})")
CART_COUNT = re.compile(rf"make it ({COUNT})(?: packages?)?")
SCOPE = re.compile(
    r"(?:only show|filter to) (vegan|vegetarian|gluten-free|organic)(?: ones| products)?"
)
BUDGET = re.compile(
    r"(?:change|set) (?:my |the )?budget to (?:₹|rs\.?\s*)?(\d{1,6}(?:\.\d{1,2})?)(?: rupees)?"
)
NEXT = {
    "show more",
    "show me more",
    "show more like this",
    "show next options",
    "show the next options",
    "show me the next options",
    "next options",
}
CHEAPER = {
    "find something cheaper",
    "show something cheaper",
    "show me something cheaper",
    "find cheaper",
    "cheaper",
}


class Reference(BaseModel):
    id: UUID
    kind: Literal[
        "product", "cart_product", "inventory_product", "order", "fulfillment"
    ]
    price: Decimal | None = None


class ConversationContext(BaseModel):
    seen_at: AwareDatetime
    references: list[Reference] = Field(default_factory=list, max_length=25)
    search: Search | None = None
    cart: Cart | None = None
    cart_pending: bool = False
    completed_change: str | None = Field(default=None, max_length=500)
    selected: UUID | None = None

    @classmethod
    def recover(cls, raw: object) -> "ConversationContext | None":
        if not raw:
            return None
        try:
            value = cls.model_validate(raw)
        except ValidationError:
            return None
        return value if utc_now() - value.seen_at <= CONTEXT_TTL else None

    def resolve(self, target: str, kinds: set[str]) -> Reference | None:
        candidates = [item for item in self.references if item.kind in kinds]
        target = target.removeprefix("the ")
        if target.startswith("that"):
            if self.selected:
                return next(
                    (item for item in candidates if item.id == self.selected), None
                )
            return candidates[0] if len(candidates) == 1 else None
        if target.startswith("cheapest"):
            priced = [item for item in candidates if item.price is not None]
            best = min(priced, key=lambda item: item.price or Decimal(0), default=None)
            return (
                best
                if best and sum(item.price == best.price for item in priced) == 1
                else None
            )
        number = target.split()[0]
        index = int(number) if number.isdecimal() else CHOICE_NAMES.get(number, 0)
        if 1 <= index <= len(candidates):
            return candidates[index - 1]
        matches = [item for item in candidates if item.id.hex.startswith(target)]
        return matches[0] if len(matches) == 1 else None


def contextual_plan(
    message: str, role: UserRole, context: ConversationContext | None
) -> Plan | None:
    command = normalize(message)
    context = context or ConversationContext(seen_at=utc_now())
    if command == "what did i just add":
        return Plan(
            question=context.completed_change
            or "There is no recent confirmed cart addition."
        )
    if role == UserRole.seller and (match := FULFILL.fullmatch(command)):
        ref = context.resolve(match[1], {"fulfillment"})
        if ref is None:
            return Plan(
                steps=[Read(tool="orders", pending_only=True)],
                question="Which fulfillment should I update? Say “mark the first fulfillment as packed”, or give its displayed reference and next status.",
            )
        return Plan(
            steps=[
                Fulfill(
                    tool="fulfill",
                    fulfillment_id=ref.id,
                    status=OrderStatus(match[2].replace(" ", "_")),
                )
            ]
        )
    if role == UserRole.seller and (match := RESTOCK.fullmatch(command)):
        ref = context.resolve(match[1], {"inventory_product"})
        count = quantity(match[2])
        if ref and 1 <= count <= 100_000:
            return Plan(
                steps=[Stock(tool="add_stock", product_id=ref.id, quantity=count)]
            )
        return Plan(
            question="Show low-stock products first, then identify the displayed product and positive quantity."
        )
    if role != UserRole.customer:
        return None
    if match := REORDER.fullmatch(command):
        ref = context.resolve(match[1], {"order"})
        if ref:
            return Plan(steps=[Reorder(tool="reorder", order_id=ref.id)])
        return Plan(
            steps=[Read(tool="orders")],
            question="Which previous order should I add to your cart?",
        )
    if match := PRODUCT_COMMAND.fullmatch(command):
        action, target = match.groups()
        ref = context.resolve(target, {"product", "cart_product"})
        if ref is None and target.startswith("that") and context.cart:
            ref = Reference(id=context.cart.product_id, kind="cart_product")
        if ref is None:
            return Plan(
                question="Which displayed product do you mean? Use its position, or search for it first."
            )
        if action in {"show", "what about"}:
            return Plan(
                steps=[ProductDetails(tool="product_details", product_id=ref.id)]
            )
        selection = (
            context.search.filters
            if action == "add" and ref.kind == "product" and context.search
            else SearchFilters()
        )
        return Plan(
            steps=[
                Cart(
                    tool="cart",
                    product_id=ref.id,
                    quantity=0 if action == "remove" else selection.stock_quantity or 1,
                    operation="set" if action == "remove" else "add",
                    require_line=action == "remove",
                    max_package_price=selection.max_price,
                    dietary_tags=list(
                        dict.fromkeys(
                            [
                                *selection.dietary_tags,
                                *(
                                    [selection.dietary_tag]
                                    if selection.dietary_tag
                                    else []
                                ),
                            ]
                        )
                    ),
                    brand=selection.brand,
                    package=selection.package,
                )
            ]
        )
    if match := CART_COUNT.fullmatch(command):
        count = quantity(match[1])
        if context.cart and 1 <= count <= 1000:
            return Plan(
                steps=[
                    context.cart.model_copy(
                        update={
                            "quantity": count,
                            "operation": context.cart.operation
                            if context.cart_pending
                            else "set",
                            "require_line": context.cart.require_line
                            or not context.cart_pending,
                        }
                    )
                ]
            )
        return Plan(
            question="Name the cart product and a quantity from 1 to 1,000 packages."
        )
    diet = SCOPE.fullmatch(command)
    budget = BUDGET.fullmatch(command)
    if command in NEXT | CHEAPER or diet or budget:
        if context.search is None:
            return Plan(
                question="Search for a product first so I know which results to refine."
            )
        old = context.search
        filters: SearchFilters = old.filters.model_copy(deep=True)
        offset = 0
        if diet:
            filters.dietary_tag = None
            filters.dietary_tags = list(dict.fromkeys([*filters.dietary_tags, diet[1]]))
        elif budget:
            if (filters.stock_quantity or 1) > 1:
                return Plan(
                    question="Search again with the quantity and specify whether the new budget is total or per package."
                )
            filters.max_price = Decimal(budget[1])
        elif command in CHEAPER:
            selected = next(
                (item for item in context.references if item.id == context.selected),
                None,
            )
            anchor = selected or next(
                (item for item in context.references if item.price is not None), None
            )
            if anchor is None or anchor.price is None or anchor.price <= 0:
                return Plan(
                    question="Which priced product should I look for a cheaper alternative to?"
                )
            cheaper = anchor.price - Decimal("0.01")
            filters.max_price = (
                min(filters.max_price, cheaper)
                if filters.max_price is not None
                else cheaper
            )
            filters.sort = "cheapest"
        elif old.offset >= 120:
            return Plan(question="Refine your search to see more relevant options.")
        else:
            offset = old.offset + 6
        return Plan(steps=[Search(tool="search", filters=filters, offset=offset)])
    return None
