"""Deterministic grammar for common marketplace commands."""

import re
from typing import Literal

from app.assistant.intent import (
    CHOICE_NAMES,
    DIET,
    PRICE,
    CustomerIntent,
    Intent,
    SellerIntent,
    grounded_intent,
)
from app.assistant.preferences import PRIVATE_PREFERENCE
from app.assistant.schema import Plan, Preference, Read
from app.db.models.enums import UserRole

Routed = Plan | Intent | tuple[Intent, ...]
COUNT = r"[0-9]{1,7}|a pair of|one|two|three|four|five|six|seven|eight|nine|ten|a|an"
PACKAGES = r"packs?|packets?|packages?|bags?|boxes?|bottles?|cartons?|jars?|units?"
COUNTS = (
    CHOICE_NAMES
    | dict(zip(("six", "seven", "eight", "nine", "ten"), range(6, 11), strict=True))
    | {"a": 1, "an": 1, "a pair of": 2}
)
NEGATED = re.compile(r"\b(?:do not|don't|never|without|except|instead of|not)\b", re.I)
COMPOUND = re.compile(r"\b(?:and|then|or|but|if|unless)\b", re.I)
READ = re.compile(
    r"(?:(?:show|list|view)(?: me)? |what(?: is|'s) in )?(?:my |the )?(?P<subject>cart(?: totals?| summary)?|basket|(?:pending |open |recent )?orders|(?:pending |open )?fulfillments|(?:saved )?addresses|(?:saved )?preferences|inventory|low[- ]stock(?: products)?|products (?:with|low on) low stock|products low on stock)"
)
REPORT = re.compile(
    r"(?:(?:show|give|list)(?: me)? )?(?:my |the )?(?:(?P<adjective>daily|weekly|monthly|yearly) )?(?:sales report|sales|revenue|profit|units sold)(?: (?:for )?(?:this |the )?(?P<period>day|week|month|year|today))?"
)
STOCK = re.compile(
    rf"(?:restock|add stock for|increase (?:the )?stock of|replenish) (?P<name>.{{1,120}}?) (?:(?:by|with) )?(?P<count>{COUNT})(?: (?:{PACKAGES}))?"
)
ADD = re.compile(
    r"(?:add|put) (?P<item>.{1,180}?)(?: to| into| in) (?:my |the )?(?:cart|basket)"
)
REMOVE = re.compile(
    r"(?:remove|drop|delete) (?P<item>.{1,120}?) from (?:my |the )?(?:cart|basket)"
)
SET = re.compile(
    rf"(?:set|change|update) (?:(?:the )?quantity of )?(?P<item>.{{1,120}}?)(?: in (?:my |the )?cart)? to (?P<count>{COUNT})(?: (?:{PACKAGES}))?(?: in (?:my |the )?cart)?"
)
SEARCH = re.compile(
    r"(?:find|search(?: for)?|show(?: me)?|look for|browse|do you (?:have|carry|stock)|do any sellers carry|any|i(?:'m| am) (?:looking|shopping) for|i'd like to see|can i (?:get|find)|can you show) (?P<item>.{1,180})"
)
QUANTITY = re.compile(rf"(?P<count>{COUNT}) (?:(?:{PACKAGES}) of )?(?P<item>.+)")
PRICE_TAIL = re.compile(
    r"\s+(?P<exclusive>under|below|less than|up to|at most|no more than|within|for)"
    r"\s*(?:₹|rs\.?\s*|inr\s*)?(?P<amount>\d{1,6}(?:\.\d{1,2})?)"
    r"(?:\s*rupees?)?(?:\s+(?P<scope>in total|total|combined|altogether|each|per (?:package|pack|unit|bag|bottle|box)))?$",
    re.I,
)
PREFIX = re.compile(
    r"^(?:the |me |certified |cheap(?:est)? |least expensive |lowest(?:-priced| price) |available |in-stock )+"
)
SUFFIX = re.compile(
    r" (?:products?|(?:in|with) stock|in (?:the catalog|the marketplace|the public catalog|the public marketplace)|available(?: today)?|here)$"
)
PRODUCT = re.compile(r"[^\W_][\w &'’%+/-]{0,119}", re.UNICODE)
MEMORY = re.compile(
    r"(?:remember (?:that )?|save (?:my |this )?preference(?: that)? )(.{1,200})", re.I
)


