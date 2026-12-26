"""Group orders: friends join by link, and every dish is checked for the person who will eat it.

Allergies stay private. Other people learn that a dish can't be shared, never whose allergy it is or what it is.
This file builds the basket. Only ordering.py can turn it into an order, with the same confirmation id as any other.
"""

import secrets
from collections import Counter
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from .accounts import sha256
from .catalog import get_dish, order_problem, travel_minutes
from .config import settings
from .models import Dish, Group, GroupItem, GroupMember, Restaurant, User, now
from .rules import Refused, dish_problem, dish_warning
from .schemas import CartLine, CartOut, GroupLine, GroupMe, GroupOrder, GroupOut, GroupPerson, clean_name

NOT_FOR_ALL = "Not everyone in this group can eat {}, so it can't be shared. It can still be ordered for one person."


@dataclass
class Eater:
    """One person's food rules, at the host's delivery address. Stands in for a User in the catalog checks."""

    diet: str
    allergens: list[str]
    city: str
    lat: float
    lng: float


def eater(group: Group, member: GroupMember) -> Eater:
    host = group.host
    person = host if member.is_host else member  # the host's rules always come from the live profile
    return Eater(person.diet, person.allergens, host.city, host.lat, host.lng)


# ---------- finding a group and who is asking ----------


def load_group(db: Session, code: str, lock: bool = False) -> Group:
    """`lock` makes simultaneous changes to one group wait for each other (Postgres)."""
    query = select(Group).where(Group.code == code.strip())
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    group = db.scalar(query)
    if group is None:
        raise Refused("not_found", "There is no group order with this link.", 404)
    return group


def member_of(group: Group, user: User | None, key: str | None) -> GroupMember | None:
    """The host is known by their login. Friends hold a secret key from when they joined."""
    if user and user.id == group.host_id:
        return next(m for m in group.members if m.is_host)
    key_hash = sha256(key) if key else None
    return next((m for m in group.members if key_hash and m.key_hash == key_hash), None)


def status_of(group: Group) -> str:
    if group.order_id:
        return "placed"
    if group.cancelled_at:
        return "cancelled"
    return "open" if group.expires_at > now() else "expired"


def open_group(db: Session, code: str) -> Group:
    group = load_group(db, code, lock=True)
    if (status := status_of(group)) != "open":
        raise Refused("group_closed", f"This group order is {status}, so it can't be changed.")
    return group


def require_member(group: Group, user: User | None, key: str | None) -> GroupMember:
    member = member_of(group, user, key)
    if member is None:
        raise Refused("not_in_group", "Join this group order first.", 403)
    return member


def require_host(group: Group, user: User) -> None:
    if user.id != group.host_id:
        raise Refused("host_only", "Only the person who started this group order can do that.", 403)


def current_group(db: Session, user: User) -> Group | None:
    """The group order this user is hosting now, if any."""
    return db.scalar(
        select(Group)
        .where(Group.host_id == user.id, Group.order_id.is_(None), Group.cancelled_at.is_(None))
        .where(Group.expires_at > now())
        .order_by(Group.created_at.desc())
        .limit(1)
    )


# ---------- starting, joining and leaving ----------


def start(db: Session, user: User, restaurant_id: str) -> Group:
    restaurant = db.get(Restaurant, restaurant_id.strip().upper())
    if restaurant is None:
        raise Refused("not_found", "There is no restaurant with that id.", 404)
    if group := current_group(db, user):
        if group.restaurant_id == restaurant.id:
            return group
        raise Refused(
            "group_open", f"You already have a group order open at {group.restaurant.name}. Finish or cancel it first."
        )
    if not restaurant.is_open:
        raise Refused("restaurant_closed", f"{restaurant.name} is closed and is not taking orders.")
    if restaurant.city != user.city:
        raise Refused("out_of_area", f"{restaurant.name} is in {restaurant.city} and does not deliver to {user.city}.")
    group = Group(
        code=secrets.token_urlsafe(12), host_id=user.id, restaurant_id=restaurant.id,
        expires_at=now() + timedelta(hours=settings.group_hours),
        members=[GroupMember(name=clean_name(user.name) or "Host", is_host=True, diet=user.diet, allergens=[])],
    )  # fmt: skip
    db.add(group)
    db.commit()
    return group


def join(db: Session, code: str, name: str, diet: str, allergens: list[str]) -> str:
    """Returns the new member's secret key. Only its hash is stored."""
    group = open_group(db, code)
    if len(group.members) >= settings.group_max_people:
        raise Refused("group_full", f"This group already has {settings.group_max_people} people.")
    check_name_is_free(group, name)
    key = secrets.token_urlsafe(24)
    group.members.append(GroupMember(name=name, diet=diet, allergens=allergens, key_hash=sha256(key)))
    db.commit()
    return key


