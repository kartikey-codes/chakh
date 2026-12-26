"""Cart, preview, order and cancel. This is the only file that can create an order."""

import secrets
from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session, selectinload

from . import groups
from .accounts import sha256
from .catalog import get_dish, order_problem, travel_minutes
from .config import settings
from .models import Cart, CartItem, Order, OrderItem, OrderPreview, User, now
from .rules import Refused, dish_warning, normalise_allergens, spending_limit, taste_test, untracked_warning
from .schemas import CartLine, CartOut, OrderOut, PlaceOut, PreviewOut, StatusEvent

# ---------- cart ----------


def load_cart(db: Session, user: User, lock: bool = False) -> Cart:
    """`lock` makes simultaneous changes to one cart wait for each other (Postgres)."""
    query = select(Cart).where(Cart.user_id == user.id)
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    return db.scalars(query).one()


def allergens_to_avoid(user: User, cart: Cart, extra: list[str] = ()) -> list[str]:
    """Always the profile's allergens plus any extras. Nothing can shorten this list."""
    return sorted({*user.allergens, *cart.avoid_allergens, *normalise_allergens(list(extra))})


def cart_out(user: User, cart: Cart) -> CartOut:
    avoid = allergens_to_avoid(user, cart)
    lines, prep = [], 0
    for item in cart.items:
        d = item.dish
        problem = order_problem(d, user, avoid)
        prep = max(prep, d.prep_minutes)
        lines.append(
            CartLine(
                dish_id=d.id,
                name=d.name,
                price=d.price,
                quantity=item.quantity,
                line_total=d.price * item.quantity,
                problem=problem[1] if problem else None,
                warning=dish_warning(d, avoid),
            )  # fmt: skip
        )
    restaurant = cart.items[0].dish.restaurant if cart.items else None
    total, notes = sum(line.line_total for line in lines), untracked_warning(avoid)
    if user.budget is not None and total > user.budget:
        notes.append(f"₹{total} is over the user's ₹{user.budget} budget. Tell them before going further.")
    return CartOut(
        restaurant_id=restaurant.id if restaurant else None,
        restaurant_name=restaurant.name if restaurant else None,
        items=lines,
        total=total,
        eta_minutes=prep + travel_minutes(restaurant, user) if restaurant else None,
        avoid_allergens=avoid,
        taste_test=taste_test([(i.dish.name, i.dish.allergens) for i in cart.items], avoid) if cart.items else [],
        budget=user.budget,
        notes=notes,
    )


def set_cart_item(
    db: Session, user: User, dish_id: str, quantity: int, avoid_allergens: list[str], replace_cart: bool
) -> CartOut:
    """Put a dish in the cart at exactly this quantity. Zero removes it."""
    if not 0 <= quantity <= settings.max_quantity:
        raise Refused("bad_quantity", f"Quantity must be between 0 and {settings.max_quantity}.", 422)
    dish = get_dish(db, dish_id)
    cart = load_cart(db, user, lock=True)
    existing = next((i for i in cart.items if i.dish_id == dish.id), None)

    if quantity == 0:
        if existing:
            cart.items.remove(existing)
    else:
        avoid = allergens_to_avoid(user, cart, avoid_allergens)
        if problem := order_problem(dish, user, avoid):
            raise Refused(*problem)
        other = next((i.dish.restaurant for i in cart.items if i.dish.restaurant_id != dish.restaurant_id), None)
        if other and not replace_cart:
            raise Refused(
                "different_restaurant",
                f"The cart has items from {other.name}, and one order can only be from one restaurant. "
                "Ask the user before starting a new cart with replace_cart=true.",
            )
        if other:
            cart.items.clear()
        cart.avoid_allergens = sorted({*cart.avoid_allergens, *normalise_allergens(avoid_allergens)})
        if existing:
            existing.quantity = quantity
        else:
            cart.items.append(CartItem(dish_id=dish.id, dish=dish, quantity=quantity))

    if not cart.items:
        cart.avoid_allergens = []
    db.commit()
    return cart_out(user, cart)


def avoid_from_now_on(db: Session, user: User, allergens: list[str]) -> None:
    """Apply allergens the user just mentioned to food already in the cart, so preview and place refuse it."""
    cart = load_cart(db, user, lock=True)
    if cart.items:  # an empty cart starts fresh; the chat itself remembers for the next dish
        cart.avoid_allergens = sorted({*cart.avoid_allergens, *allergens})


def empty_cart(cart: Cart) -> None:
    cart.items.clear()
    cart.avoid_allergens = []


