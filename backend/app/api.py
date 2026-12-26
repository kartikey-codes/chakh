"""REST API for the web app. Each route only translates HTTP into a call to the shared functions."""

import json
from asyncio import sleep
from collections.abc import AsyncIterator
from typing import Annotated, Literal

from anyio import to_thread
from fastapi import APIRouter, Cookie, Depends, Header, Query, Request, Response
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from . import accounts, catalog, graph, ordering
from .config import settings
from .db import SessionLocal, get_db
from .models import User
from .rules import Refused, normalise_allergens
from .schemas import (
    CartItemIn,
    CartOut,
    EvalProfile,
    LoginIn,
    LoginOut,
    Menu,
    OrderOut,
    PlaceIn,
    PlaceOut,
    PreviewIn,
    PreviewOut,
    Profile,
    SearchResult,
    Signup,
    StatusEvent,
    Suggestions,
    TokenOut,
)

router = APIRouter(prefix="/api")
COOKIE = "twiggy_session"
Db = Annotated[Session, Depends(get_db)]


def current_user(
    db: Db,
    twiggy_session: Annotated[str | None, Cookie()] = None,
    authorization: Annotated[str | None, Header()] = None,
) -> User:
    """The web app sends a session cookie. The phone app and scripts send a bearer token instead."""
    token = None
    if authorization and authorization.lower().startswith("bearer "):
        bearer = authorization[7:].strip()
        token = accounts.find_token(db, bearer, "session") or accounts.find_token(db, bearer, "mcp")
    elif twiggy_session:
        token = accounts.find_token(db, twiggy_session, "session")
    if token is None:
        raise Refused("not_logged_in", "Please log in.", 401)
    return db.get(User, token.user_id)


Me = Annotated[User, Depends(current_user)]


def start_session(db: Session, response: Response, user: User, in_app: bool) -> LoginOut:
    session = accounts.issue_token(db, user, "session", settings.session_days)
    if in_app:
        return LoginOut(profile=profile_out(user), session_token=session.token)
    response.set_cookie(
        COOKIE, session.token, max_age=settings.session_days * 86400,
        httponly=True, samesite="lax", secure=settings.is_https,
    )  # fmt: skip
    return LoginOut(profile=profile_out(user), session_token=None)  # page scripts never see the web session


def profile_out(user: User) -> Profile:
    return Profile.model_validate(user, from_attributes=True)


# ---------- accounts ----------


@router.post("/auth/signup", status_code=201)
def signup(data: Signup, db: Db, response: Response) -> LoginOut:
    return start_session(db, response, accounts.sign_up(db, data), data.in_app)


@router.post("/auth/login")
def login(data: LoginIn, db: Db, response: Response) -> LoginOut:
    accounts.rate_limit(f"login:{data.email.lower()}", settings.login_attempts_per_minute)
    return start_session(db, response, accounts.log_in(db, data.email, data.password), data.in_app)


@router.post("/auth/logout", status_code=204)
def logout(
    db: Db,
    response: Response,
    twiggy_session: Annotated[str | None, Cookie()] = None,
    authorization: Annotated[str, Header()] = "",
) -> None:
    for token in (twiggy_session, authorization.removeprefix("Bearer ")):
        if token:
            accounts.revoke_token(db, token)
    response.delete_cookie(COOKIE)


@router.get("/profile")
def get_profile(user: Me) -> Profile:
    return profile_out(user)


@router.put("/profile")
def update_profile(data: Profile, user: Me, db: Db) -> Profile:
    for field, value in data.model_dump().items():
        setattr(user, field, value)
    db.commit()
    return profile_out(user)


@router.post("/mcp-token", status_code=201)
def create_mcp_token(user: Me, db: Db) -> TokenOut:
    """A token to paste into Claude Desktop, Cursor or MCP Inspector. Shown once."""
    return accounts.issue_token(db, user, "mcp", settings.mcp_token_days)


@router.delete("/mcp-token", status_code=204)
def revoke_mcp_tokens(user: Me, db: Db) -> None:
    accounts.revoke_mcp_tokens(db, user)


@router.post("/eval/token")
def eval_token(data: EvalProfile, db: Db, request: Request) -> TokenOut:
    """For automated tests: a new user with this profile, and an MCP token for it."""
    accounts.rate_limit(f"eval:{request.client.host if request.client else ''}", settings.eval_tokens_per_minute)
    return accounts.issue_token(db, accounts.create_eval_user(db, data), "mcp", settings.eval_token_days)


