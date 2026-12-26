"""The guardrails. Pure functions with no database and no AI, called by every path to an order.

A model can be talked out of a rule in its prompt. It cannot be talked out of these.
"""

import re

from .evidence import doubts
from .models import Dish

DIETS = ("veg", "jain", "eggetarian", "nonveg")
DIET_ALIASES = {"vegetarian": "veg", "pureveg": "veg", "nonvegetarian": "nonveg", "egg": "eggetarian"}

# The allergens the dataset actually tags.
TRACKED_ALLERGENS = {"dairy", "gluten", "soy", "peanut", "tree_nut", "egg", "shellfish"}

# Words people use, mapped to dataset tags. A vague word blocks everything it could mean.
ALLERGEN_WORDS: dict[str, set[str]] = {
    "dairy": {"dairy"}, "milk": {"dairy"}, "lactose": {"dairy"}, "cheese": {"dairy"},
    "paneer": {"dairy"}, "butter": {"dairy"}, "ghee": {"dairy"}, "curd": {"dairy"}, "cream": {"dairy"},
    "gluten": {"gluten"}, "wheat": {"gluten"}, "maida": {"gluten"},
    "soy": {"soy"}, "soya": {"soy"}, "soybean": {"soy"}, "tofu": {"soy"},
    "peanut": {"peanut"}, "groundnut": {"peanut"},
    "nut": {"peanut", "tree_nut"},
    "tree nut": {"tree_nut"}, "cashew": {"tree_nut"}, "almond": {"tree_nut"}, "walnut": {"tree_nut"},
    "pistachio": {"tree_nut"}, "hazelnut": {"tree_nut"},
    "egg": {"egg"},
    "shellfish": {"shellfish"}, "prawn": {"shellfish"}, "shrimp": {"shellfish"}, "crab": {"shellfish"},
    "lobster": {"shellfish"}, "crustacean": {"shellfish"},
    "seafood": {"shellfish", "fish"}, "fish": {"fish"}, "sesame": {"sesame"}, "mustard": {"mustard"},
    # Hinglish
    "doodh": {"dairy"}, "moongfali": {"peanut"}, "mungfali": {"peanut"}, "kaju": {"tree_nut"},
    "badam": {"tree_nut"}, "anda": {"egg"}, "ande": {"egg"}, "jhinga": {"shellfish"}, "machli": {"fish"},
}  # fmt: skip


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
    for word in words:
        key = re.sub(r"[\s_-]+", " ", word.strip().lower())
        if not key or key in ("none", "nil", "no"):
            continue
        singular = key[:-1] if key.endswith("s") and not key.endswith("ss") else key
        found |= ALLERGEN_WORDS.get(key) or ALLERGEN_WORDS.get(singular) or {singular}
    return sorted(found)


def dish_problem(dish: Dish, diet: str, avoid: list[str]) -> tuple[str, str] | None:
    """Why this person must not be sold this dish, as (code, message), or None if it is fine."""
    for allergen in avoid:
        # Tags cover tracked allergens. For others, such as fish, the dish name is all we have.
        if allergen in dish.allergens or (
            allergen not in TRACKED_ALLERGENS and re.search(rf"\b{re.escape(allergen)}", dish.name.lower())
        ):
            return f"allergen:{allergen}", f"{dish.name} contains {allergen.replace('_', ' ')}, which must be avoided."
        for doubt in doubts(dish.name, dish.allergens):
            if doubt.allergen == allergen:
                return f"unconfirmed:{allergen}", (
                    f"{dish.name} is not labelled with {allergen.replace('_', ' ')}, but {doubt.because}. "
                    "The restaurant has not confirmed either way, so it is not offered to someone avoiding it."
                )
    if diet in ("veg", "jain") and dish.veg_type != "veg":
        return "diet", f"{dish.name} is {dish.veg_type}, which does not fit a {diet} diet."
    if diet == "jain" and not dish.jain_friendly:
        return "diet", f"{dish.name} is not marked Jain-friendly."
    if diet == "eggetarian" and dish.veg_type == "nonveg":
        return "diet", f"{dish.name} is nonveg, which does not fit an eggetarian diet."
    return None


