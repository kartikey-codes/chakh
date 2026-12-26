"""The guardrails. Functions with no AI, called by every path to an order.

What counts as an allergen, a doubt or a word for one is not written here. It comes from the graph in knowledge.py.

A model can be talked out of a rule in its prompt. It cannot be talked out of these.
"""

import re
from functools import lru_cache

from . import knowledge
from .knowledge import Knowledge
from .models import Dish

DIETS = ("veg", "jain", "eggetarian", "nonveg")
DIET_ALIASES = {"vegetarian": "veg", "pureveg": "veg", "nonvegetarian": "nonveg", "egg": "eggetarian"}


class Refused(Exception):
    """An action the rules do not allow. `code` is for programs, `message` is for people."""

    def __init__(self, code: str, message: str, http_status: int = 409):
        super().__init__(message)
        self.code, self.message, self.http_status = code, message, http_status


def normalise_diet(diet: str) -> str:
    key = re.sub(r"[-_\s]", "", diet.strip().lower())
    key = DIET_ALIASES.get(key, key)
    if key not in DIETS:
        raise ValueError(f"diet must be one of {', '.join(DIETS)}")
    return key


def normalise_allergens(words: list[str]) -> list[str]:
    """['Milk', 'nuts'] -> ['dairy', 'peanut', 'tree_nut']. Unknown words are kept, never dropped."""
    found: set[str] = set()
    known = knowledge.current().allergen_words
    for word in words:
        key = re.sub(r"[\s_-]+", " ", word.strip().lower())
        if not key or key in ("none", "nil", "no"):
            continue
        singular = key[:-1] if key.endswith("s") and not key.endswith("ss") else key
        inside = [a for w, a in known.items() if re.search(rf"\b{re.escape(w)}(?:s|es)?\b", key)]
        found |= known.get(key) or known.get(singular) or set().union(*inside) or {singular}
    return sorted(found)


def dish_problem(dish: Dish, diet: str, avoid: list[str]) -> tuple[str, str] | None:
    """Why this person must not be sold this dish, as (code, message), or None if it is fine."""
    facts = knowledge.current()
    for allergen in avoid:
        # Tags cover tracked allergens. For others, such as fish, the dish name is all we have.
        if allergen in dish.allergens or (
            allergen not in facts.labelled_allergens and re.search(rf"\b{re.escape(allergen)}", dish.name.lower())
        ):
            return f"allergen:{allergen}", f"{dish.name} contains {allergen.replace('_', ' ')}, which must be avoided."
    if diet in ("veg", "jain") and dish.veg_type != "veg":
        return "diet", f"{dish.name} is {dish.veg_type}, which does not fit a {diet} diet."
    if diet == "jain" and not dish.jain_friendly:
        return "diet", f"{dish.name} is not marked Jain-friendly."
    if diet == "eggetarian" and dish.veg_type == "nonveg":
        return "diet", f"{dish.name} is nonveg, which does not fit an eggetarian diet."
    return None


def dish_warning(dish: Dish, avoid: list[str]) -> str | None:
    """What this person must be told before choosing a dish whose label may leave out something they avoid.

    It is their decision, so this doesn't stop the order. A labelled allergen does: see dish_problem.
    """
    because = {d.allergen: d.because for d in knowledge.current().doubts(dish.name, dish.allergens)}
    found = [f"{a.replace('_', ' ')}: {because[a]}" for a in avoid if a in because]
    if not found:
        return None
    return (
        f"{dish.name} may contain {'; and '.join(found)}. The label doesn't say, and the restaurant hasn't confirmed."
    )


def taste_test(names_and_labels: list[tuple[str, list[str]]], avoid: list[str]) -> list[dict]:
    """What the checks found for each allergen this person avoids, in words that claim no more than we know."""
    found, facts = [], knowledge.current()
    for allergen in avoid:
        word = allergen.replace("_", " ")
        labelled = [n for n, labels in names_and_labels if allergen in labels]
        unsure = [n for n, labels in names_and_labels if allergen in {d.allergen for d in facts.doubts(n, labels)}]
        if labelled:
            result, note = "labelled", f"{', '.join(labelled)} is labelled with {word}"
        elif unsure:
            result, note = "unconfirmed", f"{', '.join(unsure)} may contain {word}; the label doesn't say"
        elif allergen not in facts.labelled_allergens:
            result, note = "no_label_exists", f"restaurants don't label {word}, so only dish names were checked"
        else:
            result, note = "not_listed", f"no label lists {word}, and we know of no reason to doubt it"
        found.append({"allergen": allergen, "result": result, "note": note})
    return found


def untracked_warning(avoid: list[str]) -> list[str]:
    """Be honest about allergens the restaurants don't label."""
    unknown = [a for a in avoid if a not in knowledge.current().labelled_allergens]
    if not unknown:
        return []
    return [
        f"Restaurants do not label {', '.join(unknown)}. Only dishes with it in the name are blocked, "
        "so please check with the restaurant."
    ]


# ---------- limits said in chat ----------


def _any_of(names: set[str]) -> str:
    """Matches a list such as 'nuts, eggs or milk', but not the 'egg' in 'no dairy, egg biryani please'."""
    longest_first = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
    dish = r"(?:chikki|biryani|fried|fry|curry|masala|tikka|butter|salad|roll|omelette|bhurji)"
    word = rf"\b(?:{longest_first})s?\b(?!\s+{dish}\b)"
    return rf"{word}(?:\s*(?:,|/|&|\band\b|\bor\b|\bnor\b|\baur\b|\bya\b)+\s*(?:(?:and|or|any|no)\s+)*{word})*"