def check_name_is_free(group: Group, name: str, member: GroupMember | None = None) -> None:
    """Two people with one name would make the boxes and the bill ambiguous."""
    if any(m is not member and m.name.casefold() == name.casefold() for m in group.members):
        raise Refused("name_taken", f"Someone here is already called {name}. Add an initial.")


def update_me(group: Group, member: GroupMember, name: str, diet: str, allergens: list[str]) -> None:
    """Dishes already chosen are checked again against the new answers before anything can be ordered."""
    if member.is_host:
        raise Refused("host_uses_profile", "Your own diet and allergies come from your profile. Change them there.")
    check_name_is_free(group, name, member)
    member.name, member.diet, member.allergens, member.ready = name, diet, allergens, False


def remove(group: Group, asking: GroupMember, member_id: int) -> None:
    member = next((m for m in group.members if m.id == member_id), None)
    if member is None:
        raise Refused("not_found", "That person isn't in this group.", 404)
    if not asking.is_host and asking is not member:
        raise Refused("host_only", "Only the person who started this group order can remove someone else.", 403)
    if member.is_host:
        raise Refused("host_stays", "The host can't leave. Cancel the group order instead.")
    group.members.remove(member)


# ---------- choosing dishes ----------


def safe_for_all(group: Group, dish: Dish) -> bool:
    """Stricter than for one person: nobody can accept a doubt for someone else, or be told whose allergy it is."""
    people = [eater(group, m) for m in group.members]
    return not any(dish_problem(dish, e.diet, e.allergens) or dish_warning(dish, e.allergens) for e in people)


def set_item(db: Session, group: Group, member: GroupMember, dish_id: str, quantity: int, shared: bool) -> None:
    """Sets how many of a dish this person wants, for themselves or to share with everyone. Zero removes it."""
    if not 0 <= quantity <= settings.max_quantity:
        raise Refused("bad_quantity", f"Quantity must be between 0 and {settings.max_quantity}.", 422)
    dish = get_dish(db, dish_id)
    if dish.restaurant_id != group.restaurant_id:
        raise Refused("different_restaurant", f"This group is ordering from {group.restaurant.name} only.")
    member.ready = False
    if quantity == 0:
        # The host can clear anyone's shared dish, for example when a late joiner can't eat it.
        for m in group.members if shared and member.is_host else [member]:
            m.items = [i for i in m.items if (i.dish_id, i.shared) != (dish.id, shared)]
        return
    me = eater(group, member)
    if problem := order_problem(dish, me, me.allergens):
        raise Refused(*problem)
    if shared and not safe_for_all(group, dish):
        raise Refused("not_safe_for_all", NOT_FOR_ALL.format(dish.name))
    existing = next((i for i in member.items if (i.dish_id, i.shared) == (dish.id, shared)), None)
    if existing:
        existing.quantity = quantity
    else:
        member.items.append(GroupItem(dish_id=dish.id, dish=dish, quantity=quantity, shared=shared))


# ---------- the bill ----------


def shares(group: Group) -> dict[int, int]:
    """What each person owes, by member id: their own dishes plus an equal part of the shared ones.

    Whole rupees, and always adding up to exactly the total. Leftover rupees go to whoever joined first.
    """
    pot = sum(i.dish.price * i.quantity for m in group.members for i in m.items if i.shared)
    each, left = divmod(pot, len(group.members))
    return {
        m.id: sum(i.dish.price * i.quantity for i in m.items if not i.shared) + each + (n < left)
        for n, m in enumerate(group.members)
    }


def item_problem(group: Group, member: GroupMember, item: GroupItem, viewer: GroupMember | None) -> str | None:
    """Why this can't be ordered. The real reason is only for the person whose rule it breaks."""
    me = eater(group, member)
    if problem := order_problem(item.dish, me, me.allergens):
        is_private = problem[0] == "diet" or problem[0].startswith("allergen:")
        if is_private and viewer is not member:
            return f"{item.dish.name} no longer fits what {member.name} eats. Ask them to change it."
        return problem[1]
    if item.shared and not safe_for_all(group, item.dish):
        return NOT_FOR_ALL.format(item.dish.name)
    return None