def normalize(message: str) -> str:
    command = message.casefold().strip(" .?!,;:")
    return (
        command.removeprefix("please ").removesuffix(", please").removesuffix(" please")
    )


def quantity(value: str) -> int:
    return int(value) if value.isdigit() else COUNTS[value]


def item_intent(
    item: str, action: Literal["search", "add_cart"], *, choose: bool = False
) -> CustomerIntent | None:
    original = item
    cap = PRICE_TAIL.search(item)
    if cap:
        item = item[: cap.start()]
    elif PRICE.search(item):
        return None
    item = PREFIX.sub("", item)
    if re.fullmatch(rf"(?:{COUNT}) (?:{PACKAGES})(?: of)?", item):
        return CustomerIntent(action=action) if action == "add_cart" else None
    count = QUANTITY.fullmatch(item)
    amount = quantity(count["count"]) if count else None
    item = count["item"] if count else item
    package = re.search(
        r"\s+in (\d+(?:\.\d+)?\s*(?:kg|g|ml|l))\s*(?:packs?|bags?|bottles?)?$", item
    )
    brand = re.search(
        r"\s+(?:by|from brand) ([\w &'’-]{1,50})$",
        item[: package.start()] if package else item,
    )
    if package:
        item = item[: package.start()]
    if brand:
        item = item[: brand.start()]
    labels = list(dict.fromkeys(tag.casefold() for tag in DIET.findall(item)))
    name = " ".join(DIET.sub(" ", item).split()).strip()
    name = SUFFIX.sub("", name).removeprefix("labeled ").removeprefix("marked ")
    if name in {"item", "items", "product", "products", "something", "anything"}:
        name = ""
    if (
        (name and not PRODUCT.fullmatch(name))
        or (name and COMPOUND.search(name))
        or (not name and action == "search" and not (labels or cap or brand or package))
        or name.startswith(
            ("my ", "your ", "all my ", "me ", "how ", "whether ", "other ", "someone ")
        )
        or any(
            phrase in name
            for phrase in (" near me", " about ", " of my ", " and ", " like this")
        )
        or amount is not None
        and not 1 <= amount <= 1000
    ):
        return None
    intent = grounded_intent(
        CustomerIntent(
            action=action,
            product=name,
            quantity=amount,
            cheapest=bool(
                re.search(
                    r"\b(?:cheap|cheapest|least expensive|lowest(?:-priced| price))\b",
                    original,
                )
            ),
        ),
        original,
    )
    if cap:
        from decimal import Decimal

        intent.budget = Decimal(cap["amount"])
        intent.budget_exclusive = cap["exclusive"] in {"under", "below", "less than"}
    intent.dietary_tags = labels
    intent.brand = brand[1] if brand else None
    intent.package = package[1] if package else None
    intent.choose_product = choose
    return intent