_ALLERGY_TO = r"(?<!not )(?<!n't )(?<!no )\b(?:allergic|allerg(?:y|ies)|intoleran(?:t|ce))\s+(?:to|of|hai)"
# Other foods named first: "no onion, garlic or peanuts". But "no rush, eggs please" is not about eggs.
_OTHERS = (
    r"(?:(?!(?:rush|hurry|problem|worries|issue|thanks?|need|idea|preference)\b)\w+"
    r"(?:\s*[,&]\s*|\s+(?:and|or|aur|ya)\s+)){0,4}"
)


@lru_cache(maxsize=2)
def _avoiding(facts: Knowledge) -> tuple[re.Pattern, list[re.Pattern]]:
    """Patterns for "no nuts", "bina doodh", "allergic to paneer", built from the allergen words we know now."""
    words = set(facts.allergen_words)
    allergen, food = _any_of(words - facts.said_as_taste), _any_of(words)
    each_word = re.compile(rf"\b(?:{'|'.join(sorted(map(re.escape, words), key=len, reverse=True))})s?\b")
    return each_word, [
        re.compile(
            rf"\b(?:no|non|without|avoid|avoiding|skip|bina)[\s-]+(?:(?:any|the|all)\s+)?({_OTHERS}{allergen})(?!\s+allerg)"
        ),
        re.compile(
            rf"(?:n't|\bnot|\bnever|\bcannot)\s+(?:eat|have|want|add|put|include|use)\s+(?:any\s+)?({_OTHERS}{allergen})"
        ),
        re.compile(rf"({allergen})(?:[\s-]+free\b|\s+(?:ke\s+bina|mat)\b|\s+nahin?\b(?!\s+(?:hai|mil)))"),
        re.compile(rf"{_ALLERGY_TO}\s+(?:any\s+)?({_OTHERS}{food})"),
        re.compile(rf"(?<!no )({food})\s+(?:se\s+)?(?:allerg|intoleran)"),
    ]


_AMOUNT = r"(?:₹|rs\.?|inr|rupees)?\s*(?<![\d,])(\d{1,7}(?:,\d{2,3}){0,3})(?!,?\d)"
_NOT_MONEY = r"(?!\s*-?\s*(?:min|hour|hr|km|kilomet|cal|kcal|gram|g\b|people|person|piece|item|star|%))"
MONEY_LIMITS = re.compile(
    rf"\b(?:under|below|within|less than|(?:not|no) more than|at most|up ?to|max(?:imum)?(?: of)?|budget(?: is| of)?)"
    rf"\s*:?\s*{_AMOUNT}{_NOT_MONEY}"
    rf"|{_AMOUNT}\s*(?:₹|rs\.?|rupees|rupaye)?\s*(?:ke andar|se kam|tak)\b"
)


def allergens_said(text: str) -> list[str]:
    """Allergens a chat message asks to avoid: 'no nuts, I'm allergic' -> ['peanut', 'tree_nut']."""
    text = text.lower().replace("’", "'")
    each_word, patterns = _avoiding(knowledge.current())
    found = [part for pattern in patterns for match in pattern.findall(text) for part in each_word.findall(match)]
    if "eggless" in text:
        found.append("egg")
    return normalise_allergens(found)


# Every word that may surround a food in a plain request for it. Any other word ("hates", "without", "allergic") means
# the message isn't one, so a real allergy is never thrown away here.
_REQUEST = (
    r"(?:no (?=i |we |give |get |show ))?(?:(?:ok|okay|then|thne|thn|now|but|please|pls|hi|genie) )*"
    r"(?:(?:i|we) (?:really )?(?:want|need|would like)|give (?:me|us)|get (?:me|us)|show (?:me|us)|"
    r"order(?: (?:me|us))?|something|anything)"
    r"(?: (?:to|eat|have|order|something|anything|some|a|an|the|dish|dishes|food|with|in it|and|please|pls))*"
)


def allergens_asked_for(text: str) -> list[str]:
    """Allergens a message plainly asks to eat: 'no, I need something with peanuts' -> ['peanut']."""
    words = " ".join(re.sub(r"[^\w\s]", " ", text.lower()).split())
    foods = "|".join(sorted(map(re.escape, knowledge.current().allergen_words), key=len, reverse=True))
    asked = re.fullmatch(rf"{_REQUEST} ({foods})s?(?: (?:in it|please|pls|now))*", words)
    return normalise_allergens([asked[1]]) if asked else []


def limit_said(text: str) -> int | None:
    """The spending limit in a chat message: 'dosa under ₹300' -> 300. The last one wins."""
    amounts = [int((a or b).replace(",", "")) for a, b in MONEY_LIMITS.findall(text.lower())]
    amounts = [a for a in amounts if a >= 20]  # "max 2" is a quantity
    return amounts[-1] if amounts else None


def spending_limit(budget: int | None, max_total: int | None) -> int | None:
    """The tighter of the profile budget and a limit given for this order."""
    limits = [x for x in (budget, max_total) if x is not None]
    return min(limits) if limits else None
