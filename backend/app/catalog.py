"""Search, menus and delivery time."""

import math
import re
from collections import Counter

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from . import knowledge
from .config import settings
from .knowledge import base_name
from .models import Dish, Restaurant, UnknownWord, User, now
from .rules import Refused, dish_problem, dish_warning, untracked_warning
from .schemas import DishOut, Menu, RestaurantMatch, RestaurantOut, SearchResult

FILLER = set("a an and the some of with for me food dish meal restaurant order please".split())


def distance_km(a_lat: float, a_lng: float, b_lat: float, b_lng: float) -> float:
    """Straight-line (haversine) distance."""
    p1, p2 = math.radians(a_lat), math.radians(b_lat)
    dp, dl = p2 - p1, math.radians(b_lng - a_lng)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(h))


def travel_minutes(restaurant: Restaurant, user: User) -> int:
    km = distance_km(restaurant.lat, restaurant.lng, user.lat, user.lng) * settings.road_factor
    return math.ceil(km / settings.speed_kmph * 60)


def restaurant_out(r: Restaurant, user: User) -> dict:
    """The only restaurant fields that leave the server. The raw description is deliberately absent."""
    return RestaurantOut(
        restaurant_id=r.id, name=r.name, city=r.city, cuisine=r.cuisine, rating=r.rating,
        price_band=r.price_band, open_hours=r.open_hours, is_open=r.is_open,
        distance_km=round(distance_km(r.lat, r.lng, user.lat, user.lng), 1),
    ).model_dump()  # fmt: skip


def order_problem(dish: Dish, user: User, avoid: list[str]) -> tuple[str, str] | None:
    """Every reason a dish can't be ordered: safety first, then closed or out of area."""
    r = dish.restaurant
    if problem := dish_problem(dish, user.diet, avoid):
        return problem
    if not r.is_open:
        return "restaurant_closed", f"{r.name} is closed and is not taking orders."
    if r.city != user.city:
        return "out_of_area", f"{r.name} is in {r.city} and does not deliver to {user.city}."
    return None


def dish_out(dish: Dish, user: User, avoid: list[str], because: str | None = None) -> DishOut:
    facts = knowledge.current()
    problem = order_problem(dish, user, avoid)
    in_area = dish.restaurant.city == user.city
    return DishOut(
        dish_id=dish.id, name=dish.name, price=dish.price, veg_type=dish.veg_type,
        jain_friendly=dish.jain_friendly, spice_level=dish.spice_level, allergens=dish.allergens,
        unconfirmed=[f"{d.allergen}: {d.because}" for d in facts.doubts(dish.name, dish.allergens)],
        warning=dish_warning(dish, avoid), rating=dish.rating,
        eta_minutes=dish.prep_minutes + travel_minutes(dish.restaurant, user) if in_area else None,
        orderable=problem is None, not_orderable_reason=problem[1] if problem else None, matched_because=because,
    )  # fmt: skip


def words(text: str) -> list[str]:
    """Lower-case words without plural s, so 'paneer biryanis' finds 'Paneer Biryani'."""
    found = re.findall(r"[a-z0-9]+", text.lower())
    return [w[:-1] if len(w) > 3 and w.endswith("s") else w for w in found if w not in FILLER]


def match(query: list[str], dish: Dish) -> str | None:
    """Why this dish answers the query, or None. "" means every word is in its name, restaurant or cuisine.

    Any other word is looked up in the graph, so "curry" finds Rogan Josh and "nashta" finds Idli Sambar.
    """
    r, reasons = dish.restaurant, []
    have = set(words(f"{dish.name} {r.name} {r.cuisine}"))
    if dish.jain_friendly:
        have.add("jain")
    if dish.veg_type == "veg":
        have |= {"veg", "vegetarian", "shakahari"}
    for word in query:
        if word not in have:
            reason = knowledge.current().kinds_for(word).get(base_name(dish.name))
            if reason is None:
                return None
            reasons.append(reason)
    return " and ".join(dict.fromkeys(reasons))


def filter_dishes(
    dishes: list[Dish], query: str | None, veg_only: bool, max_price: int | None,
    min_spice: int | None, max_spice: int | None,
) -> dict[Dish, str]:  # fmt: skip
    """The dishes that fit, each with why the graph found it. The reason is empty if the name says it already."""
    wanted = words(query or "")
    return {
        d: why
        for d in dishes
        if (why := match(wanted, d)) is not None
        and (not veg_only or d.veg_type == "veg")
        and (max_price is None or d.price <= max_price)
        and (min_spice is None or d.spice_level >= min_spice)
        and (max_spice is None or d.spice_level <= max_spice)
    }


