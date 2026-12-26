import json
import time
from pathlib import Path

import pytest

from app.knowledge import base_name, current
from app.models import Dish
from app.rules import (
    allergens_asked_for,
    allergens_said,
    dish_problem,
    dish_warning,
    limit_said,
    normalise_allergens,
    normalise_diet,
    spending_limit,
    taste_test,
)

UNSURE_ABOUT_GLUTEN = {"Bhel Puri", "Chilli Paneer", "Schezwan Fried Rice", "Kung Pao Chicken", "Egg Fried Rice"}
DISHES = [
    Dish(**d) for d in json.loads((Path(__file__).parent.parent / "data/dishes.json").read_text(encoding="utf-8"))
]


@pytest.mark.parametrize(
    "words, expected",
    [
        (["Milk"], ["dairy"]),
        (["nuts"], ["peanut", "tree_nut"]),
        (["tree-nuts", "Tree_Nut"], ["tree_nut"]),
        (["prawns", "eggs"], ["egg", "shellfish"]),
        (["seafood"], ["fish", "shellfish"]),
        (["mustard"], ["mustard"]),  # unknown words are kept
        (["none", ""], []),
        (["peanut allergy", "lactose intolerant"], ["dairy", "peanut"]),
        (["celiac"], ["gluten"]),
    ],
)
def test_allergen_words(words, expected):
    assert normalise_allergens(words) == expected


@pytest.mark.parametrize("word, expected", [("Non-Veg", "nonveg"), ("Vegetarian", "veg"), ("pure veg", "veg")])
def test_diet_words(word, expected):
    assert normalise_diet(word) == expected


def test_unknown_diet_is_an_error():
    with pytest.raises(ValueError):
        normalise_diet("keto")


def test_every_dish_against_every_diet_and_allergen():
    allowed = {"veg": {"veg"}, "jain": {"veg"}, "eggetarian": {"veg", "egg"}, "nonveg": {"veg", "egg", "nonveg"}}
    for dish in DISHES:
        for diet, types in allowed.items():
            fine = dish.veg_type in types and (diet != "jain" or dish.jain_friendly)
            assert (dish_problem(dish, diet, []) is None) == fine
        for allergen in ("dairy", "gluten", "soy", "peanut", "tree_nut", "egg", "shellfish"):
            unsure = allergen == "gluten" and base_name(dish.name) in UNSURE_ABOUT_GLUTEN
            assert (dish_problem(dish, "nonveg", [allergen]) is not None) == (allergen in dish.allergens)
            assert (dish_warning(dish, [allergen]) is not None) == (unsure and allergen not in dish.allergens)


def test_a_missing_label_warns_and_a_label_blocks():
    bhel = next(d for d in DISHES if d.name == "Bhel Puri")
    warning = dish_warning(bhel, ["dairy", "gluten"])
    assert "may contain gluten" in warning and "papdi" in warning and "hasn't confirmed" in warning
    assert dish_problem(bhel, "nonveg", ["gluten"]) is None and dish_warning(bhel, ["dairy"]) is None
    assert dish_problem(bhel, "nonveg", ["peanut"])[0] == "allergen:peanut"  # a real label keeps its own code


def test_doubts_name_a_source_and_never_repeat_a_label():
    unsure = {base_name(d.name) for d in DISHES if current().doubts(d.name, d.allergens)}
    assert unsure == UNSURE_ABOUT_GLUTEN
    for dish in DISHES:
        for doubt in current().doubts(dish.name, dish.allergens):
            assert doubt.source.startswith("https://") and doubt.allergen not in dish.allergens


def test_taste_test_claims_no_more_than_we_know():
    cart = [("Bhel Puri", ["peanut"]), ("Pani Puri (Large)", [])]
    found = {t["allergen"]: t for t in taste_test(cart, ["dairy", "fish", "gluten", "peanut"])}
    assert {a: t["result"] for a, t in found.items()} == {
        "dairy": "not_listed", "fish": "no_label_exists", "gluten": "unconfirmed", "peanut": "labelled",
    }  # fmt: skip
    assert not any("free" in t["note"] or "safe" in t["note"] for t in found.values())


