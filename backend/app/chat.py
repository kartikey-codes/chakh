"""The chat endpoint: loads the conversation, runs Genie, streams events and saves the result."""

import logging
from collections import Counter
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Annotated
from uuid import uuid4
from zoneinfo import ZoneInfo

import httpx2
from anyio import to_thread
from fastapi import APIRouter, BackgroundTasks
from fastapi.responses import StreamingResponse
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from . import accounts, ordering
from .api import Db, Me, stream
from .config import settings
from .db import SessionLocal
from .genie import Turn, run_turn
from .llm import LLMError
from .mcp_server import mcp_app
from .models import Chat, User
from .rules import Refused, allergens_said, limit_said
from .tracing import TurnTrace, save_feedback

router = APIRouter(prefix="/api/chat")
log = logging.getLogger(__name__)
KEEP_MESSAGES = 30
HISTORY_FOR_MODEL = 12  # the cart and preview are in the notes, so old messages matter little


class ChatIn(BaseModel):
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class ChatMessage(BaseModel):
    role: str
    text: str
    tools: list[dict] = Field([], description="Tools Genie used for this reply")
    trace_id: str | None = Field(None, description="Where this reply is recorded. Empty when tracing is off")
    liked: bool | None = None


class Feedback(BaseModel):
    trace_id: str = Field(max_length=64)
    liked: bool


@router.get("")
def get_chat(user: Me, db: Db) -> list[ChatMessage]:
    chat = db.get(Chat, user.id)
    return chat.messages if chat else []


@router.delete("", status_code=204)
def new_chat(user: Me, db: Db) -> None:
    if chat := db.get(Chat, user.id):
        db.delete(chat)
        db.commit()


@router.post("/feedback", status_code=204)
def give_feedback(data: Feedback, user: Me, db: Db, later: BackgroundTasks) -> None:
    """A thumb up or down on one reply. A bad reply is also kept in Langfuse as a future test case."""
    chat = db.get(Chat, user.id)
    messages = chat.messages if chat else []
    place = next((i for i, m in enumerate(messages) if m.get("trace_id") == data.trace_id), None)
    if place is None:  # people can only rate replies in their own chat
        raise Refused("not_found", "That reply isn't in this chat any more.", 404)
    chat.messages = [{**m, "liked": data.liked} if i == place else m for i, m in enumerate(messages)]
    db.commit()
    before = [{"role": m["role"], "text": m["text"]} for m in messages[max(0, place - 3) : place]]
    later.add_task(save_feedback, data.trace_id, data.liked, before, user.address)


@router.post("")
def send_message(data: ChatIn, user: Me, db: Db) -> StreamingResponse:
    """Server-sent events: text, discard (take that text back), tool_call, tool_result, error, and finally done."""
    accounts.rate_limit(f"chat:{user.id}", settings.chat_messages_per_minute)
    user_id = user.id
    db.close()  # don't hold a database connection while the model thinks
    return stream(chat_events(user_id, data.message))


async def chat_events(user_id: int, message: str) -> AsyncIterator[dict]:
    history, waiting_for, limits, notes, token, chat_id, address = await to_thread.run_sync(load, user_id, message)

    async def remember(limits: dict) -> None:
        await to_thread.run_sync(remember_limits, user_id, limits)

    trace, reply, error = TurnTrace(user_id, message, chat_id, address), "", None
    try:
        async with genie_client(token) as client:
            try:
                async for event in run_turn(client, notes, history, message, waiting_for, limits, trace, remember):
                    if isinstance(event, Turn):
                        await to_thread.run_sync(save, user_id, event, limits, trace.trace_id)
                        reply = event.text
                        event = {**done_event(event), "trace_id": trace.trace_id}
                    yield event
            except LLMError as e:
                error = str(e)
                yield {"type": "error", "message": error}
    except Exception:
        log.exception("Genie failed")
        error = "crash"
        yield {"type": "error", "message": "Something went wrong. Nothing was ordered in this reply unless it said so."}
    finally:
        trace.end(reply, error)
        await to_thread.run_sync(forget_token, token)


def done_event(turn: Turn) -> dict:
    return {
        "type": "done",
        "waiting_for_yes": turn.waiting_for is not None,
        "tool_calls": len(turn.tools),
        "llm_calls": turn.llm_calls,
        "input_tokens": turn.input_tokens,
        "output_tokens": turn.output_tokens,
        "models": sorted(turn.models),
    }


@asynccontextmanager
async def genie_client(token: str) -> AsyncIterator[Client]:
    """Genie is an ordinary MCP client: same endpoint, same bearer check. Only the network hop is skipped."""
    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=mcp_app), headers={"Authorization": f"Bearer {token}"}, timeout=60
    ) as http:
        async with Client(streamable_http_client("http://localhost:8000/mcp", http_client=http)) as client:
            yield client


# ---------- what is stored, and what the model is told ----------