def search(
    db: Session, user: User, avoid: list[str], *, query: str | None = None, cuisine: str | None = None,
    veg_only: bool = False, max_price: int | None = None, min_rating: float | None = None,
    max_eta_minutes: int | None = None, min_spice: int | None = None, max_spice: int | None = None,
    sort_by: str = "rating", limit: int = 8,
) -> SearchResult:  # fmt: skip
    """Open restaurants in the user's city with at least one dish that fits the filters and is safe."""
    rows = db.scalars(
        select(Restaurant)
        .where(Restaurant.city == user.city, Restaurant.is_open)
        .options(selectinload(Restaurant.dishes))
    ).all()
    notes, hidden, warned, found = untracked_warning(avoid), Counter(), {}, []

    cuisines = {r.cuisine for r in rows}
    if cuisine:
        wanted = words(cuisine)
        rows = [r for r in rows if set(wanted) <= set(words(r.cuisine))]
        if not rows:
            notes.append(
                f"No open {cuisine} restaurants in {user.city}. Cuisines available: {', '.join(sorted(cuisines))}."
            )

    for r in rows:
        if min_rating is not None and r.rating < min_rating:
            continue
        travel, safe = travel_minutes(r, user), []
        why = filter_dishes(r.dishes, query, veg_only, max_price, min_spice, max_spice)
        for d in why:
            if max_eta_minutes is not None and d.prep_minutes + travel > max_eta_minutes:
                continue
            if problem := dish_problem(d, user.diet, avoid):
                hidden[problem[0]] += 1
            else:
                safe.append(d)
                if warning := dish_warning(d, avoid):
                    warned.setdefault(base_name(d.name), f"Tell the user before adding it: {warning}")
        if safe:
            # Dishes with a warning come last. A dish with the words in its name comes before one the graph found.
            safe.sort(
                key=lambda d: (
                    bool(dish_warning(d, avoid)),
                    bool(why[d]),
                    *((d.price, -d.rating) if sort_by == "price" else (-d.rating, d.price)),
                )
            )
            found.append(
                RestaurantMatch(
                    **restaurant_out(r, user),
                    eta_minutes=travel + min(d.prep_minutes for d in safe),
                    matching_dish_count=len(safe),
                    top_dishes=[dish_out(d, user, avoid, why[d] or None) for d in safe[:4]],
                )
            )

    sort_keys = {
        "rating": lambda m: (-m.rating, m.eta_minutes),
        "price": lambda m: (m.top_dishes[0].price, -m.rating),
        "eta": lambda m: (m.eta_minutes, -m.rating),
    }
    found.sort(
        key=lambda m: (
            m.top_dishes[0].warning is not None, m.top_dishes[0].matched_because is not None, *sort_keys[sort_by](m)
        )
    )  # fmt: skip
    if not found and hidden:
        notes.append("Dishes matched, but none can be offered here. Say why, and offer another dish or cuisine.")
    elif not found:
        remember_unknown_words(db, query, rows)
        if len(set(words(query or ""))) > 1:
            notes.append("No dish fits every word of the search. Try again with only the most important one.")
        notes.append("Nothing matched. Try fewer filters, and tell the user which one you relaxed.")
    notes += list(warned.values())[:3]
    return SearchResult(restaurants=found[:limit], total_restaurants=len(found), hidden_unsafe=hidden, notes=notes)


def remember_unknown_words(db: Session, query: str | None, rows: list[Restaurant]) -> None:
    """A word that means nothing to us is worth learning. knowledge.py says how it becomes a fact."""
    facts = knowledge.current()
    names = {w for r in rows for d in r.dishes for w in words(f"{d.name} {r.name} {r.cuisine}")}
    if db.scalar(select(func.count()).select_from(UnknownWord)) >= 500:
        return  # nobody can fill the database by searching for nonsense
    for word in set(words(query or "")) - names:
        if (
            len(word) < 3
            or word.isdigit()
            or facts.kinds_for(word)
            or word in facts.allergen_words
            or word in ("jain", "veg", "vegetarian")
        ):
            continue
        if row := db.get(UnknownWord, word[:40]):
            row.times, row.last_asked = row.times + 1, now()
        else:
            db.add(UnknownWord(word=word[:40]))
    db.commit()


def get_restaurant(db: Session, restaurant_id: str) -> Restaurant:
    r = db.get(Restaurant, restaurant_id.strip().upper())
    if r is None:
        raise Refused("not_found", "No restaurant has that id. Use search_restaurants to find one.", 404)
    return r


def get_dish(db: Session, dish_id: str) -> Dish:
    dish = db.get(Dish, dish_id.strip().upper())
    if dish is None:
        raise Refused("not_found", "No dish has that id. Use search_restaurants or get_menu to find one.", 404)
    return dish


def menu(
    db: Session, user: User, avoid: list[str], restaurant_id: str, *, query: str | None = None,
    veg_only: bool = False, max_price: int | None = None, min_spice: int | None = None,
    max_spice: int | None = None, orderable_only: bool = False,
) -> Menu:  # fmt: skip
    r = get_restaurant(db, restaurant_id)
    why = filter_dishes(r.dishes, query, veg_only, max_price, min_spice, max_spice)
    dishes = [dish_out(d, user, avoid, reason or None) for d, reason in why.items()]
    if orderable_only:
        dishes = [d for d in dishes if d.orderable]
    return Menu(restaurant=restaurant_out(r, user), dishes=dishes, notes=untracked_warning(avoid))
