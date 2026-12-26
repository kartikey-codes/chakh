import json

import pytest

from app import graph
from app.rules import dish_problem
from scripts.build_graph import DATA, triplets
from tests.test_api import order
from tests.test_rules import DISHES

BY_ID = {d.id: d for d in DISHES}


def suggest(user, **params):
    return user.get("/api/suggestions", params={"limit": 10, **params}).json()


def test_triplets_file_is_up_to_date():
    saved = [
        tuple(json.loads(line).values()) for line in (DATA / "triplets.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert saved == triplets()


def test_closest_kinds_make_sense():
    def closest(name):
        found = graph.similar(name)
        return max(found, key=lambda k: found[k][0])

    assert closest("Masala Dosa") == "Mysore Masala Dosa"
    assert "Biryani" in closest("Paneer Biryani")
    assert closest("Gulab Jamun") == "Rasmalai"


@pytest.mark.parametrize("diet, allergens", [("veg", ["dairy"]), ("jain", ["peanut"]), ("nonveg", ["soy", "egg"])])
def test_every_suggestion_is_safe(new_user, diet, allergens):
    """The graph happily links paneer dishes together. The rules must still stop them."""
    for city in ("Bengaluru", "Delhi", "Mumbai"):
        user = new_user(diet=diet, allergens=allergens, city=city)
        for like in (None, "paneer biryani", "chilli paneer", "butter chicken"):
            params = {"like": like} if like else {}
            for d in suggest(user, **params)["dishes"]:
                assert dish_problem(BY_ID[d["dish_id"]], diet, allergens) is None and d["orderable"]


def test_usual_comes_from_past_orders(new_user):
    user = new_user()
    assert suggest(user)["based_on"].startswith("popular for")
    order(user, "D0001", 2)
    found = suggest(user)
    assert found["based_on"] == "from past orders"
    assert found["dishes"][0]["name"].startswith("Mysore Masala Dosa")
    assert found["dishes"][0]["because"] == "you ordered it 2 times"


def test_unknown_dish_is_refused(new_user):
    assert new_user().get("/api/suggestions", params={"like": "sushi"}).json()["code"] == "unknown_dish"