def load(user_id: int, message: str) -> tuple[list[dict], dict | None, dict, str, str, str, str]:
    """Reads the conversation, and saves the user's message before the model runs.

    That way a failed reply can't lose an allergy the user has just mentioned.
    """
    with SessionLocal() as db:
        user = db.get_one(User, user_id)
        chat = db.get(Chat, user_id)
        if chat is None:
            chat = Chat(user_id=user_id, messages=[], waiting_for=None)
            db.add(chat)
        history, waiting_for = chat.messages, chat.waiting_for
        limits = {"avoid": [], "max_total": None, **(history[-1].get("limits") or {} if history else {})}
        # An empty cart means the order was placed with the button or cleared, so an old "yes?" no longer counts.
        if waiting_for and not ordering.load_cart(db, user).items:
            waiting_for, limits["max_total"] = None, None

        limits["avoid"] = sorted({*limits["avoid"], *allergens_said(message)})
        if limits["avoid"]:
            ordering.avoid_from_now_on(db, user, limits["avoid"])
        if new_limit := limit_said(message):
            # The open preview was made without this limit, so it needs a new one.
            limits["max_total"], waiting_for = new_limit, None

        # Kept in the messages, so clearing the chat starts a new id.
        chat_id = (history[-1].get("chat_id") if history else None) or uuid4().hex
        said = {"role": "user", "text": message, "tools": [], "limits": limits, "chat_id": chat_id}
        chat.messages = [*history, said][-KEEP_MESSAGES:]
        chat.waiting_for = waiting_for
        db.commit()
        token = accounts.issue_token(db, user, "mcp", days=1).token
        notes = notes_for(db, user, waiting_for, limits)
        return history[-HISTORY_FOR_MODEL:], waiting_for, limits, notes, token, chat_id, user.address


def change_chat(user_id: int, change: Callable[[Chat], None]) -> None:
    """Does nothing if the chat is gone: "New chat" may be pressed, in another tab too, while Genie is replying."""
    with SessionLocal() as db:
        chat = db.get(Chat, user_id)
        if chat is None or not chat.messages:
            return
        change(chat)
        try:
            db.commit()
        except StaleDataError:  # it was cleared after we read it
            db.rollback()


def remember_limits(user_id: int, limits: dict) -> None:
    """Keep what a model read in the message just saved, on the cart and in the chat."""
    with SessionLocal() as db:
        ordering.avoid_from_now_on(db, db.get_one(User, user_id), limits["avoid"])
        db.commit()

    def change(chat: Chat) -> None:
        chat.messages = [*chat.messages[:-1], {**chat.messages[-1], "limits": limits}]

    change_chat(user_id, change)


def save(user_id: int, turn: Turn, limits: dict, trace_id: str | None) -> None:
    if any(t["name"] == "place_order" and t["ok"] for t in turn.tools) and not turn.waiting_for:
        limits = {**limits, "max_total": None}  # that limit was for the order just placed
    reply = {"role": "assistant", "text": turn.text, "tools": turn.tools, "limits": limits, "trace_id": trace_id}

    def change(chat: Chat) -> None:
        chat.messages = [*chat.messages, {**reply, "chat_id": chat.messages[-1].get("chat_id")}][-KEEP_MESSAGES:]
        chat.waiting_for = turn.waiting_for

    change_chat(user_id, change)


def forget_token(token: str) -> None:
    with SessionLocal() as db:
        accounts.revoke_token(db, token)


def notes_for(db: Session, user: User, waiting_for: dict | None, limits: dict) -> str:
    """Facts from the database, fresh every turn, so 'make it two' never relies on the model's memory."""
    cart = ordering.cart_out(user, ordering.load_cart(db, user))
    items = ", ".join(f"{i.quantity} x {i.name} ({i.dish_id}, ₹{i.price})" for i in cart.items)
    orders = ordering.list_orders(db, user, limit=10)
    lines = [
        f"- Time now: {datetime.now(ZoneInfo('Asia/Kolkata')):%A %I:%M %p}",
        f"- User: {user.name or 'no name'}; diet {user.diet}; allergens {', '.join(user.allergens) or 'none'}; "
        f"budget {f'₹{user.budget}' if user.budget else 'none set'}; {user.city}",
        f"- Cart: {items}, from {cart.restaurant_name} ({cart.restaurant_id}), total ₹{cart.total}"
        if items
        else "- Cart: empty",
    ]
    if limits["avoid"]:
        lines.append(
            f"- Said in this chat, and enforced: avoid {', '.join(limits['avoid'])}. Only a new chat with an "
            "empty cart lifts this."
        )
    if limits["max_total"]:
        lines.append(f"- Said in this chat, and enforced: at most ₹{limits['max_total']} for this order")
    if problems := [i.problem for i in cart.items if i.problem]:
        lines.append(f"- The cart can't be ordered as it is: {' '.join(problems)}")
    if waiting_for and "confirmation_id" in waiting_for:
        lines.append("- You showed a preview and asked for a yes.")
    elif waiting_for:
        lines.append(f"- You asked to go over the limit. If they agree: approved_total={waiting_for['approved_total']}")
    if orders:
        lines.append(f"- Latest order: {orders[0].order_id}, {orders[0].status}, from {orders[0].restaurant_name}")
        usual = Counter(
            (i.name, i.dish_id, o.restaurant_name)
            for o in orders
            if o.status != "CANCELLED" and not o.group_code
            for i in o.items
        )
        lines += [f"- Ordered before: {n} ({d}) from {r}, {c} times" for (n, d, r), c in usual.most_common(3)]
    return "\n".join(lines)
