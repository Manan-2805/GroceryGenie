import re
from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.addresses import AddressCreate, AddressUpdate
from app.assistant.preferences import (
    SavedFilter,
    parse_preference,
    preferences_to_search,
)
from app.assistant.schema import (
    AddressAdd,
    AddressEdit,
    AddressRemove,
    Checkout,
    Plan,
    Read,
    Search,
)
from app.db.models.address import Address
from app.db.models.memory import PersistentFact

ADDRESS_FIELDS = ("label", "line1", "city", "state", "postal_code")
ADDRESS_QUESTIONS = {
    "label": "What label should I use for this address?",
    "line1": "What is the complete delivery street address?",
    "city": "What is the city?",
    "state": "What is the state?",
    "postal_code": "What is the postal code?",
}
ADDRESS_COMMANDS = {
    "add an address": "add",
    "add address": "add",
    "save an address": "add",
    "save address": "add",
    "update my delivery address": "edit",
    "update address": "edit",
    "edit address": "edit",
    "remove address": "remove",
    "delete address": "remove",
    "place my order": "checkout",
    "checkout": "checkout",
    "check out": "checkout",
    "place order": "checkout",
}


@dataclass
class LocalPlan:
    plan: Plan
    draft: dict[str, str] | None = None
    choices: list[tuple[str, str]] = field(default_factory=list)


async def address_plan(
    db: AsyncSession, user_id: UUID, message: str, previous: dict[str, str] | None
) -> LocalPlan | None:
    command = message.casefold().strip(" .?!,;:")
    operation = ADDRESS_COMMANDS.get(command)
    if operation is None and previous is None:
        return None
    state = {"operation": operation} if operation is not None else dict(previous or {})
    action = state["operation"]
    if command in {"cancel", "start over"}:
        return LocalPlan(Plan(question="Address entry cancelled."))
    asked = state.get("asked")
    if asked in ADDRESS_FIELDS:
        if not message.strip() or len(message.strip()) > 100:
            return LocalPlan(Plan(question=ADDRESS_QUESTIONS[asked]), state)
        if asked == "postal_code" and not re.fullmatch(r"[0-9A-Za-z -]{3,20}", message):
            return LocalPlan(Plan(question=ADDRESS_QUESTIONS[asked]), state)
        state[asked] = message.strip()
        state.pop("asked", None)
    if action != "add" and "id" not in state:
        addresses = list(
            await db.scalars(
                select(Address)
                .where(Address.user_id == user_id)
                .order_by(Address.created_at.desc())
                .limit(15)
            )
        )
        if not addresses:
            return LocalPlan(
                Plan(
                    question="You have no saved delivery address. Say “add address” to create one."
                )
            )
        requested_label = re.sub(r"^use (?:my |the )?", "", command).removesuffix(
            " address"
        )
        id_by_label = [
            a.id for a in addresses if a.label.casefold() in {command, requested_label}
        ]
        selected = id_by_label[0] if len(id_by_label) == 1 else None
        if selected is None and len(addresses) == 1 and action == "checkout":
            selected = addresses[0].id
        if selected is None:
            return LocalPlan(
                Plan(
                    steps=[Read(tool="addresses")],
                    question="Which saved address label should I use?",
                ),
                state,
                choices=[(address.label, address.label) for address in addresses],
            )
        state["id"] = str(selected)
    if action == "remove":
        return LocalPlan(
            Plan(
                steps=[
                    AddressRemove(tool="remove_address", address_id=UUID(state["id"]))
                ]
            )
        )
    if action == "checkout":
        return LocalPlan(
            Plan(steps=[Checkout(tool="checkout", address_id=UUID(state["id"]))])
        )
    fields = ADDRESS_FIELDS if action == "add" else ADDRESS_FIELDS[1:]
    for key in fields:
        if key not in state:
            return LocalPlan(
                Plan(question=ADDRESS_QUESTIONS[key]), state | {"asked": key}
            )
    values = {field: state[field] for field in fields}
    if action == "add":
        return LocalPlan(
            Plan(
                steps=[
                    AddressAdd(
                        tool="add_address", address=AddressCreate.model_validate(values)
                    )
                ]
            )
        )
    return LocalPlan(
        Plan(
            steps=[
                AddressEdit(
                    tool="edit_address",
                    address_id=UUID(state["id"]),
                    changes=AddressUpdate.model_validate(values),
                )
            ]
        )
    )


async def preference_plan(
    db: AsyncSession, user_id: UUID, message: str
) -> LocalPlan | None:
    normalized = message.casefold().strip(" .?!,;:")
    if normalized in {
        "show products using my preferences",
        "find products using my preferences",
    }:
        saved = list(
            await db.scalars(
                select(PersistentFact)
                .where(PersistentFact.user_id == user_id)
                .order_by(PersistentFact.updated_at.desc(), PersistentFact.id)
                .limit(20)
            )
        )
        rules = [
            rule
            for fact in saved
            if (
                rule := SavedFilter.model_validate(fact.shopping_filter)
                if fact.shopping_filter
                else parse_preference(fact.fact_text)
            )
        ]
        if filters := preferences_to_search(rules):
            return LocalPlan(Plan(steps=[Search(tool="search", filters=filters)]))
        return LocalPlan(
            Plan(
                question="Save a dietary label, preferred brand or package size, budget, or disliked product first."
            )
        )

    return None
