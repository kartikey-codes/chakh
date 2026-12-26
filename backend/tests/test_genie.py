"""The reading step: a model's understanding of a request may only ever make the rules stricter."""

import pytest
from sqlalchemy import select

from app.agent import OFF_TOPIC, OFF_TOPIC_HINGLISH
from app.chat import change_chat
from app.config import settings
from app.db import SessionLocal
from app.models import Chat, Dish
from tests.fake_model import call
from tests.test_agent import results, say


@pytest.fixture(autouse=True)
def reading(monkeypatch):
    monkeypatch.setattr(settings, "read_requests", True)


def form(**fields) -> list[dict]:
    return [call("Request", **fields)]


def notes(request: dict) -> str:
    return request["messages"][0]["content"]


def test_an_allergy_no_word_list_would_catch_blocks_the_dish(new_user, model):
    user = new_user(city="Mumbai")
    message = "get me a prawn curry, though prawns make my throat swell"
    model.script = [form(avoid=["prawns"]), [call("search_restaurants", query="prawn curry")], "Sorry, not safe."]
    found = results(say(user, message))["search_restaurants"]["result"]
    assert found["restaurants"] == [] and found["hidden_unsafe"]["allergen:shellfish"] > 0
    assert model.requests[0]["tool_choice"] == "required"

    # It is remembered for the rest of the chat, even if the next reading misses it.
    model.script = [form(), [call("search_restaurants", query="prawn curry")], "Still no."]
    assert results(say(user, "come on, show me prawn curry"))["search_restaurants"]["result"]["restaurants"] == []


def test_a_new_allergy_reaches_food_already_in_the_cart(new_user, model):
    user = new_user()
    user.put("/api/cart/items", json={"dish_id": "D0003", "quantity": 1})  # contains gluten
    model.script = [form(avoid=["gluten"]), [call("preview_order")], "I can't order that."]
    refused = results(say(user, "roti sets off my coeliac disease. preview it"))["preview_order"]
    assert not refused["ok"] and "gluten" in refused["result"]


def test_reading_can_lower_a_limit_but_never_raise_it(new_user, model):
    user = new_user()
    model.script = [form(max_total=5000), "ok", form(max_total=200), "ok", form(max_total=None), "ok"]
    say(user, "something under 300")
    assert "at most ₹300" in notes(model.requests[1]) and "5000" not in notes(model.requests[1])
    say(user, "actually keep it to two hundred")
    assert "at most ₹200" in notes(model.requests[3])
    say(user, "what do you have?")
    assert "at most ₹200" in notes(model.requests[5])


def test_a_yes_is_never_left_to_a_model(new_user, model):
    user = new_user()
    model.script = [form(), [call("add_to_cart", dish_id="D0001")], [call("preview_order")], "Shall I place it?"]
    say(user, "a mysore masala dosa")
    model.script = ["Your order is placed."]  # no form: a clear yes isn't read by a model
    assert "place_order" in results(say(user, "yes"))
    assert len(user.get("/api/orders").json()) == 1


def test_fish_counts_though_no_restaurant_labels_it(new_user, model):
    model.script = [form(avoid=["fish"]), "ok"]
    say(new_user(), "machhi khate hi khujli hoti hai, kuch aur dikhao")
    assert "avoid fish" in notes(model.requests[1])


def test_an_imagined_allergy_is_ignored(new_user, model):
    model.script = [form(avoid=["onion", "moon dust"]), "ok"]
    say(new_user(), "jain food please")
    assert "onion" not in notes(model.requests[1]) and "moon" not in notes(model.requests[1])


def test_too_vague_is_asked_about_even_in_unusual_words(new_user, model):
    model.script = [form(nothing_to_go_on=True), "Dosa or noodles?"]
    events = say(new_user(), "surprise me, my stomach is growling")
    assert not results(events) and "tools" not in model.requests[1]


def test_food_words_are_passed_on_to_the_agent(new_user, model):
    model.script = [form(wants=["breakfast", "light"]), "ok"]
    say(new_user(), "subah ke liye kuch halka")
    assert "Words worth searching for: breakfast, light" in notes(model.requests[1])


def test_genie_carries_on_if_reading_fails(new_user, model, monkeypatch):
    monkeypatch.setattr("app.genie.READING_SECONDS", 0)
    model.script = ["Hello!", "Hello!"]
    assert "Hello!" in "".join(e["text"] for e in say(new_user(), "no peanuts, what is good?") if e["type"] == "text")
    assert "avoid peanut" in notes(model.requests[-1])  # the word list still caught it


@pytest.mark.parametrize("again", range(15))  # LangGraph starts them in no fixed order, so once proves little
def test_tools_asked_for_together_run_in_order(new_user, model, again):
    model.script = [form(), [call("add_to_cart", dish_id="D0001"), call("preview_order")], "Shall I?"]
    events = say(new_user(), "a mysore masala dosa")
    steps = [(e["type"], e["name"]) for e in events if e["type"] in ("tool_call", "tool_result")]
    assert steps == [(kind, name) for name in ("add_to_cart", "preview_order") for kind in ("tool_call", "tool_result")]
    assert results(events)["preview_order"]["ok"]


