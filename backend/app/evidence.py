"""What we know about a dish beyond its label, and how we know it.

A missing label is not a promise. These facts can raise a doubt about a dish, never settle one: a doubt keeps the dish
from people who avoid that allergen, and says why. Nothing here can remove a label or call a dish free of something.
"""

import json
import re
from collections import defaultdict
from functools import cache
from pathlib import Path
from typing import NamedTuple

TRIPLETS = Path(__file__).parent.parent / "data" / "triplets.jsonl"


class Doubt(NamedTuple):
    allergen: str
    because: str
    source: str


def base_name(name: str) -> str:
    """'Paneer Biryani (Large)' and 'Paneer Biryani' are one kind of dish."""
    return re.sub(r" \((Large|Regular|Combo|Special)\)$", "", name)


@cache
def facts() -> list[tuple[str, str, str]]:
    lines = TRIPLETS.read_text(encoding="utf-8").splitlines()
    return [(t["s"], t["p"], t["o"]) for t in map(json.loads, lines)]


@cache
def doubts_by_kind() -> dict[str, list[Doubt]]:
    """Follows two links: dish -often_has-> ingredient -usually_contains-> allergen, with the ingredient's source."""
    links = defaultdict(lambda: defaultdict(list))
    for subject, predicate, value in facts():
        links[predicate][subject].append(value)
    return {
        kind: [
            Doubt(allergen, f"it often has {item}, which usually contains {allergen}", links["source"][item][0])
            for item in items
            for allergen in links["usually_contains"][item]
        ]
        for kind, items in links["often_has"].items()
    }


def doubts(name: str, labelled: list[str]) -> list[Doubt]:
    """Allergens this dish may well contain although the restaurant's label does not list them."""
    return [d for d in doubts_by_kind().get(base_name(name), []) if d.allergen not in labelled]
