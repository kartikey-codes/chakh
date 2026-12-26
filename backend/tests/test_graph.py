import pytest

from app import graph, knowledge
from app.db import SessionLocal
from app.knowledge import ABOUT_DISHES, CAREFUL
from app.models import Fact, UnknownWord
from app.rules import allergens_said, dish_problem
from tests.test_api import order
from tests.test_rules import DISHES

BY_ID = {d.id: d for d in DISHES}


def suggest(user, **params):
    return user.get("/api/suggestions", params={"limit": 10, **params}).json()


def search(user, words, **params):
    return user.get("/api/restaurants", params={"q": words, **params}).json()


@pytest.mark.parametrize("words", ["curry", "breakfast", "light breakfast", "nashta", "meetha", "spicy curry", "gravy"])
def test_search_understands_ideas_and_says_why(new_user, words):
    found = [d for r in search(new_user(), words)["restaurants"] for d in r["top_dishes"]]
    assert found and all(d["matched_because"] or words in d["name"].lower() for d in found)


def test_diet_words_can_be_searched(new_user):
    """Assistants search for "jain", though it is a diet and in no dish's name. This made Claude miss orders."""
    found = [d for r in search(new_user(city="Delhi"), "jain food")["restaurants"] for d in r["top_dishes"]]
    assert found and all(BY_ID[d["dish_id"]].jain_friendly for d in found)


def test_a_name_still_comes_before_an_idea(new_user):
    first = search(new_user(), "paneer")["restaurants"][0]["top_dishes"][0]
    assert "Paneer" in first["name"] and first["matched_because"] is None


@pytest.mark.parametrize("diet, allergens", [("veg", ["dairy"]), ("jain", ["gluten"]), ("nonveg", ["shellfish"])])
def test_ideas_never_get_past_the_rules(new_user, diet, allergens):
    user = new_user(diet=diet, allergens=allergens)
    for words in ("curry", "breakfast", "light", "spicy", "meetha", "dinner"):
        for r in search(user, words)["restaurants"]:
            for d in r["top_dishes"]:
                assert dish_problem(BY_ID[d["dish_id"]], diet, allergens) is None


def test_a_fact_added_in_the_database_changes_the_rules_without_a_deploy(new_user):
    """Proposing caution is enough to act on it. Anything else waits for a person."""
    user = new_user(allergens=["gluten"])
    assert allergens_said("no zorbleberry please") == []
    assert search(user, "zorbleberry")["restaurants"] == []
    doubt = Fact(subject="Gulab Jamun", predicate="often_has", object="zorble", status="proposed")
    with SessionLocal() as db:
        db.add_all([
            Fact(subject="zorbleberry", predicate="means_allergen", object="soy", status="proposed"),
            Fact(subject="zorbleberry", predicate="refers_to", object="curry", status="proposed"),
            Fact(subject="zorble", predicate="usually_contains", object="fish", status="proposed"), doubt,
        ])  # fmt: skip
        db.commit()
        try:
            facts = knowledge.reload(db)
            assert allergens_said("no zorbleberry please") == ["soy"]
            assert [d.allergen for d in facts.doubts("Gulab Jamun", [])] == ["fish"]
            assert search(user, "zorbleberry")["restaurants"] == []  # a new meaning is not trusted yet
            db.query(Fact).filter_by(subject="zorbleberry").update({"status": "approved"})
            db.commit()
            knowledge.reload(db)
            assert search(user, "zorbleberry")["restaurants"]
        finally:
            db.query(Fact).filter(Fact.subject.in_(["zorbleberry", "zorble"]) | (Fact.object == "zorble")).delete()
            db.commit()
            knowledge.reload(db)


def test_every_doubt_and_ingredient_fact_has_a_source():
    for t in knowledge.starting_facts():
        assert t.predicate not in ("often_has", "usually_contains") or t.source
        assert t.predicate in ABOUT_DISHES | CAREFUL | {"often_said_as", "refers_to"}


def test_words_nobody_explained_are_kept_for_learning(new_user):
    search(new_user(), "quixotic")
    search(new_user(), "quixotic")
    with SessionLocal() as db:
        assert db.get(UnknownWord, "quixotic").times == 2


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
