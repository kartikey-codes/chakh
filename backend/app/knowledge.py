"""What Chakh knows about food: one graph of sourced facts, used by the guardrails, search and suggestions.

    kaju -means_allergen-> tree_nut          an allergy said in someone's own words
    Bhel Puri -often_has-> papdi             a doubt about a missing label...
    papdi -usually_contains-> gluten         ...and what it leads to
    Rogan Josh -is_a-> curry                 what a request like "curry" can find
    nashta -refers_to-> breakfast            the many words for one idea

Facts live in the `facts` table, so they can be added or corrected without touching code. Facts about the dishes sold
come from the dataset, and data/knowledge.csv holds the rest of the starting set.

Trust is not symmetric. A fact that makes us more careful counts as soon as it is proposed. Any other fact counts only
once a person has approved it. So a wrong guess can hide a dish for a while, but it can never clear one.
"""

import csv
import json
import re
from collections import Counter, defaultdict
from collections.abc import Iterable
from functools import cached_property
from pathlib import Path
from typing import NamedTuple

import networkx as nx
from sqlalchemy import select
from sqlalchemy.orm import Session

DATA = Path(__file__).parent.parent / "data"
CAREFUL = {"means_allergen", "often_has", "usually_contains"}  # these can only block a dish, never clear one
ABOUT_DISHES = {"cuisine", "diet", "spice", "contains_allergen", "made_with", "is_a", "eaten_at"}
FINDABLE = {"is_a", "made_with", "eaten_at", "spice"}  # what a search word can match; labels stay with the guardrails
SAID = {"is_a": "is", "made_with": "is made with", "eaten_at": "is eaten as", "spice": "is"}


class Triple(NamedTuple):
    subject: str
    predicate: str
    object: str
    source: str = ""


class Doubt(NamedTuple):
    allergen: str
    because: str
    source: str


def base_name(name: str) -> str:
    """'Paneer Biryani (Large)' and 'Paneer Biryani' are one kind of dish."""
    return re.sub(r" \((Large|Regular|Combo|Special)\)$", "", name)


class Knowledge:
    """One unchanging view of the facts. When a fact changes, a new one replaces it."""

    def __init__(self, triples: Iterable[Triple]):
        self.triples = list(triples)
        self.links: dict[str, dict[str, list[Triple]]] = defaultdict(lambda: defaultdict(list))
        for t in self.triples:
            self.links[t.predicate][t.subject].append(t)

    def objects(self, subject: str, predicate: str) -> list[str]:
        return [t.object for t in self.links[predicate].get(subject, [])]

    # ---------- for the guardrails ----------

    @cached_property
    def allergen_words(self) -> dict[str, set[str]]:
        """Words people use for an allergen. A vague word blocks everything it could mean."""
        return {word: {t.object for t in found} for word, found in self.links["means_allergen"].items()}

    @cached_property
    def labelled_allergens(self) -> set[str]:
        """The allergens restaurants actually label. For any other, a dish's name is all we have."""
        return {t.object for t in self.triples if t.predicate == "contains_allergen"}

    @cached_property
    def said_as_taste(self) -> set[str]:
        """'No paneer' is usually a taste, so on its own it must not block all dairy."""
        return set(self.links["often_said_as"])

    def doubts(self, name: str, labelled: list[str]) -> list[Doubt]:
        """Allergens this dish may well contain although its label doesn't list them, by following two links."""
        return [
            Doubt(allergen.object, f"it often has {item}, which usually contains {allergen.object}", allergen.source)
            for item in self.objects(base_name(name), "often_has")
            for allergen in self.links["usually_contains"].get(item, [])
            if allergen.object not in labelled
        ]

    # ---------- for search and suggestions ----------

    @cached_property
    def graph(self) -> nx.Graph:
        """Dishes on one side, facts such as ('made_with', 'paneer') on the other."""
        graph = nx.Graph()
        for t in self.triples:
            if t.predicate in ABOUT_DISHES:
                graph.add_node(t.subject, dish=True)
                graph.add_edge(t.subject, (t.predicate, t.object))
        return graph

    @cached_property
    def ideas(self) -> dict[str, dict[str, str]]:
        """{'curry': {'Rogan Josh': 'is curry'}}: which kinds of dish a word can mean, and why."""
        found: dict[str, dict[str, str]] = defaultdict(dict)
        for t in self.triples:
            if t.predicate in FINDABLE:
                for word in t.object.split("_"):
                    found[word].setdefault(t.subject, f"{SAID[t.predicate]} {t.object.replace('_', ' ')}")
        return found

    def kinds_for(self, word: str) -> dict[str, str]:
        """Follows 'nashta' -refers_to-> 'breakfast' <-eaten_at- 'Idli Sambar'."""
        kinds = dict(self.ideas.get(word, {}))
        for idea in self.objects(word, "refers_to"):
            kinds |= self.ideas.get(idea, {})
        return kinds


# ---------- where the facts come from ----------


def starting_facts() -> list[Triple]:
    """The dataset's own facts about each kind of dish, then data/knowledge.csv."""
    cuisine = {r["id"]: r["cuisine"] for r in json.loads((DATA / "restaurants.json").read_text(encoding="utf-8"))}
    kinds = defaultdict(list)
    for dish in json.loads((DATA / "dishes.json").read_text(encoding="utf-8")):
        kinds[base_name(dish["name"])].append(dish)
    facts = []
    for name, dishes in sorted(kinds.items()):
        level = sum(d["spice_level"] for d in dishes) / len(dishes)
        facts += [Triple(name, "cuisine", c, "dataset") for c in sorted({cuisine[d["restaurant_id"]] for d in dishes})]
        facts += [Triple(name, "diet", dishes[0]["veg_type"], "dataset")]
        facts += [Triple(name, "spice", "mild" if level < 1.5 else "medium" if level < 3 else "hot", "dataset")]
        facts += [Triple(name, "contains_allergen", a, "dataset") for a in dishes[0]["allergens"]]
    with (DATA / "knowledge.csv").open(encoding="utf-8", newline="") as file:
        return facts + [Triple(**row) for row in csv.DictReader(file)]


_current: Knowledge | None = None


def current() -> Knowledge:
    """The facts in use. Until the database has been read, that is the starting set, so there are always guardrails."""
    global _current
    if _current is None:
        _current = Knowledge(starting_facts())
    return _current


def reload(db: Session) -> Knowledge:
    """Read the facts again. Called at startup and after every change to them."""
    global _current
    from .models import Fact  # models doesn't know about this file, but rules.py loads before the database exists

    rows = db.scalars(select(Fact).where(Fact.status != "rejected").order_by(Fact.id))
    _current = Knowledge(
        Triple(f.subject, f.predicate, f.object, f.source)
        for f in rows
        if f.status == "approved" or f.predicate in CAREFUL
    )
    return _current


def count_by_predicate() -> Counter:
    return Counter(t.predicate for t in current().triples)
