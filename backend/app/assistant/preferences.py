"""Canonical filters derived from explicitly saved shopping preferences."""

import re
from typing import Literal

from pydantic import BaseModel, Field

from app.catalog.products import SearchFilters

PreferenceKind = Literal["diet", "brand", "package", "budget", "dislike"]
PATTERNS: tuple[tuple[PreferenceKind, re.Pattern[str]], ...] = (
    (
        "diet",
        re.compile(
            r"(?:(?:i am|i prefer|i only eat|i want|diet is|dietary restriction is) )?(vegan|vegetarian|organic|gluten-free)(?: products)?"
        ),
    ),
    (
        "brand",
        re.compile(
            r"(?:(?:my )?preferred brand is|i prefer (?:the )?brand|brand) (.{1,70})"
        ),
    ),
    (
        "package",
        re.compile(
            r"(?:(?:my )?preferred package size is|i prefer|package size) (\d+(?:\.\d+)?\s*(?:kg|g|ml|l))(?: packages?| packs?)?"
        ),
    ),
    (
        "budget",
        re.compile(
            r"(?:(?:my )?(?:usual |typical )?budget(?: is| of)?|i usually spend up to) (?:₹|rs\.?\s*)?(\d{1,6}(?:\.\d{1,2})?)(?: rupees)?(?: per (?:package|unit))?"
        ),
    ),
    (
        "dislike",
        re.compile(
            r"(?:i dislike|i do not like|i don't like|i avoid|disliked product is) (.{1,70})"
        ),
    ),
)
PRIVATE_PREFERENCE = re.compile(
    r"@|\b\d{6,}\b|\b(?:pin|password|credit card|phone|address|secret|diagnosed|diagnosis|medication)\b",
    re.I,
)


class SavedFilter(BaseModel):
    kind: PreferenceKind
    value: str = Field(min_length=1, max_length=100)


def parse_preference(text: str) -> SavedFilter | None:
    if PRIVATE_PREFERENCE.search(text):
        return None
    content = text.casefold().strip(" .?!")
    for kind, pattern in PATTERNS:
        if match := pattern.fullmatch(content):
            return SavedFilter(kind=kind, value=match[1])
    return None


def preferences_to_search(entries: list[SavedFilter]) -> SearchFilters | None:
    current: dict[str, str] = {}
    dislikes = []
    for entry in entries:
        if entry.kind == "dislike":
            dislikes.append(entry.value)
        else:
            current.setdefault(entry.kind, entry.value)
    if not current and not dislikes:
        return None
    return SearchFilters.model_validate(
        {
            "brand": current.get("brand"),
            "package": current.get("package"),
            "dietary_tag": current.get("diet"),
            "max_price": current.get("budget"),
            "excluded_names": list(dict.fromkeys(dislikes))[:10],
            "stock_quantity": 1,
        }
    )