@pytest.mark.parametrize(
    "text, expected",
    [
        ("something spicy under 300, no peanuts", ["peanut"]),
        ("no peanuts I'm allergic", ["peanut"]),
        ("without nuts, eggs or milk please", ["dairy", "egg", "peanut", "tree_nut"]),
        ("no onion, garlic or peanuts", ["peanut"]),
        ("no onion, peanuts please", ["peanut"]),
        ("I’m allergic to shellfish and soy", ["shellfish", "soy"]),
        ("I am allergic to paneer", ["dairy"]),
        ("that's fine, I have a peanut allergy", ["peanut"]),
        ("lactose intolerant", ["dairy"]),
        ("I don't eat eggs", ["egg"]),
        ("I can't have any gluten", ["gluten"]),
        ("jain food, gluten free", ["gluten"]),
        ("nut-free dessert", ["peanut", "tree_nut"]),
        ("non-dairy dessert", ["dairy"]),
        ("eggless brownie", ["egg"]),
        ("peanut mat dalna", ["peanut"]),
        ("moongfali nahi chahiye", ["peanut"]),
        ("bina doodh ke kuch", ["dairy"]),
        ("peanuts se allergy hai", ["peanut"]),
        ("no fish", ["fish"]),
        # Not avoidance
        ("egg fried rice please", []),
        ("a dosa with extra butter", []),
        ("no paneer today, butter chicken", []),  # a taste, not an allergy
        ("no dairy, egg biryani please", ["dairy"]),
        ("no onion, and peanut chikki", []),
        ("no peanut chikki", []),
        ("I'm not allergic to peanuts", []),
        ("no nut allergies", []),
        ("no, peanuts are fine", []),
        ("no rush, eggs please", []),
        ("paneer nahi hai kya", []),
    ],
)
def test_allergens_said_in_chat(text, expected):
    assert allergens_said(text) == expected


@pytest.mark.parametrize(
    "text, expected",
    [
        ("dosa under 300", 300),
        ("under ₹1,500 for all of us", 1500),
        ("below Rs. 250.", 250),
        ("not more than 400rs", 400),
        ("my budget is 500", 500),
        ("300 ke andar kuch", 300),
        ("200 rupees se kam", 200),
        ("under 300, no wait, under 500", 500),
        ("under 300 that arrives within 30 minutes", 300),
        ("within 30 min", None),
        ("under 300 calories", None),
        ("within 40-min", None),
        ("max 2", None),
        ("order 10 paneer biryanis", None),
    ],
)
def test_limit_said_in_chat(text, expected):
    assert limit_said(text) == expected


@pytest.mark.parametrize("text", ["1" * 1000, "1," * 500, "nuts, " * 160 + "x", "no " + "a, " * 330])
def test_long_messages_are_read_quickly(text):
    start = time.perf_counter()
    allergens_said(text), limit_said(text)
    assert time.perf_counter() - start < 0.5


def test_the_tighter_limit_wins():
    assert spending_limit(None, None) is None
    assert spending_limit(500, None) == 500
    assert spending_limit(500, 300) == 300
    assert spending_limit(200, 300) == 200


@pytest.mark.parametrize(
    "text",
    ["something with peanuts", "no i need peanut", "ok give me something with peanuts please", "I want peanuts!"],
)
def test_a_plain_request_for_a_food(text):
    assert allergens_asked_for(text) == ["peanut"]


@pytest.mark.parametrize(
    "text",
    [
        "no peanuts", "something without peanuts", "I want no peanuts", "I need something with no peanuts",
        "something with peanuts would kill me", "not something with peanuts", "never give me something with peanuts",
        "I hate anything with peanuts", "avoid anything with peanuts", "I can't eat peanuts", "peanuts",
        "I need to order something, allergic to peanuts", "no order with peanuts", "no something with peanuts",
        "no anything with peanuts",
    ],
)  # fmt: skip
def test_anything_less_plain_is_not_taken_as_a_request(text):
    assert allergens_asked_for(text) == []
