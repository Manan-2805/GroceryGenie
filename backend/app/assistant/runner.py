import asyncio
import logging
import re
import unicodedata
from datetime import datetime, timedelta
from time import perf_counter
from typing import Any
from uuid import UUID, uuid4

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.assistant import operations
from app.assistant.context import (
    DRAFT_TTL,
    ConversationContext,
    Reference,
    contextual_plan,
)
from app.assistant.intent import (
    CustomerIntent,
    Intent,
    SellerIntent,
    price_cap,
    resolve_intent,
    resume_intent,
    search_step,
)
from app.assistant.local import LocalPlan, address_plan, preference_plan
from app.assistant.provider import PRIVATE_TEXT, admit_model_turn, interpret
from app.assistant.routing import deterministic, normalize
from app.assistant.schema import (
    Cart,
    Checkout,
    Plan,
    ProductDetails,
    Read,
    Reorder,
    Search,
    Step,
)
from app.core.security import authenticated_user
from app.db.base import AsyncSessionFactory, utc_now
from app.db.models.enums import ChatMode, UserRole
from app.db.models.session import AgentApproval, ChatSession
from app.db.models.user import User

logger = logging.getLogger(__name__)

YES = {"yes", "yes proceed", "confirm", "approve", "go ahead"}
NO = {"no", "cancel", "decline", "cancel that"}


class Turn(BaseModel):
    text: str
    confirmation_id: UUID | None = None
    records: list[dict[str, Any]] = Field(default_factory=list)
    choices: list[tuple[str, str]] = Field(default_factory=list)
    local_address_draft: dict[str, str] | None = Field(default=None, exclude=True)
    private_input: bool = Field(default=False, exclude=True)
    route: str = Field(default="deterministic", exclude=True)
    context: ConversationContext | None = Field(default=None, exclude=True)

    def event(self) -> dict[str, Any]:
        if self.confirmation_id:
            return {
                "type": "permission_request",
                "summary": self.text,
                "confirmation_id": str(self.confirmation_id),
            }
        event: dict[str, Any] = {
            "type": "response",
            "text": self.text,
            "records": self.records,
        }
        if self.choices:
            event["choices"] = self.choices
        return event


class Proposal(BaseModel):
    plan: Plan
    summaries: list[str]
    checkout_quote: UUID | None = None
    explicit_memory: bool = False
    cart_version: int | None = None


async def owned_conversation(
    db: AsyncSession, user_id: UUID, conversation_id: UUID, *, lock: bool = False
) -> ChatSession:
    query = select(ChatSession).where(
        ChatSession.id == conversation_id, ChatSession.user_id == user_id
    )
    if lock:
        query = query.with_for_update()
    row = (await db.scalars(query)).one_or_none()
    if row is None:
        raise HTTPException(404, "Conversation not found.")
    return row


async def open_conversation(
    db: AsyncSession, user_id: UUID, conversation_id: UUID | None, mode: ChatMode
) -> UUID:
    if conversation_id is not None:
        return (await owned_conversation(db, user_id, conversation_id)).id
    row = ChatSession(user_id=user_id, mode=mode)
    db.add(row)
    await db.flush()
    return row.id


def fast_plan(message: str, role: UserRole) -> Plan | None:
    route = deterministic(message, role)
    if isinstance(route, Plan):
        return route
    if isinstance(route, CustomerIntent) and route.action == "search":
        cap = price_cap(route)
        if (cap is None or cap >= 0) and (
            route.budget is None or (route.quantity or 1) == 1 or route.budget_scope
        ):
            return Plan(steps=[search_step(route)])
    return None


def update_context(
    previous: ConversationContext | None, result: Turn, plan: Plan | None
) -> ConversationContext | None:
    if plan is None:
        return previous
    context = (previous or ConversationContext(seen_at=utc_now())).model_copy(deep=True)
    refs = [
        Reference(id=record["id"], kind=record["kind"], price=record.get("price"))
        for record in result.records
        if record.get("kind")
        in {"product", "cart_product", "inventory_product", "order", "fulfillment"}
    ]
    if refs:
        context.references = refs
        context.selected = refs[0].id if len(refs) == 1 else None
    if search := next((step for step in plan.steps if isinstance(step, Search)), None):
        context.search = search
        context.references = refs
        context.selected = refs[0].id if len(refs) == 1 else None
    if details := next(
        (step for step in plan.steps if isinstance(step, ProductDetails)), None
    ):
        context.selected = details.product_id if refs else None
        if (
            previous
            and refs
            and any(ref.id == details.product_id for ref in previous.references)
        ):
            context.references = previous.references
    carts = [step for step in plan.steps if isinstance(step, Cart)]
    if result.confirmation_id and carts:
        context.cart = carts[0] if len(carts) == 1 else None
        context.cart_pending = context.cart is not None
    elif context.cart_pending and (plan.steps or result.local_address_draft):
        context.cart = None
        context.cart_pending = False
    if refs or search or (result.confirmation_id and carts):
        context.seen_at = utc_now()
    return context


