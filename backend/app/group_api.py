"""REST routes for group orders. Friends don't need an account: joining sets a cookie that works for one group only."""

from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, Header, Response

from . import accounts, catalog, groups, ordering
from .api import Db, Me, current_user
from .config import settings
from .models import Group, GroupMember, Order, User
from .rules import Refused
from .schemas import GroupItemIn, GroupJoin, GroupOrder, GroupOut, GroupReady, GroupStart, Menu, PreviewIn, PreviewOut
from .tracing import recorded

router = APIRouter(prefix="/api/groups")
COOKIE = "chakh_group"


def maybe_user(
    db: Db,
    twiggy_session: Annotated[str | None, Cookie()] = None,
    authorization: Annotated[str | None, Header()] = None,
) -> User | None:
    try:
        return current_user(db, twiggy_session, authorization)
    except Refused:
        return None


Visitor = Annotated[User | None, Depends(maybe_user)]
Key = Annotated[str | None, Cookie(alias=COOKIE)]


def show(db: Db, group: Group, viewer: GroupMember | None) -> GroupOut:
    order = None
    if group.order_id and viewer:
        placed = ordering.order_out(db.get_one(Order, group.order_id))
        order = GroupOrder(status=placed.status, placed_at=placed.placed_at, eta_minutes=placed.eta_minutes)
    return groups.group_out(group, viewer, order)


@router.post("", status_code=201)
@recorded
def start_group(data: GroupStart, user: Me, db: Db) -> GroupOut:
    group = groups.start(db, user, data.restaurant_id)
    return show(db, group, groups.member_of(group, user, None))


@router.get("/mine")
def my_group(user: Me, db: Db) -> GroupOut | None:
    group = groups.current_group(db, user)
    return show(db, group, groups.member_of(group, user, None)) if group else None


@router.get("/{code}")
def view_group(code: str, db: Db, user: Visitor, key: Key = None) -> GroupOut:
    group = groups.load_group(db, code)
    return show(db, group, groups.member_of(group, user, key))


@router.post("/{code}/join", status_code=201)
def join_group(code: str, data: GroupJoin, db: Db, user: Visitor, response: Response, key: Key = None) -> GroupOut:
    accounts.rate_limit(f"join:{code}", settings.group_joins_per_minute)
    if groups.member_of(groups.load_group(db, code), user, key):
        raise Refused("already_joined", "You're already in this group order.")
    key = groups.join(db, code, **data.model_dump())
    response.set_cookie(
        COOKIE, key, path=f"/api/groups/{code}", max_age=settings.session_days * 86400,
        httponly=True, samesite="lax", secure=settings.is_https,
    )  # fmt: skip
    group = groups.load_group(db, code)
    return show(db, group, groups.member_of(group, None, key))


@router.put("/{code}/me")
def update_me(code: str, data: GroupJoin, db: Db, user: Visitor, key: Key = None) -> GroupOut:
    group = groups.open_group(db, code)
    me = groups.require_member(group, user, key)
    groups.update_me(group, me, **data.model_dump())
    db.commit()
    return show(db, group, me)


@router.get("/{code}/menu")
def group_menu(code: str, db: Db, user: Visitor, key: Key = None) -> Menu:
    """The restaurant's menu, checked for the person asking."""
    group = groups.load_group(db, code)
    me = groups.eater(group, groups.require_member(group, user, key))
    return catalog.menu(db, me, me.allergens, group.restaurant_id)


@router.put("/{code}/items")
def set_group_item(code: str, data: GroupItemIn, db: Db, user: Visitor, key: Key = None) -> GroupOut:
    group = groups.open_group(db, code)
    me = groups.require_member(group, user, key)
    groups.set_item(db, group, me, **data.model_dump())
    db.commit()
    return show(db, group, me)


@router.put("/{code}/ready")
def set_ready(code: str, data: GroupReady, db: Db, user: Visitor, key: Key = None) -> GroupOut:
    group = groups.open_group(db, code)
    me = groups.require_member(group, user, key)
    me.ready = data.ready
    db.commit()
    return show(db, group, me)


@router.delete("/{code}/members/{member_id}")
def remove_member(code: str, member_id: int, db: Db, user: Visitor, key: Key = None) -> GroupOut:
    """The host can remove anyone, and friends can leave."""
    group = groups.open_group(db, code)
    asking = groups.require_member(group, user, key)
    groups.remove(group, asking, member_id)
    db.commit()
    return show(db, group, asking if asking.id != member_id else None)


@router.post("/{code}/preview")
@recorded
def preview_group(code: str, data: PreviewIn, user: Me, db: Db) -> PreviewOut:
    """Host only. The confirmation id then goes to POST /api/orders, like any other order."""
    return ordering.preview_order(db, user, **data.model_dump(), group_code=code)


@router.post("/{code}/cancel")
@recorded
def cancel_group(code: str, user: Me, db: Db) -> GroupOut:
    group = groups.open_group(db, code)
    groups.require_host(group, user)
    group.cancelled_at = groups.now()
    db.commit()
    return show(db, group, groups.member_of(group, user, None))