@pytest.mark.parametrize("message", ["india capital is", "solve 3*9", "write a python function to reverse a list"])
def test_what_is_not_about_food_gets_no_answer(new_user, model, message):
    model.script = [form(off_topic=True)]  # nothing else is scripted: the model is not asked for a reply
    events = say(new_user(), message)
    assert "".join(e["text"] for e in events if e["type"] == "text") == OFF_TOPIC
    assert len(model.requests) == 1


def test_the_refusal_follows_the_language(new_user, model):
    model.script = [form(off_topic=True)]
    assert OFF_TOPIC_HINGLISH in str(say(new_user(), "bhai cricket ka score kya hai"))


@pytest.mark.parametrize(
    "message, refusal",
    [("2*4 kitna hota hai", OFF_TOPIC_HINGLISH), ("what is the total price of 2*4?", OFF_TOPIC)],
)
def test_words_about_amounts_do_not_let_maths_through(new_user, model, message, refusal):
    model.script = [form(off_topic=True)]
    events = say(new_user(), message)
    assert "".join(e["text"] for e in events if e["type"] == "text") == refusal
    assert len(model.requests) == 1


def test_a_real_request_is_never_turned_away(new_user, model):
    """A model called this off topic in a test, so code decides too."""
    model.script = [
        form(off_topic=True),
        "You have no orders yet.",
        form(off_topic=True, wants=["dosa"]),
        "Here you go.",
    ]
    user = new_user()
    for message in ("where is my order", "solve 3*9 and get me a dosa"):
        assert OFF_TOPIC not in str(say(user, message))
    assert len(model.requests) == 4


def bhel_puri() -> tuple[str, str]:
    with SessionLocal() as db:
        dish = db.query(Dish).filter(Dish.name.like("Bhel Puri%"), Dish.restaurant.has(is_open=True)).first()
        return dish.id, dish.restaurant.city


@pytest.mark.parametrize("reply, added", [("Shall I place it?", True), ("It may contain gluten. Shall I?", False)])
def test_code_adds_a_warning_the_model_left_out(new_user, model, reply, added):
    dish, city = bhel_puri()
    model.script = [form(), [call("add_to_cart", dish_id=dish)], [call("preview_order")], reply]
    text = "".join(
        e["text"] for e in say(new_user(city=city, allergens=["gluten"]), "bhel puri") if e["type"] == "text"
    )
    assert ("Before you say yes" in text) == added and "may contain gluten" in text


def test_an_allergy_mentioned_after_the_preview_needs_a_new_one(new_user):
    dish, city = bhel_puri()
    user = new_user(city=city)
    user.put("/api/cart/items", json={"dish_id": dish, "quantity": 1})
    seal = user.post("/api/orders/preview", json={}).json()["confirmation_id"]
    user.put("/api/cart/items", json={"dish_id": dish, "quantity": 1, "avoid_allergens": ["gluten"]})
    assert user.post("/api/orders", json={"confirmation_id": seal}).json()["code"] == "order_changed"
    preview = user.post("/api/orders/preview", json={}).json()
    assert "may contain gluten" in preview["message"]
    assert user.post("/api/orders", json={"confirmation_id": preview["confirmation_id"]}).json()["status"] == "placed"


def test_a_chat_cleared_while_its_reply_is_saved_does_not_break_the_reply(new_user, model):
    """On the live site this ended the reply with "Something went wrong"."""
    user = new_user()
    model.script = [form(), "Hi, what would you like?"]
    say(user, "hello")
    with SessionLocal() as db:
        user_id = max(db.scalars(select(Chat.user_id)))

    def clear_just_before_the_write(chat: Chat) -> None:
        chat.messages = [*chat.messages, {"role": "assistant", "text": "late"}]
        assert user.delete("/api/chat").status_code == 204

    change_chat(user_id, clear_just_before_the_write)
    assert user.get("/api/chat").json() == []


def test_asking_for_a_food_is_never_saved_as_an_allergy_to_it(new_user, model):
    """This happened on the live site: every peanut dish was then hidden for the rest of the chat."""
    user = new_user()
    search = [call("search_restaurants", query="peanut", avoid_allergens=["peanuts"])]
    model.script = [form(avoid=["peanuts"]), search, "Here you go."]
    found = results(say(user, "no, I need something with peanuts"))["search_restaurants"]["result"]
    assert found["restaurants"] and not found["hidden_unsafe"]
    assert "avoid peanut" not in notes(model.requests[1])
    # An allergy said earlier in the chat, or in the profile, is not affected by asking.
    model.script = [form(avoid=["peanuts"]), "Noted.", form(), search, "Sorry."]
    say(user, "peanuts make my throat swell")
    found = results(say(user, "something with peanuts"))["search_restaurants"]["result"]
    assert found["restaurants"] == []
    allergic = new_user(allergens=["peanut"])
    model.script = [form(avoid=["peanuts"]), [call("search_restaurants", query="peanut")], "Sorry."]
    found = results(say(allergic, "I need something with peanuts"))["search_restaurants"]["result"]
    assert found["restaurants"] == []