def basket(db: Session, host: User, code: str, lock: bool = False) -> tuple[CartOut, dict]:
    """The whole group as one cart, re-checked for every person, and the snapshot that the host agrees to."""
    group = load_group(db, code, lock)
    require_host(group, host)
    if (status := status_of(group)) != "open":
        raise Refused("group_closed", f"This group order is {status}.")
    items = [(m, i) for m in group.members for i in m.items]
    if not items:
        raise Refused("empty_cart", "Nobody has chosen a dish yet.")
    host_member = member_of(group, host, None)
    if problems := dict.fromkeys(p for m, i in items if (p := item_problem(group, m, i, host_member))):
        raise Refused("unsafe_cart", " ".join(problems))

    counts, dishes = Counter(), {}
    for _, i in items:
        counts[i.dish_id] += i.quantity
        dishes[i.dish_id] = i.dish
    lines = [
        CartLine(dish_id=d.id, name=d.name, price=d.price, quantity=counts[d.id], line_total=d.price * counts[d.id])
        for d in sorted(dishes.values(), key=lambda d: d.id)
    ]
    total, owed = sum(line.line_total for line in lines), shares(group)
    cart = CartOut(
        restaurant_id=group.restaurant_id, restaurant_name=group.restaurant.name, items=lines, total=total,
        eta_minutes=max(d.prep_minutes for d in dishes.values()) + travel_minutes(group.restaurant, host),
        avoid_allergens=[], taste_test=[], budget=host.budget,
        notes=["Every dish was checked for the person eating it, and shared dishes for everyone."],
    )  # fmt: skip
    shown = {
        "group": group.code,
        "people": [
            [m.id, m.name, owed[m.id], [[i.dish_id, i.dish.price, i.quantity, i.shared] for i in m.items]]
            for m in group.members
            if m.items or owed[m.id]
        ],
        "items": [[line.dish_id, line.name, line.price, line.quantity] for line in lines],
        "total": total,
        "address": host.address,
    }
    return cart, shown


def mark_placed(db: Session, code: str, order_id: str) -> None:
    """The database lets only one order claim a group, even if the host has two valid previews."""
    claimed = db.execute(
        update(Group)
        .where(Group.code == code, Group.order_id.is_(None), Group.cancelled_at.is_(None))
        .values(order_id=order_id)
    )
    if claimed.rowcount != 1:
        raise Refused("group_closed", "This group order was already placed or cancelled.")


# ---------- what each person sees ----------


def group_out(group: Group, viewer: GroupMember | None, order: GroupOrder | None = None) -> GroupOut:
    """Someone who hasn't joined sees only who is ordering and from where. Nobody sees another person's rules."""
    host = next(m for m in group.members if m.is_host)
    out = GroupOut(
        code=group.code, status=status_of(group), restaurant_id=group.restaurant_id,
        restaurant_name=group.restaurant.name, cuisine=group.restaurant.cuisine, host_name=host.name,
        people=len(group.members), expires_at=group.expires_at,
    )  # fmt: skip
    if viewer is None:
        return out

    owed = shares(group)
    for m in group.members:
        lines = []
        for i in m.items:
            line = GroupLine(
                dish_id=i.dish_id, name=i.dish.name, price=i.dish.price, quantity=i.quantity,
                line_total=i.dish.price * i.quantity, added_by=m.name, mine=m is viewer,
                problem=item_problem(group, m, i, viewer) if out.status == "open" else None,
                warning=dish_warning(i.dish, eater(group, m).allergens) if m is viewer else None,
            )  # fmt: skip
            (out.shared if i.shared else lines).append(line)
        out.members.append(
            GroupPerson(id=m.id, name=m.name, is_host=m.is_host, ready=m.ready, items=lines, owes=owed[m.id])
        )
    me = eater(group, viewer)
    out.total = sum(owed.values())
    out.me = GroupMe(
        id=viewer.id, name=viewer.name, is_host=viewer.is_host, ready=viewer.ready, diet=me.diet,
        allergens=me.allergens, not_for_you=not_for(group, viewer),
    )  # fmt: skip
    out.order = order
    out.order_id = group.order_id if viewer.is_host else None
    return out


def not_for(group: Group, member: GroupMember) -> list[str]:
    """Other people's dishes that this person must not taste. A diet is their choice; an allergen is a danger."""
    me = eater(group, member)
    found = []
    for m in group.members:
        for i in m.items:
            if m is member:
                continue
            if problem := dish_problem(i.dish, "nonveg", me.allergens):
                what = problem[0].split(":")[1].replace("_", " ")
                found.append(f"{m.name}'s {i.dish.name} contains {what}")
            elif warning := dish_warning(i.dish, me.allergens):
                found.append(f"{m.name}'s {warning}")
    return found