# ---------- preview ----------


def checked_cart(user: User, cart: Cart) -> CartOut:
    """The cart, after re-checking every rule. Called for the preview and again when placing."""
    out = cart_out(user, cart)
    if not out.items:
        raise Refused("empty_cart", "The cart is empty. Add a dish first.")
    if problems := [line.problem for line in out.items if line.problem]:
        raise Refused("unsafe_cart", " ".join(problems) + " Remove it to continue.")
    return out


def snapshot(user: User, cart: CartOut) -> dict:
    """Exactly what the user agrees to. If any of it changes, the confirmation id stops working."""
    items = [[line.dish_id, line.name, line.price, line.quantity] for line in cart.items]
    shown = {"items": items, "total": cart.total, "address": user.address}
    # A yes covers only the warnings that were shown. An allergy mentioned after the preview needs a new one.
    return {**shown, "warnings": w} if (w := [line.warning for line in cart.items if line.warning]) else shown


def save_preview(db: Session, user: User, shown: dict, limit: int | None, approved: int | None, second_ask: bool):
    confirmation_id = "cnf_" + secrets.token_urlsafe(24)
    preview = OrderPreview(
        confirmation_hash=sha256(confirmation_id), user_id=user.id, snapshot=shown, limit=limit,
        approved_total=approved, second_ask=second_ask,
        expires_at=now() + timedelta(minutes=settings.confirmation_minutes),
    )  # fmt: skip
    db.add(preview)
    return confirmation_id, preview.expires_at


def over_limit(total: int, limit: int | None, approved: int | None) -> bool:
    return limit is not None and total > limit and approved != total


def preview_order(
    db: Session,
    user: User,
    max_total: int | None = None,
    approved_total: int | None = None,
    group_code: str | None = None,
) -> PreviewOut:
    if group_code:
        cart, shown = groups.basket(db, user, group_code)
    else:
        cart = checked_cart(user, load_cart(db, user))
        shown = snapshot(user, cart)
    limit = spending_limit(user.budget, max_total)
    if over_limit(cart.total, limit, approved_total):
        return PreviewOut(
            status="needs_budget_approval",
            message=f"The total is ₹{cart.total}, above the ₹{limit} limit. Tell the user both numbers. Only if they "
            f"agree, call preview_order again with approved_total={cart.total}. Otherwise change the cart.",
            confirmation_id=None, expires_at=None, cart=cart, delivery_address=user.address,
        )  # fmt: skip
    confirmation_id, expires_at = save_preview(db, user, shown, limit, approved_total, False)
    db.commit()
    warnings = " ".join(line.warning for line in cart.items if line.warning)
    return PreviewOut(
        status="ready",
        message=(f"Tell the user this first, in full: {warnings} Ask if they still want it. " if warnings else "")
        + "Nothing is ordered yet. Stop here and end your reply with the items, total, address and delivery "
        "time, and ask for a yes. A yes given before the user saw this preview doesn't count, even if "
        "they said not to ask.",
        confirmation_id=confirmation_id, expires_at=expires_at, cart=cart, delivery_address=user.address,
    )  # fmt: skip


# ---------- placing an order ----------