def remember_turn(
    row: ChatSession, message: str, result: Turn, role: UserRole, mode_version: int
) -> None:
    row.history = [
        *row.history[-38:],
        {
            "role": "user",
            "content": message,
            "private": result.private_input or bool(PRIVATE_TEXT.search(message)),
        },
        {
            "role": "assistant",
            "content": result.text,
            "records": result.records,
            "choices": result.choices,
            "confirmation_id": str(result.confirmation_id)
            if result.confirmation_id
            else None,
            "mode": role.value,
            "local_address_draft": result.local_address_draft,
            "mode_version": mode_version,
            "seen_at": utc_now().isoformat(),
            "context": result.context.model_dump(mode="json")
            if result.context
            else None,
        },
    ]
    row.active_turn = None
    row.lease_until = None


async def approval_turn(
    db: AsyncSession,
    row: ChatSession,
    user: User,
    approval_id: UUID | None,
    approved: bool,
) -> Turn:
    query = select(AgentApproval).where(AgentApproval.conversation_id == row.id)
    if approval_id:
        query = query.where(AgentApproval.id == approval_id)
    else:
        query = (
            query.where(AgentApproval.outcome.is_(None))
            .order_by(AgentApproval.created_at.desc())
            .limit(1)
        )
    patch = (await db.scalars(query.with_for_update())).one_or_none()
    if patch is None or patch.mode_version != user.mode_version:
        return Turn(text="There is no matching confirmation in this conversation.")
    if patch.outcome:
        return Turn(text=patch.outcome)
    if patch.expires_at <= utc_now():
        return Turn(text="This confirmation expired. Ask for a new preview.")
    if not approved:
        patch.outcome = "Cancelled. No changes were made."
        return Turn(text=patch.outcome)

    proposal = Proposal.model_validate(patch.proposal)
    try:
        if (
            proposal.cart_version is not None
            and proposal.cart_version != user.cart_version
        ):
            raise HTTPException(409, "Your cart changed. Request a fresh preview.")
        async with db.begin_nested():
            if proposal.checkout_quote:
                result = await operations.finish_checkout(
                    db, user, proposal.checkout_quote, patch.id
                )
            else:
                summaries = [
                    await operations.mutate(
                        db, user, step, explicit_memory=proposal.explicit_memory
                    )
                    for step in proposal.plan.steps
                ]
                if summaries != proposal.summaries:
                    raise HTTPException(
                        409, "The values have changed. Request a fresh preview."
                    )
                result = "Completed.\n" + "\n".join(summaries)
    except HTTPException as exc:
        result = f"No changes were made. {exc.detail}"
    patch.outcome = result
    return Turn(text=result)


async def evaluate_plan(
    db: AsyncSession, row: ChatSession, user: User, plan: Plan, message: str
) -> Turn:
    texts: list[str] = []
    records: list[dict[str, Any]] = []
    mutations: list[Step] = []
    for step in plan.steps:
        if isinstance(step, operations.READS):
            text, items = await operations.read(db, user, step)
            texts.append(text)
            records.extend(items)
        else:
            mutations.append(step)

    if plan.question or not mutations:
        return Turn(
            text="\n".join([*texts, *([plan.question] if plan.question else [])])
            or "I can help with grocery shopping or your seller dashboard.",
            records=records[:25],
        )
    if any(isinstance(step, Checkout) for step in mutations) and len(mutations) != 1:
        return Turn(
            text="Review and confirm other changes first, then request checkout."
        )
    cart_ids = [step.product_id for step in mutations if isinstance(step, Cart)]
    if len(cart_ids) != len(set(cart_ids)):
        return Turn(text="Combine quantities for repeated products in one instruction.")
    if len(cart_ids) > 1:
        mutations = sorted(
            mutations,
            key=lambda step: step.product_id if isinstance(step, Cart) else UUID(int=0),
        )
    cart_version = (
        user.cart_version
        if any(isinstance(step, Cart | Reorder) for step in mutations)
        else None
    )
    explicitly_save = bool(
        re.search(r"\b(remember|save (?:my |this )?preference)\b", message, flags=re.I)
    )
    quote_id = None
    if len(mutations) == 1 and isinstance(mutations[0], Checkout):
        quote_id, summary = await operations.prepare_checkout(db, user, mutations[0])
        summaries = [summary]
    else:
        preview = await db.begin_nested()
        try:
            summaries = [
                await operations.mutate(db, user, step, explicit_memory=explicitly_save)
                for step in mutations
            ]
        finally:
            await preview.rollback()
        await db.refresh(user)
    proposal = Proposal(
        plan=Plan(steps=mutations),
        summaries=summaries,
        checkout_quote=quote_id,
        explicit_memory=explicitly_save,
        cart_version=cart_version,
    )
    approval = AgentApproval(
        conversation_id=row.id,
        mode_version=user.mode_version,
        expires_at=utc_now() + timedelta(minutes=4),
        proposal=proposal.model_dump(mode="json"),
    )
    db.add(approval)
    await db.flush()
    return Turn(
        text="\n".join([*texts, "Review and confirm these changes.", *summaries]),
        confirmation_id=approval.id,
        records=records[:25],
    )