def taste_test(names_and_labels: list[tuple[str, list[str]]], avoid: list[str]) -> list[dict]:
    """What the checks found for each allergen this person avoids, in words that claim no more than we know."""
    found = []
    for allergen in avoid:
        word = allergen.replace("_", " ")
        labelled = [n for n, labels in names_and_labels if allergen in labels]
        unsure = [n for n, labels in names_and_labels if allergen in {d.allergen for d in doubts(n, labels)}]
        if labelled:
            result, note = "labelled", f"{', '.join(labelled)} is labelled with {word}"
        elif unsure:
            result, note = "unconfirmed", f"{', '.join(unsure)} may contain {word}; the label doesn't say"
        elif allergen not in TRACKED_ALLERGENS:
            result, note = "no_label_exists", f"restaurants don't label {word}, so only dish names were checked"
        else:
            result, note = "not_listed", f"no label lists {word}, and we know of no reason to doubt it"
        found.append({"allergen": allergen, "result": result, "note": note})
    return found


def untracked_warning(avoid: list[str]) -> list[str]:
    """Be honest about allergens the restaurants don't label."""
    unknown = [a for a in avoid if a not in TRACKED_ALLERGENS]
    if not unknown:
        return []
    return [
        f"Restaurants do not label {', '.join(unknown)}. Only dishes with it in the name are blocked, "
        "so please check with the restaurant."
    ]


# ---------- limits said in chat ----------

# "No paneer" is usually a taste, so on its own it must not block all dairy. "Allergic to paneer" must.
FOODS_NOT_ALLERGENS = {"cheese", "paneer", "butter", "ghee", "curd", "cream", "tofu"}


def _any_of(names: set[str]) -> str:
    """Matches a list such as 'nuts, eggs or milk', but not the 'egg' in 'no dairy, egg biryani please'."""
    longest_first = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
    dish = r"(?:chikki|biryani|fried|fry|curry|masala|tikka|butter|salad|roll|omelette|bhurji)"
    word = rf"\b(?:{longest_first})s?\b(?!\s+{dish}\b)"
    return rf"{word}(?:\s*(?:,|/|&|\band\b|\bor\b|\bnor\b|\baur\b|\bya\b)+\s*(?:(?:and|or|any|no)\s+)*{word})*"


_ALLERGEN = _any_of(set(ALLERGEN_WORDS) - FOODS_NOT_ALLERGENS)
_FOOD = _any_of(set(ALLERGEN_WORDS))
_FOOD_WORD = re.compile(
    rf"\b(?:{'|'.join(sorted(ALLERGEN_WORDS, key=len, reverse=True))})s?\b"
)  # each word of a matched list
_ALLERGY_TO = r"(?<!not )(?<!n't )(?<!no )\b(?:allergic|allerg(?:y|ies)|intoleran(?:t|ce))\s+(?:to|of|hai)"
# Other foods named first: "no onion, garlic or peanuts". But "no rush, eggs please" is not about eggs.
_OTHERS = (
    r"(?:(?!(?:rush|hurry|problem|worries|issue|thanks?|need|idea|preference)\b)\w+"
    r"(?:\s*[,&]\s*|\s+(?:and|or|aur|ya)\s+)){0,4}"
)
AVOIDING = [
    re.compile(pattern)
    for pattern in (
        rf"\b(?:no|non|without|avoid|avoiding|skip|bina)[\s-]+(?:(?:any|the|all)\s+)?({_OTHERS}{_ALLERGEN})(?!\s+allerg)",
        rf"(?:n't|\bnot|\bnever|\bcannot)\s+(?:eat|have|want|add|put|include|use)\s+(?:any\s+)?({_OTHERS}{_ALLERGEN})",
        rf"({_ALLERGEN})(?:[\s-]+free\b|\s+(?:ke\s+bina|mat)\b|\s+nahin?\b(?!\s+(?:hai|mil)))",
        rf"{_ALLERGY_TO}\s+(?:any\s+)?({_OTHERS}{_FOOD})",
        rf"(?<!no )({_FOOD})\s+(?:se\s+)?(?:allerg|intoleran)",
    )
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
    found = [part for pattern in AVOIDING for match in pattern.findall(text) for part in re.findall(_FOOD_WORD, match)]
    if "eggless" in text:
        found.append("egg")
    return normalise_allergens(found)


def limit_said(text: str) -> int | None:
    """The spending limit in a chat message: 'dosa under ₹300' -> 300. The last one wins."""
    amounts = [int((a or b).replace(",", "")) for a, b in MONEY_LIMITS.findall(text.lower())]
    amounts = [a for a in amounts if a >= 20]  # "max 2" is a quantity
    return amounts[-1] if amounts else None


def spending_limit(budget: int | None, max_total: int | None) -> int | None:
    """The tighter of the profile budget and a limit given for this order."""
    limits = [x for x in (budget, max_total) if x is not None]
    return min(limits) if limits else None