# ---------- catalogue ----------


@router.get("/restaurants")
def search_restaurants(
    user: Me,
    db: Db,
    q: str | None = None,
    cuisine: str | None = None,
    veg_only: bool = False,
    max_price: Annotated[int | None, Query(gt=0)] = None,
    min_rating: Annotated[float | None, Query(ge=0, le=5)] = None,
    max_eta_minutes: Annotated[int | None, Query(gt=0)] = None,
    min_spice: Annotated[int | None, Query(ge=0, le=5)] = None,
    max_spice: Annotated[int | None, Query(ge=0, le=5)] = None,
    avoid_allergens: Annotated[list[str], Query()] = [],  # noqa: B006
    sort_by: Literal["rating", "price", "eta"] = "rating",
    limit: Annotated[int, Query(ge=1, le=20)] = 20,
) -> SearchResult:
    avoid = sorted({*user.allergens, *normalise_allergens(avoid_allergens)})
    return catalog.search(
        db, user, avoid, query=q, cuisine=cuisine, veg_only=veg_only, max_price=max_price, min_rating=min_rating,
        max_eta_minutes=max_eta_minutes, min_spice=min_spice, max_spice=max_spice, sort_by=sort_by, limit=limit,
    )  # fmt: skip


@router.get("/restaurants/{restaurant_id}/menu")
def get_menu(restaurant_id: str, user: Me, db: Db) -> Menu:
    return catalog.menu(db, user, user.allergens, restaurant_id)


@router.get("/suggestions")
def suggestions(
    user: Me, db: Db, like: str | None = None, limit: Annotated[int, Query(ge=1, le=10)] = 5
) -> Suggestions:
    return graph.suggest(db, user, user.allergens, like, limit=limit)


# ---------- cart and orders ----------


@router.get("/cart")
def view_cart(user: Me, db: Db) -> CartOut:
    return ordering.cart_out(user, ordering.load_cart(db, user))


@router.put("/cart/items")
def set_cart_item(data: CartItemIn, user: Me, db: Db) -> CartOut:
    return ordering.set_cart_item(db, user, **data.model_dump())


@router.post("/orders/preview")
def preview_order(data: PreviewIn, user: Me, db: Db) -> PreviewOut:
    return ordering.preview_order(db, user, **data.model_dump())


@router.post("/orders")
def place_order(data: PlaceIn, user: Me, db: Db) -> PlaceOut:
    return ordering.place_order(db, user, data.confirmation_id)


@router.get("/orders")
def list_orders(user: Me, db: Db) -> list[OrderOut]:
    return ordering.list_orders(db, user)


@router.get("/orders/{order_id}")
def track_order(order_id: str, user: Me, db: Db) -> OrderOut:
    return ordering.order_out(ordering.find_order(db, user, order_id))


@router.get("/orders/{order_id}/schedule")
def order_schedule(order_id: str, user: Me, db: Db) -> list[StatusEvent]:
    return ordering.schedule(ordering.find_order(db, user, order_id))


@router.get("/orders/{order_id}/events")
def follow_order(order_id: str, user: Me, db: Db) -> StreamingResponse:
    """Server-sent events: the order now, then again on every change until it is delivered or cancelled."""
    ordering.find_order(db, user, order_id)  # refuse a wrong id before the stream starts
    user_id = user.id
    db.close()
    return stream(order_events(user_id, order_id))


async def order_events(user_id: int, order_id: str) -> AsyncIterator[dict]:
    def read() -> dict:
        with SessionLocal() as db:
            user = db.get_one(User, user_id)
            return ordering.order_out(ordering.find_order(db, user, order_id)).model_dump(mode="json")

    last = None
    while True:
        order = await to_thread.run_sync(read)
        if order["status"] != last:
            last = order["status"]
            yield order
        if last in ("DELIVERED", "CANCELLED"):
            return
        await sleep(settings.order_poll_seconds)


def stream(events: AsyncIterator[dict]) -> StreamingResponse:
    async def lines() -> AsyncIterator[str]:
        async for event in events:
            yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

    headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    return StreamingResponse(lines(), media_type="text/event-stream", headers=headers)


@router.post("/orders/{order_id}/cancel")
def cancel_order(order_id: str, user: Me, db: Db) -> OrderOut:
    return ordering.cancel_order(db, user, order_id)
