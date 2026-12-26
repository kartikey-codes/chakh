"""Suggestions from a small knowledge graph: "something like paneer tikka", "my usual", "what goes at this hour?".

The graph is built from data/triplets.jsonl. It only proposes and ranks. Every suggestion then passes the same exact
diet, allergen, closed and price checks as search, because a graph can miss a link and an allergy can't wait.
"""

import re
from collections import Counter
from datetime import datetime
from functools import cache
from zoneinfo import ZoneInfo

import networkx as nx
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from .catalog import dish_out, get_dish, words
from .evidence import base_name, facts
from .models import Dish, Order, OrderItem, Restaurant, User
from .rules import Refused, untracked_warning
from .schemas import Suggestion, Suggestions

# How much sharing each kind of fact says about two dishes being alike.
WEIGHTS = {"made_with": 3.0, "is_a": 2.5, "cuisine": 1.5, "spice": 1.0, "eaten_at": 0.5}
ABOUT_INGREDIENTS = {"often_has", "usually_contains", "source"}  # doubts about labels, used by evidence.py


@cache
def load_graph() -> nx.Graph:
    """Dishes on one side, facts such as ('made_with', 'paneer') on the other."""
    graph = nx.Graph()
    for subject, predicate, value in facts():
        if predicate in ABOUT_INGREDIENTS:
            continue
        graph.add_node(subject, dish=True)
        graph.add_edge(subject, (predicate, value))
    return graph


def similar(name: str) -> dict[str, tuple[float, list[str]]]:
    """Other kinds of dish that share facts with this one: {name: (score, shared facts)}."""
    graph, found = load_graph(), {}
    for fact in graph[name]:
        predicate, value = fact
        if predicate not in WEIGHTS:
            continue
        # A fact shared by few dishes, such as "is a dosa", says more than a common one.
        worth = WEIGHTS[predicate] / graph.degree(fact)
        for other in graph[fact]:
            if other != name:
                score, why = found.get(other, (0.0, []))
                found[other] = (score + worth, [*why, value.replace("_", " ")])
    return found


def meal_now() -> str:
    hour = datetime.now(ZoneInfo("Asia/Kolkata")).hour
    return "breakfast" if 5 <= hour < 11 else "lunch" if hour < 16 else "snack" if hour < 19 else "dinner"


def find_kind(text: str) -> str:
    """'paneer biryanis' -> 'Paneer Biryani'. Prefers the kind that matches most words."""
    wanted = set(words(text))
    kinds = [n for n, d in load_graph().nodes(data=True) if d.get("dish")]
    best = max(kinds, key=lambda k: (len(wanted & set(words(k))), -len(words(k))))
    if not wanted & set(words(best)):
        raise Refused("unknown_dish", f"No dish here is like '{text}'. Use search_restaurants instead.", 404)
    return best


def past_kinds(db: Session, user: User) -> Counter:
    rows = db.execute(
        select(OrderItem.name, OrderItem.quantity)
        .join(Order)
        # Friends' dishes in a group order say nothing about what this user likes.
        .where(Order.user_id == user.id, Order.cancelled_at.is_(None), ~Order.group.has())
    )
    counts = Counter()
    for name, quantity in rows:
        counts[base_name(name)] += quantity
    return counts


def rank_kinds(db: Session, user: User, like: str | None) -> tuple[str, dict[str, tuple[float, str]]]:
    """What to suggest and why: {kind: (score, reason)}, best first by score."""
    if like:
        kind = find_kind(get_dish(db, like).name if re.fullmatch(r"[Dd]\d{4}", like.strip()) else like)
        return f"like {kind}", {
            k: (s, f"also {', '.join(dict.fromkeys(w.lower() for w in why[:4]))}")
            for k, (s, why) in similar(kind).items()
        }

    if past := past_kinds(db, user):
        ranked = {k: (10.0 + n, f"you ordered it {n} time{'s' if n > 1 else ''}") for k, n in past.items()}
        for kind, n in past.items():
            for other, (score, _) in similar(kind).items():
                if other not in past and score * n > ranked.get(other, (0, ""))[0]:
                    ranked[other] = (score * n, f"similar to {kind}, which you ordered")
        return "from past orders", ranked

    meal = meal_now()
    graph = load_graph()
    return f"popular for {meal}", {k: (1.0, f"good for {meal}") for k in graph[("eaten_at", meal)]}


def suggest(
    db: Session, user: User, avoid: list[str], like: str | None = None, max_price: int | None = None,
    max_spice: int | None = None, restaurant_id: str | None = None, limit: int = 5,
) -> Suggestions:  # fmt: skip
    based_on, ranked = rank_kinds(db, user, like)
    query = select(Dish).join(Restaurant).where(Restaurant.city == user.city).options(joinedload(Dish.restaurant))
    if restaurant_id:
        query = query.where(Restaurant.id == restaurant_id.strip().upper())

    best: dict[str, Suggestion] = {}  # one dish of each kind, the best rated
    for dish in db.scalars(query.order_by(Dish.rating.desc(), Dish.price, Dish.id)):
        kind = base_name(dish.name)
        if kind not in ranked or kind in best:
            continue
        if (max_price and dish.price > max_price) or (max_spice is not None and dish.spice_level > max_spice):
            continue
        out = dish_out(dish, user, avoid)
        if out.orderable:
            r = dish.restaurant
            best[kind] = Suggestion(
                **out.model_dump(), restaurant_id=r.id, restaurant_name=r.name, because=ranked[kind][1]
            )
    order = sorted(best, key=lambda k: (-ranked[k][0], -best[k].rating))
    return Suggestions(based_on=based_on, dishes=[best[k] for k in order[:limit]], notes=untracked_warning(avoid))