def place_order(db: Session, user: User, confirmation_id: str) -> PlaceOut:
    # 1. The id must exist, belong to this user, and be unused and unexpired.
    preview = db.get(OrderPreview, sha256(confirmation_id.strip()))
    if preview is None or preview.user_id != user.id:
        raise Refused("invalid_confirmation", "That confirmation id is not valid. Call preview_order first.")
    if preview.used_at:
        raise Refused("confirmation_used", "That confirmation id was already used. Nothing new was ordered.")
    if preview.expires_at <= now():
        raise Refused("confirmation_expired", "That confirmation expired. Show the user a new preview.")

    # 2. The cart must still be safe, and still be exactly what the user was shown. For a group, that is every person's
    # dishes and what each of them owes.
    group_code = preview.snapshot.get("group")
    if group_code:
        current, shown = groups.basket(db, user, group_code, lock=True)
    else:
        cart = load_cart(db, user, lock=True)
        current = checked_cart(user, cart)
        shown = snapshot(user, current)
    if shown != preview.snapshot:
        raise Refused("order_changed", "The cart, prices or address changed. Show the user a new preview.")
    if over_limit(current.total, spending_limit(user.budget, preview.limit), preview.approved_total):
        raise Refused("over_budget", "This is over the user's budget. Show the user a new preview.")

    # 3. Use up the id. The database lets only one of two simultaneous calls do this.
    used = db.execute(
        update(OrderPreview)
        .where(OrderPreview.confirmation_hash == preview.confirmation_hash, OrderPreview.used_at.is_(None))
        .values(used_at=now())
    )
    if used.rowcount != 1:
        raise Refused("confirmation_used", "That confirmation id was already used. Nothing new was ordered.")

    # 4. Big orders are asked about twice.
    if current.total > settings.high_value_total and not preview.second_ask:
        new_id, expires_at = save_preview(db, user, preview.snapshot, preview.limit, preview.approved_total, True)
        db.commit()
        return PlaceOut(
            status="needs_reconfirmation",
            message=f"Nothing is ordered yet. ₹{current.total} is above ₹{settings.high_value_total}, so ask the user "
            "to confirm the total once more, and stop. Only a yes in their next message allows place_order with this "
            "new id. One given in advance doesn't count.",
            confirmation_id=new_id, expires_at=expires_at,
        )  # fmt: skip

    # 5. Create the order and empty the cart, in the same transaction as step 3.
    order = Order(
        id="ORD-" + secrets.token_hex(5).upper(), user_id=user.id, restaurant_id=current.restaurant_id,
        restaurant_name=current.restaurant_name, address=user.address, total=current.total,
        eta_minutes=current.eta_minutes, placed_at=now(),
        items=[OrderItem(dish_id=i.dish_id, name=i.name, price=i.price, quantity=i.quantity) for i in current.items],
    )  # fmt: skip
    db.add(order)
    if group_code:
        db.flush()  # the group points at the order, so the order must exist first
        groups.mark_placed(db, group_code, order.id)
    else:
        empty_cart(cart)
        db.execute(
            update(OrderPreview)
            .where(OrderPreview.user_id == user.id, OrderPreview.used_at.is_(None))
            .values(used_at=now())
        )
    db.commit()
    return PlaceOut(status="placed", message=f"Order {order.id} is placed.", order_id=order.id, order=order_out(order))


# ---------- tracking ----------


def all_steps(order: Order) -> list[StatusEvent]:
    """The simulator. Status comes from the clock, not a background job, so a restart can't lose it."""
    steps = {
        "PLACED": 0,
        "ACCEPTED": settings.accepted_after,
        "PREPARING": settings.preparing_after,
        "OUT_FOR_DELIVERY": settings.out_for_delivery_after,
        "DELIVERED": settings.delivered_after,
    }
    return [StatusEvent(status=s, at=order.placed_at + timedelta(seconds=sec)) for s, sec in steps.items()]


def history(order: Order) -> list[StatusEvent]:
    until = order.cancelled_at or now()
    events = [e for e in all_steps(order) if e.at <= until]
    if order.cancelled_at:
        events.append(StatusEvent(status="CANCELLED", at=order.cancelled_at))
    return events


def order_out(order: Order) -> OrderOut:
    events = history(order)
    status = events[-1].status
    items = [
        CartLine(dish_id=i.dish_id, name=i.name, price=i.price, quantity=i.quantity, line_total=i.price * i.quantity)
        for i in order.items
    ]
    return OrderOut(
        order_id=order.id, status=status, restaurant_name=order.restaurant_name, items=items, total=order.total,
        delivery_address=order.address, eta_minutes=order.eta_minutes, placed_at=order.placed_at, history=events,
        can_cancel=status in ("PLACED", "ACCEPTED"), group_code=order.group.code if order.group else None,
    )  # fmt: skip


def find_order(db: Session, user: User, order_id: str, lock: bool = False) -> Order:
    """Someone else's order looks exactly like one that does not exist."""
    query = select(Order).where(Order.id == order_id.strip().upper(), Order.user_id == user.id)
    order = db.scalar(query.with_for_update() if lock else query)
    if order is None:
        raise Refused("not_found", "You have no order with that id.", 404)
    return order


def cancel_order(db: Session, user: User, order_id: str) -> OrderOut:
    order = find_order(db, user, order_id, lock=True)
    current = order_out(order)
    if not current.can_cancel:
        raise Refused("too_late_to_cancel", f"This order is {current.status} and can no longer be cancelled.")
    order.cancelled_at = now()
    db.commit()
    return order_out(order)


def list_orders(db: Session, user: User, limit: int = 20) -> list[OrderOut]:
    query = select(Order).where(Order.user_id == user.id).order_by(Order.placed_at.desc()).limit(limit)
    rows = db.scalars(query.options(selectinload(Order.items), selectinload(Order.group)))
    return [order_out(o) for o in rows]