async def run_turn(
    conversation_id: UUID,
    user_id: UUID,
    token: str | None,
    message: str,
    approval_id: UUID | None = None,
    approved: bool | None = None,
) -> Turn:
    claim = uuid4()
    started = perf_counter()
    route_name = "deterministic"
    action = "clarify"
    intent_ms = db_ms = operation_ms = 0
    message = " ".join(unicodedata.normalize("NFC", message).split())
    cleaned = normalize(message)
    finished = False
    async with AsyncSessionFactory.begin() as db:
        row = await owned_conversation(db, user_id, conversation_id, lock=True)
        user = await authenticated_user(db, token)
        if user is None or user.id != user_id:
            raise HTTPException(401, "Sign in again.")
        if (
            row.active_turn is not None
            and row.lease_until
            and row.lease_until > utc_now()
        ):
            raise HTTPException(409, "Wait for the current turn to finish.")
        role, version = user.role, user.mode_version
        latest = row.history[-1] if row.history else {}
        compatible = (
            latest.get("mode_version") == version and latest.get("mode") == role.value
        )
        context = (
            ConversationContext.recover(latest.get("context")) if compatible else None
        )
        seen_at = latest.get("seen_at")
        draft = (
            latest.get("local_address_draft")
            if compatible
            and seen_at
            and utc_now() - datetime.fromisoformat(seen_at) <= DRAFT_TTL
            else None
        )
        if approval_id is not None or (draft is None and cleaned in YES | NO):
            user = await db.get(
                User, user_id, with_for_update=True, populate_existing=True
            )
            current = await authenticated_user(db, token)
            if user is None or current is None or current.id != user_id:
                raise HTTPException(401, "Sign in again.")
            if user.mode_version != version:
                raise HTTPException(409, "The active mode changed. Try again.")
            result = await approval_turn(
                db,
                row,
                user,
                approval_id,
                approved if approved is not None else cleaned in YES,
            )
            if context:
                if result.text.startswith("Completed.") and (
                    context.cart
                    and context.cart.operation == "add"
                    and (
                        approval_id is None
                        or latest.get("confirmation_id") == str(approval_id)
                    )
                ):
                    context.completed_change = result.text[:500]
                elif result.text.startswith(("Cancelled.", "No changes")):
                    context.cart = None
                context.cart_pending = False
                result.context = context
            result.route = "confirmation"
            remember_turn(row, message, result, user.role, user.mode_version)
            logger.info(
                "assistant_turn turn_id=%s route=confirmation duration_ms=%d",
                claim,
                (perf_counter() - started) * 1000,
            )
            return result
        row.active_turn, row.lease_until = claim, utc_now() + timedelta(seconds=35)
        local: LocalPlan | None = None
        if cleaned == "start over":
            context = None
            local = LocalPlan(Plan(question="Started over. What would you like to do?"))
        elif cleaned in NO and draft:
            local = LocalPlan(Plan(question="Cancelled. No changes were made."))
        elif draft and draft.get("operation", "").startswith("intent_"):
            local = await resume_intent(db, user_id, role, draft, message)
        elif role == UserRole.customer:
            local = await preference_plan(db, user_id, message)
            if local is None:
                address_draft = (
                    draft
                    if draft
                    and draft.get("operation") in {"add", "edit", "remove", "checkout"}
                    else None
                )
                if cleaned in {
                    "show my cart and then help me checkout",
                    "show my cart and help me checkout",
                    "show my cart then checkout",
                }:
                    local = await address_plan(db, user_id, "checkout", None)
                    if local:
                        local.plan.steps.insert(0, Read(tool="view_cart"))
                else:
                    local = await address_plan(db, user_id, message, address_draft)

    try:
        intent_started = perf_counter()
        route = (
            local.plan
            if local
            else contextual_plan(message, role, context) or deterministic(message, role)
        )
        plan = route if isinstance(route, Plan) else None
        intents: tuple[Intent, ...] = (
            route
            if isinstance(route, tuple)
            else (route,)
            if isinstance(route, CustomerIntent | SellerIntent)
            else ()
        )
        if not plan and not intents:
            if PRIVATE_TEXT.search(message):
                plan = Plan(
                    question="For private details, use the corresponding form in Settings."
                )
            elif not admit_model_turn(user_id):
                route_name = "limited"
                plan = Plan(
                    question="Too many assistant requests. Wait a moment and retry."
                )
            else:
                route_name = "model"
                try:
                    async with asyncio.timeout(26):
                        inferred = await interpret(message, role)
                        intents = (inferred,) if inferred else ()
                except TimeoutError:
                    route_name = "provider_timeout"
                if not intents and route_name == "model":
                    route_name = "provider_unavailable"
        intent_ms = round((perf_counter() - intent_started) * 1000)
        async with AsyncSessionFactory.begin() as db:
            row = await owned_conversation(db, user_id, conversation_id, lock=True)
            user = await authenticated_user(db, token)
            if user is None or user.id != user_id:
                raise HTTPException(401, "Sign in again.")
            user = await db.get(
                User, user_id, with_for_update=True, populate_existing=True
            )
            if user is None or user.mode_version != version or row.active_turn != claim:
                raise HTTPException(
                    409, "The conversation or active mode changed. Try again."
                )
            await db.execute(
                update(AgentApproval)
                .where(
                    AgentApproval.conversation_id == row.id,
                    AgentApproval.outcome.is_(None),
                )
                .values(outcome="This confirmation was replaced. No changes were made.")
            )
            try:
                async with db.begin_nested():
                    resolution_started = perf_counter()
                    if intents:
                        resolved = [
                            await resolve_intent(
                                db,
                                user_id,
                                role,
                                intent,
                                message,
                                trusted=route_name == "deterministic",
                            )
                            for intent in intents
                        ]
                        if len(resolved) == 1:
                            local = resolved[0]
                            plan = local.plan
                        elif any(item.draft or item.plan.question for item in resolved):
                            plan = Plan(
                                question="One or more products need clarification. Name the exact products and package quantities, then try again."
                            )
                        else:
                            plan = Plan(
                                steps=[
                                    step
                                    for item in resolved
                                    for step in item.plan.steps
                                ]
                            )
                    db_ms = round((perf_counter() - resolution_started) * 1000)
                    operation_started = perf_counter()
                    if plan and plan.steps:
                        action = ",".join(step.tool for step in plan.steps)
                    result = (
                        await evaluate_plan(db, row, user, plan, message)
                        if plan
                        else Turn(
                            text="Natural-language planning is unavailable. Try “show my cart”, “show my orders”, or use the marketplace pages."
                        )
                    )
                    operation_ms = round((perf_counter() - operation_started) * 1000)
            except HTTPException as exc:
                result = Turn(text=str(exc.detail))
            if local:
                result.local_address_draft = local.draft
                result.private_input = bool(
                    local.draft and not local.draft["operation"].startswith("intent_")
                ) or bool(PRIVATE_TEXT.search(message))
                result.choices = local.choices
            result.context = update_context(context, result, plan)
            result.route = route_name
            remember_turn(row, message, result, role, version)
        finished = True
        logger.info(
            "assistant_turn turn_id=%s route=%s action=%s intent_ms=%d resolution_ms=%d operation_ms=%d duration_ms=%d",
            claim,
            route_name,
            action,
            intent_ms,
            db_ms,
            operation_ms,
            (perf_counter() - started) * 1000,
        )
        return result
    except asyncio.CancelledError:
        logger.info(
            "assistant_turn_cancelled turn_id=%s route=%s elapsed_ms=%d",
            claim,
            route_name,
            (perf_counter() - started) * 1000,
        )
        raise
    finally:
        if not finished:
            await release_turn(conversation_id, claim)


async def release_turn(conversation_id: UUID, claim: UUID) -> None:
    async with AsyncSessionFactory.begin() as db:
        await db.execute(
            update(ChatSession)
            .where(
                ChatSession.id == conversation_id,
                ChatSession.active_turn == claim,
            )
            .values(active_turn=None, lease_until=None)
        )