def deterministic(message: str, role: UserRole) -> Routed | None:
    command = normalize(message)
    if memory := MEMORY.fullmatch(message.strip()):
        if PRIVATE_PREFERENCE.search(memory[1]):
            return Plan(
                question="Save a shopping preference such as a brand, dietary label, package size, or budget."
            )
        return Plan(steps=[Preference(tool="remember", value=memory[1])])
    if NEGATED.search(command):
        return Plan(
            question="Please state the action and filters you want in a single, positive request."
        )
    if read := READ.fullmatch(command):
        subject = read["subject"]
        if subject.startswith(("cart", "basket")):
            return Plan(steps=[Read(tool="view_cart")])
        if subject.endswith("addresses"):
            return Plan(steps=[Read(tool="addresses")])
        if subject.endswith("preferences"):
            return Plan(steps=[Read(tool="preferences")])
        if subject == "inventory":
            return SellerIntent(action="inventory")
        if "stock" in subject:
            return SellerIntent(action="low_stock")
        if subject.endswith("fulfillments") and role != UserRole.seller:
            return Plan(question="Switch to seller mode to view fulfillments.")
        return Plan(
            steps=[
                Read(
                    tool="orders",
                    pending_only=subject.startswith(("pending ", "open ")),
                )
            ]
        )
    if role == UserRole.seller:
        if report := REPORT.fullmatch(command):
            period = report["period"] or {
                "daily": "day",
                "weekly": "week",
                "monthly": "month",
                "yearly": "year",
            }.get(report["adjective"], "month")
            return SellerIntent.model_validate(
                {"action": "report", "period": "day" if period == "today" else period}
            )
        if (stock := STOCK.fullmatch(command)) and (
            PRODUCT.fullmatch(stock["name"]) and not COMPOUND.search(stock["name"])
        ):
            amount = quantity(stock["count"])
            if 1 <= amount <= 100_000:
                return SellerIntent(
                    action="add_stock", product=stock["name"], quantity=amount
                )
            return Plan(question="Enter a stock increase from 1 to 100,000 packages.")
        if command in {"restock", "increase stock", "add stock"}:
            return SellerIntent(action="add_stock")
        if re.fullmatch(
            r"(?:show|list) (?:my )?(?:low[- ]stock products|products with low stock) and restock (?:the )?selected product",
            command,
        ):
            return Plan(
                steps=[Read(tool="low_stock")],
                question="Which displayed product should I restock, and by how many packages?",
            )
        if command in {
            "what items am i selling",
            "list the products in my storefront",
            "what does my store currently stock",
        }:
            return SellerIntent(action="inventory")
        if command in {
            "show items that need replenishing",
            "which of my items are nearly sold out",
        }:
            return SellerIntent(action="low_stock")
        return None

    if command in {"add", "add to cart", "add to my cart", "add a product to my cart"}:
        return CustomerIntent(action="add_cart")
    if add := ADD.fullmatch(command):
        if re.match(r"(?:a (?:large|small) amount|some|several)\b", add["item"]):
            return None
        items = re.split(r"\s+and\s+", add["item"])
        intents = [item_intent(item, "add_cart") for item in items[:5]]
        if len(items) > 5 or any(intent is None for intent in intents):
            return Plan(
                question="Name up to five products and quantities to add. Give separate instructions for different actions."
            )
        valid = tuple(intent for intent in intents if intent is not None)
        return valid[0] if len(valid) == 1 else valid
    if command.startswith(
        (
            "add ",
            "put ",
            "remove ",
            "drop ",
            "delete ",
            "set ",
            "adjust ",
            "update ",
            "buy ",
        )
    ) and COMPOUND.search(command):
        return Plan(
            question="Give one request at a time, or list the products you want to add to your cart."
        )
    if remove := REMOVE.fullmatch(command):
        item = remove["item"]
        if PRODUCT.fullmatch(item) and not COMPOUND.search(item):
            return CustomerIntent(action="remove_cart", product=item)
    if set_cart := SET.fullmatch(command):
        item = set_cart["item"]
        amount = quantity(set_cart["count"])
        if (
            "cart" in command
            and PRODUCT.fullmatch(item)
            and not COMPOUND.search(item)
            and 1 <= amount <= 1000
        ):
            return CustomerIntent(action="set_cart", product=item, quantity=amount)
    if match := re.fullmatch(
        r"compare (.{1,80}) (?:and|with|versus|vs) (.{1,80})", command
    ):
        left, right = (item_intent(item, "search") for item in match.groups())
        if left and right:
            return (left, right)
    if match := re.fullmatch(
        r"(?:show(?: me)?|what are) (?:the )?(?:ingredients|allergens|product details) (?:in|of|for) (.{1,120})",
        command,
    ):
        intent = item_intent(match[1], "search")
        if intent:
            intent.show_details = True
            return intent
    if search := SEARCH.fullmatch(command):
        item = search["item"]
        purchase = re.fullmatch(r"(.+) and add (?:it|them) to (?:my |the )?cart", item)
        if purchase:
            return item_intent(purchase[1], "add_cart", choose=True) or Plan(
                question="Name the product, quantity, and budget for the cart selection."
            )
        details = re.fullmatch(
            r"(.+) and (?:show|give)(?: me)? (?:its |the )?(?:product )?details", item
        )
        if details:
            item = details[1]
        if item == "dairy products":
            from app.assistant.schema import Search
            from app.catalog.products import SearchFilters

            return Plan(
                steps=[
                    Search(
                        tool="search",
                        filters=SearchFilters(
                            category="Dairy & Eggs", stock_quantity=1
                        ),
                    )
                ]
            )
        intent = item_intent(item, "search")
        if intent and details:
            if not intent.cheapest:
                return Plan(
                    question="Which product should I show? Search first, then pick a displayed option."
                )
            intent.show_details = True
        return intent
    return None
