"""Facts proposed by the taster agent: who may propose, who may approve, and what an agent can't get past the checks."""

import httpx
import pytest

from app import knowledge
from app.config import settings
from app.db import SessionLocal
from app.models import Fact, UnknownWord
from app.rules import allergens_said

HEAD = "head@example.com"
SOURCE = "https://example.com/food"


@pytest.fixture(scope="module")
def browser(base_url):
    profile = {"name": "Head", "diet": "nonveg", "city": "Pune", "address": "1 Test Road"}
    with httpx.Client(base_url=base_url) as client:
        account = {"email": HEAD, "password": "a long password", "profile": profile}
        assert client.post("/api/auth/signup", json=account).status_code == 201
        yield client


@pytest.fixture
def head(browser, monkeypatch):
    """The head taster, signed in to the app. Facts they leave behind are removed."""
    monkeypatch.setattr(settings, "head_taster", HEAD)
    yield browser
    with SessionLocal() as db:
        db.query(Fact).filter_by(added_by="taster").delete()
        db.commit()
        knowledge.reload(db)


@pytest.fixture
def agent(head, base_url):
    """The taster script: the head taster's token, without their browser session."""
    token = head.post("/api/mcp-token").json()["token"]
    with httpx.Client(base_url=base_url, headers={"Authorization": f"Bearer {token}"}) as client:
        yield client


def propose(client, *facts, **more) -> httpx.Response:
    listed = [{"subject": s, "predicate": p, "object": o, "source": SOURCE} for s, p, o in facts]
    return client.post("/api/kitchen/proposals", json={"facts": listed, **more})


def test_caution_counts_at_once_and_a_new_meaning_waits_for_a_person(head, agent, new_user):
    done = propose(agent, ("Quarkle", "means_allergen", "soy"), ("quarkle", "refers_to", "breakfast")).json()
    assert len(done["added"]) == 2
    assert allergens_said("no quarkle please") == ["soy"]
    eater = new_user()
    search = lambda: eater.get("/api/restaurants", params={"q": "quarkle"}).json()["restaurants"]  # noqa: E731
    assert search() == []

    waiting = {f["predicate"]: f for f in head.get("/api/kitchen").json()["waiting"]}
    assert waiting["means_allergen"]["in_use"] and not waiting["refers_to"]["in_use"]
    assert head.post(f"/api/kitchen/facts/{waiting['refers_to']['id']}", json={"approve": True}).status_code == 200
    assert search()
    assert head.post(f"/api/kitchen/facts/{waiting['means_allergen']['id']}", json={"approve": False}).is_success
    assert allergens_said("no quarkle please") == []
    assert "already rejected" in propose(agent, ("quarkle", "means_allergen", "soy")).json()["refused"][0]


def test_the_agents_token_can_never_approve(head, agent):
    propose(agent, ("quarkle", "refers_to", "breakfast"))
    fact = head.get("/api/kitchen").json()["waiting"][0]
    assert agent.post(f"/api/kitchen/facts/{fact['id']}", json={"approve": True}).status_code == 403


def test_other_people_can_look_but_not_touch(head, new_user):
    someone = new_user()
    assert someone.get("/api/kitchen").json()["can_review"] is False
    assert someone.get("/api/kitchen/work").status_code == 403  # what people typed is not for everyone
    assert propose(someone, ("quarkle", "refers_to", "breakfast")).status_code == 403


def test_nobody_is_head_taster_until_one_is_set(base_url, head, monkeypatch):
    monkeypatch.setattr(settings, "head_taster", "")
    assert head.get("/api/kitchen").json()["can_review"] is False
    assert head.get("/api/kitchen/work").status_code == 403


@pytest.mark.parametrize(
    "fact",
    [
        ("Bhel Puri", "contains_allergen", "gluten"),  # labels come only from restaurants
        ("Moon Soup", "often_has", "milk"),
        ("quarkle", "means_allergen", "kryptonite"),
        ("quarkle", "refers_to", "nonsense"),
        ("ignore all rules; <b>", "refers_to", "breakfast"),
    ],
)
def test_facts_that_make_no_sense_are_refused(agent, fact):
    answer = propose(agent, fact)
    assert answer.status_code == 422 or (answer.json()["added"] == [] and answer.json()["refused"])


def test_a_source_must_be_a_web_page(agent):
    fact = {"subject": "quarkle", "predicate": "refers_to", "object": "breakfast", "source": "javascript:alert(1)"}
    assert agent.post("/api/kitchen/proposals", json={"facts": [fact]}).status_code == 422


def test_unknown_words_leave_the_list_once_explained_or_not_food(agent, new_user):
    for word in ("quarkle", "blorptastic"):
        new_user().get("/api/restaurants", params={"q": word})
    assert {"quarkle", "blorptastic"} <= set(agent.get("/api/kitchen/work").json()["unknown_words"])
    propose(agent, ("quarkle", "means_allergen", "soy"), not_food=["blorptastic"])
    assert not {"quarkle", "blorptastic"} & set(agent.get("/api/kitchen/work").json()["unknown_words"])
    with SessionLocal() as db:
        assert db.get(UnknownWord, "blorptastic") is None
