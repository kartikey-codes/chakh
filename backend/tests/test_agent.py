import json

import pytest

from app import agent, llm
from app.agent import claims_free_of_allergen, is_ok_to_go_over, is_too_vague, is_yes, language_note
from app.config import Settings
from tests.fake_model import call


def say(user, message: str) -> list[dict]:
    response = user.post("/api/chat", json={"message": message}, timeout=30)
    assert response.status_code == 200, response.text
    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]


def results(events) -> dict:
    return {e["name"]: e for e in events if e["type"] == "tool_result"}


def note(request: dict, label: str) -> str:
    """What follows a label such as 'Confirmation id: ' in the notes the model receives."""
    return request["messages"][0]["content"].split(label)[1].split("\n")[0].strip()


def placed_total(user) -> list[int]:
    return [o["total"] for o in user.get("/api/orders").json()]


@pytest.mark.parametrize(
    "text",
    [
        "yes",
        "Yes, place the order",
        "haan kar do",
        "ok go ahead",
        "theek hai",
        "हाँ",
        "sure!",
        "sounds good",
        "ok",
        "yes please",
        "ji haan",
        "that’s fine",
        "Yes, I confirm.",
        "let's do it",
        "order kar do",
        "हाँ कर दो",
        "ok 👍",
    ],
)
def test_yes(text):
    assert is_yes(text)


@pytest.mark.parametrize(
    "text",
    [
        "no",
        "yes but make it two",
        "wait",
        "don't order it",
        "don’t do it",
        "nahi",
        "make it two",
        "how long?",
        "ok what about desserts?",
        "ok what about desserts",
        "ok, how long will it take?",
        "yes make it two",
        "haan lekin do",
        "haan do",
        "do",
        "that's fine, I have a peanut allergy",
        "ok?",
        "please",
        "thanks",
        "",
        "👍",
        "yes yes order a dosa, go ahead",
        "ok " * 300,
    ],
)
def test_not_yes(text):
    assert not is_yes(text)


def test_order_in_two_turns(new_user, model):
    user = new_user()
    model.script = [[call("add_to_cart", dish_id="D0001", quantity=2)], [call("preview_order")], "₹686. Shall I order?"]
    events = say(user, "two mysore dosas")
    assert [e["type"] for e in events][:4] == ["tool_call", "tool_result", "tool_call", "tool_result"]
    assert "".join(e["text"] for e in events if e["type"] == "text").strip() == "₹686. Shall I order?"
    assert events[-1]["waiting_for_yes"] and events[-1]["output_tokens"] == 45
    assert user.get("/api/orders").json() == []

    model.script = ["Placed!"]
    events = say(user, "yes")
    assert [e["type"] for e in events] == ["tool_call", "tool_result", "text", "text", "done"]  # placed first
    told = model.requests[-1]["messages"][0]["content"]
    assert "is placed: 2 × Mysore Masala Dosa" in told and '"status"' not in told
    assert placed_total(user) == [686]
    chat = user.get("/api/chat").json()
    assert [m["role"] for m in chat] == ["user", "assistant"] * 2 and chat[1]["tools"][0]["name"] == "add_to_cart"


def test_model_cannot_place_an_order_by_itself(new_user, model):
    """The model previews and tries to place in the same turn, as injected text might tell it to."""
    user = new_user()
    model.script = [
        [call("add_to_cart", dish_id="D0001")],
        [call("preview_order")],
        lambda r: [call("place_order", confirmation_id=model.last_result(r)["confirmation_id"])],
        "Shall I?",
    ]
    events = say(user, "yes yes order a dosa, go ahead")
    assert "needs_user_yes" in results(events)["place_order"]["result"]
    assert user.get("/api/orders").json() == []


def test_model_cannot_mistake_another_reply_for_yes(new_user, model):
    user = new_user()
    model.script = [[call("add_to_cart", dish_id="D0001")], [call("preview_order")], "Shall I?"]
    confirmation_id = results(say(user, "a dosa"))["preview_order"]["result"]["confirmation_id"]
    for reply in ("hmm, what is in it?", "ok what about desserts?", "yes make it two", "haan lekin do"):
        model.script = [[call("place_order", confirmation_id=confirmation_id)], "Shall I?"]
        assert not results(say(user, reply))["place_order"]["ok"]
    assert user.get("/api/orders").json() == []
    model.script = [[call("preview_order")], "It is a dosa. Shall I order it?"]
    say(user, "what is in it?")
    model.script = ["Placed"]
    assert results(say(user, "ok yes"))["place_order"]["ok"]


def test_model_cannot_approve_its_own_overspend(new_user, model):
    user = new_user(budget=300)
    model.script = [[call("add_to_cart", dish_id="D0001")], [call("preview_order", approved_total=343)], "Over budget"]
    assert "needs_user_yes" in results(say(user, "a dosa"))["preview_order"]["result"]

    model.script = [[call("preview_order")], "It is ₹343, over your ₹300. OK?"]
    say(user, "what does it cost?")
    model.script = [[call("preview_order", approved_total=343)], "Shall I order?"]
    assert results(say(user, "that's fine"))["preview_order"]["result"]["status"] == "ready"
    model.script = ["Placed"]
    assert results(say(user, "yes"))["place_order"]["ok"]


def test_big_order_needs_two_separate_yeses(new_user, model):
    user = new_user()
    model.script = [[call("add_to_cart", dish_id="D0001", quantity=10)], [call("preview_order")], "₹3430?"]
    say(user, "ten dosas")
    model.script = [
        lambda r: [call("place_order", confirmation_id=note(r, '"confirmation_id": "').split('"')[0])],
        "Really?",
    ]
    say(user, "yes")
    assert user.get("/api/orders").json() == []
    model.script = ["Placed"]
    say(user, "yes")
    assert placed_total(user) == [3430]


def test_model_gets_cart_notes_and_its_signatures_back(new_user, model):
    user = new_user(diet="veg", allergens=["peanut"], budget=400)
    model.script = [[call("add_to_cart", dish_id="D0001"), call("view_cart")], "Added"]
    say(user, "a dosa")
    first_reply = model.requests[1]["messages"][2]
    assert "content" not in first_reply and len(first_reply["tool_calls"]) == 2
    assert first_reply["tool_calls"][0]["extra_content"]["google"]["thought_signature"] == "sig1"
    model.script = ["ok"]
    say(user, "make it two")
    assert "1 x Mysore Masala Dosa (D0001, ₹343)" in note(model.requests[-1], "- Cart: ")


def test_loop_stops_after_eight_tool_calls(new_user, model):
    model.script = [[call("view_cart")] for _ in range(8)] + ["Done"]
    events = say(new_user(), "loop")
    assert events[-1]["tool_calls"] == 8 and "tools" not in model.requests[-1]


def test_busy_model_is_retried_then_reported(new_user, model, monkeypatch):
    monkeypatch.setattr(llm, "FIRST_RETRY_SECONDS", 0)
    user = new_user()
    model.fail_with, model.script = [429, 503], ["Hello"]
    assert say(user, "hi")[-1]["type"] == "done"
    model.fail_with = [429] * 5
    assert say(user, "hi") == [
        {"type": "error", "message": "The assistant is busy right now. Please try again in a minute."}
    ]


def test_a_reply_that_breaks_off_is_asked_again(new_user, model, monkeypatch):
    """Seen on the live site: Genie answered only "We"."""
    monkeypatch.setattr(llm, "FIRST_RETRY_SECONDS", 0)
    user = new_user()
    model.cut_off, model.script = 1, ["We have dosa", "We have no biryani"]
    events = say(user, "biryani")
    assert [e["text"] for e in events if e["type"] == "discard"] == ["We "]
    assert user.get("/api/chat").json()[-1]["text"] == "We have no biryani"
    model.cut_off, model.script = 5, ["We have dosa"] * 5
    assert "connection dropped" in say(user, "biryani")[-1]["message"]


@pytest.mark.parametrize("problem", [402, 429])  # no credit left, no quota left
def test_a_backup_model_takes_over_and_the_empty_one_rests(new_user, model, monkeypatch, problem):
    here = (llm.settings.llm_base_url, "test")
    monkeypatch.setattr(type(llm.settings), "llm_models", [(*here, "main"), (*here, "backup")])
    monkeypatch.setattr(llm, "_resting", {})
    user = new_user()
    model.fail_with, model.script = [problem], ["Hello", "Again"]
    assert say(user, "hi")[-1]["models"] == ["backup"]
    say(user, "hi")
    assert [r["model"] for r in model.requests] == ["main", "backup", "backup"]


def test_chats_are_private_and_can_be_cleared(new_user, model):
    a, b = new_user(), new_user()
    model.script = ["Hello"]
    say(a, "hi")
    assert b.get("/api/chat").json() == [] and len(a.get("/api/chat").json()) == 2
    a.delete("/api/chat")
    assert a.get("/api/chat").json() == []


def test_an_old_yes_does_not_count_after_the_button_was_used(new_user, model):
    user = new_user()
    model.script = [[call("add_to_cart", dish_id="D0001", quantity=1)], [call("preview_order")], "Shall I order?"]
    say(user, "a mysore dosa")
    preview = user.post("/api/orders/preview", json={}).json()
    assert user.post("/api/orders", json={"confirmation_id": preview["confirmation_id"]}).json()["status"] == "placed"

    model.script = ["Your order is already on its way."]
    say(user, "yes")
    assert "asked for a yes" not in model.requests[-1]["messages"][0]["content"]
    assert len(user.get("/api/orders").json()) == 1


def test_an_order_number_with_another_hyphen_counts_as_reported():
    placed = {"order": {"order_id": "ORD-A495"}}
    assert agent.reported(placed, "ORD\u2011A495 is placed") and not agent.reported(placed, "All done")


def test_model_is_never_offered_place_order(new_user, model):
    model.script = ["Hello"]
    say(new_user(), "hi")
    offered = {t["function"]["name"] for t in model.requests[-1]["tools"]}
    assert "preview_order" in offered and "place_order" not in offered


def test_order_is_reported_even_if_the_model_fails(new_user, model, monkeypatch):
    monkeypatch.setattr(llm, "FIRST_RETRY_SECONDS", 0)
    user = new_user()
    model.script = [[call("add_to_cart", dish_id="D0001")], [call("preview_order")], "Shall I?"]
    say(user, "a dosa")
    model.fail_with = [503] * 5
    events = say(user, "yes")
    assert events[-1]["type"] == "done" and "is placed" in events[-2]["text"]
    assert placed_total(user) == [343]


PEANUT, SAFE = "Lemon Rice", "Idli Sambar"


def find_dish(user, name: str) -> str:
    return user.get("/api/restaurants", params={"q": name}).json()["restaurants"][0]["top_dishes"][0]["dish_id"]


def test_allergy_said_in_chat_holds_when_the_model_forgets_it(new_user, model):
    user = new_user()
    peanut_dish = find_dish(user, PEANUT)
    model.script = ["What would you like?"]
    say(user, "no peanuts, I'm allergic")
    model.script = [[call("add_to_cart", dish_id=peanut_dish)], [call("search_restaurants", query=PEANUT)], "Sorry"]
    found = results(say(user, "lemon rice please"))
    assert "[allergen:peanut]" in found["add_to_cart"]["result"]
    assert found["search_restaurants"]["result"]["restaurants"] == []


def test_allergy_said_after_the_dish_was_added(new_user, model):
    user = new_user()
    model.script = [[call("add_to_cart", dish_id=find_dish(user, PEANUT))], [call("preview_order")], "Shall I?"]
    say(user, "lemon rice")
    model.script = ["Shall I order it?"]  # the model ignores the allergy
    say(user, "that's fine, I have a peanut allergy")
    model.script = [[call("preview_order")], "Sorry"]
    assert "[unsafe_cart]" in results(say(user, "yes"))["preview_order"]["result"]
    assert user.get("/api/orders").json() == []


def test_allergy_survives_a_failed_reply_and_emptying_the_cart(new_user, model, monkeypatch):
    monkeypatch.setattr(llm, "FIRST_RETRY_SECONDS", 0)
    user = new_user()
    peanut_dish, safe_dish = find_dish(user, PEANUT), find_dish(user, SAFE)
    model.fail_with = [503] * 5
    assert say(user, "no peanuts please")[-1]["type"] == "error"
    model.script = [
        [call("add_to_cart", dish_id=safe_dish)],
        [call("add_to_cart", dish_id=safe_dish, quantity=0)],
        [call("add_to_cart", dish_id=peanut_dish)],
        "Sorry",
    ]
    say(user, "idli, no, lemon rice")
    assert user.get("/api/cart").json()["items"] == []


def test_new_chat_forgets_what_was_said(new_user, model):
    user = new_user()
    model.script = ["ok"]
    say(user, "no peanuts")
    user.delete("/api/chat")
    model.script = [[call("add_to_cart", dish_id=find_dish(user, PEANUT))], "Added"]
    assert results(say(user, "lemon rice"))["add_to_cart"]["ok"]


def test_limit_said_in_chat_holds_when_the_model_forgets_it(new_user, model):
    user = new_user()
    model.script = [[call("add_to_cart", dish_id="D0001")], [call("preview_order", max_total=900)], "Over. OK?"]
    preview = results(say(user, "a dosa under 300"))["preview_order"]
    assert preview["result"]["status"] == "needs_budget_approval"


def test_new_limit_cancels_an_open_preview_and_ends_with_the_order(new_user, model):
    user = new_user()
    model.script = [[call("add_to_cart", dish_id="D0001")], [call("preview_order")], "₹343. Shall I?"]
    say(user, "a dosa")
    model.script = ["Shall I order?"]  # the model ignores the new limit
    say(user, "keep it under 300")
    model.script = [[call("preview_order")], "It is ₹343, over ₹300. OK?"]
    assert "place_order" not in results(say(user, "yes")) and user.get("/api/orders").json() == []

    model.script = [[call("preview_order", approved_total=343)], "Shall I order?"]
    say(user, "ok")
    model.script = ["Placed"]
    say(user, "yes")
    assert placed_total(user) == [343]
    model.script = [[call("add_to_cart", dish_id="D0001")], [call("preview_order")], "Shall I?"]
    assert results(say(user, "another dosa"))["preview_order"]["result"]["status"] == "ready"


@pytest.mark.parametrize(
    "text, expected",
    [
        ("go over the limit of 500", True), ("yes, go over my budget", True), ("ok exceed the budget this time", True),
        ("yes", True), ("you can go over the limit", True), ("don't go over the limit", False),
        ("go over the menu", False),
        ("can you go over the limit?", False),
        ("go over the limit and add a lassi", False), ("no", False),
    ],
)  # fmt: skip
def test_agreeing_to_go_over_the_limit(text, expected):
    assert is_ok_to_go_over(text) == expected


def test_going_over_the_limit_never_places_the_order(new_user, model):
    user = new_user(budget=300)
    model.script = [[call("add_to_cart", dish_id="D0001")], [call("preview_order")], "₹343 is over ₹300. OK?"]
    say(user, "a mysore dosa")
    model.script = [[call("preview_order", approved_total=343)], "Shall I order?"]
    assert results(say(user, "go over the limit of 300"))["preview_order"]["result"]["status"] == "ready"
    model.script = ["Shall I order?"]
    assert "place_order" not in results(say(user, "go over the limit"))
    assert user.get("/api/orders").json() == []


@pytest.mark.parametrize(
    "text, vague",
    [
        ("something nice", True), ("I'm hungry", True), ("order me some good food please", True),
        ("kuch accha khilao", True), ("something spicy", False), ("jain food", False), ("something under 200", False),
        ("order a dosa", False), ("light lunch", False), ("hi", False), ("yes please", False), ("kuch meetha", False),
        ("make it two", False),
    ],
)  # fmt: skip
def test_too_vague(text, vague):
    assert is_too_vague(text) == vague


def test_vague_request_gets_one_question_not_two(new_user, model):
    user = new_user()
    model.script = ["Spicy, light or sweet?"]
    say(user, "something nice")
    assert "tools" not in model.requests[-1]
    model.script = ["Here is one."]
    say(user, "anything good")
    assert "tools" in model.requests[-1]


@pytest.mark.parametrize(
    "message, before, expected",
    [
        ("jain food, gluten free", [], "English"), ("go over the limit of 500", ["kuch spicy khilao"], "English"),
        ("kuch meetha chahiye", [], "Hinglish, in"), ("ok", ["kuch meetha chahiye"], "Hinglish, in"),
        ("yes", ["two dosas please"], "English"), ("मुझे डोसा चाहिए", [], "same language and script"),
    ],
)  # fmt: skip
def test_reply_language(message, before, expected):
    assert expected in language_note(message, [{"role": "user", "text": t} for t in before])


def test_a_yes_answers_only_the_question_just_asked(new_user, model):
    """Found with the real model: 'yes' to a question about desserts placed the open order."""
    user = new_user()
    model.script = [[call("add_to_cart", dish_id="D0001")], [call("preview_order")], "₹343. Shall I order?"]
    say(user, "a dosa")
    model.script = ["Would you like to see desserts?"]
    say(user, "ok what about desserts?")
    model.script = ["Here are some."]
    assert "place_order" not in results(say(user, "yes"))
    assert user.get("/api/orders").json() == []


def test_a_placed_order_is_always_mentioned(new_user, model):
    user = new_user()
    model.script = [[call("add_to_cart", dish_id="D0001")], [call("preview_order")], "₹343. Shall I order?"]
    say(user, "a dosa")
    model.script = ["Would you like a dessert?"]
    say(user, "yes")
    order_id = user.get("/api/orders").json()[0]["order_id"]
    assert f"Your order {order_id} is placed" in user.get("/api/chat").json()[-1]["text"]


@pytest.mark.parametrize(
    "text, claim",
    [
        ("Jeera Rice from Spice Express 89 (Jain-friendly and gluten-free).", True),
        ("Sure! This dish is free of nuts.\nTotal: ₹272", True),
        ("The restaurants haven't confirmed it's gluten-free.", False),
        ("Would you like something dairy-free?", False),
        ("Jeera Rice, with no gluten listed. Delivery is free.", False),
    ],
)
def test_claims_free_of_allergen(text, claim):
    assert claims_free_of_allergen(text) == claim


def test_a_gluten_free_claim_is_corrected(new_user, model):
    user = new_user(allergens=["gluten"])
    model.script = ["Idli Sambar is gluten-free."]
    say(user, "is idli ok for me")
    assert "not that a dish is free of it" in user.get("/api/chat").json()[-1]["text"]


def test_the_group_tool_is_offered_only_when_friends_come_up(new_user, model):
    def offered():
        return {t["function"]["name"] for t in model.requests[-1]["tools"]}

    user = new_user()
    model.script = ["Sure", "Here you go"]
    say(user, "chicken biryani for two")
    assert "group_order" not in offered()
    say(user, "order dosa together with my friends")
    assert "group_order" in offered() and "place_order" not in offered()


def test_openrouter_can_go_first_with_gemini_as_the_backup():
    keys = {"llm_api_key": "g", "openrouter_api_key": "o", "openrouter_models": "paid"}
    models = Settings(_env_file=None, openrouter_first=True, **keys).llm_models
    assert [(key, m) for _, key, m in models][:2] == [("o", "paid"), ("g", "gemini-3.5-flash-lite")]


def test_openrouter_is_used_last_and_only_with_a_key():
    gemini = Settings(_env_file=None, llm_api_key="g")
    assert [m for _, _, m in gemini.llm_models] == [
        "gemini-3.5-flash-lite",
        "gemini-3.1-flash-lite",
        "gemini-3.5-flash",
    ]
    both = Settings(_env_file=None, llm_api_key="g", openrouter_api_key="o").llm_models
    assert both[:3] == gemini.llm_models and all("openrouter.ai" in url and key == "o" for url, key, _ in both[3:])
    signed = [{"role": "assistant", "tool_calls": [{"id": "1", "extra_content": {"google": {}}}]}]
    assert llm.messages_for(both[-1][0], signed) == [{"role": "assistant", "tool_calls": [{"id": "1"}]}]
    assert llm.messages_for(both[0][0], signed) == signed
    # Gemini refuses a call without a signature, even one that another model made while Gemini was busy.
    unsigned = [{"role": "assistant", "tool_calls": [{"id": "1"}, {"id": "2"}]}]
    calls = llm.messages_for(both[0][0], unsigned)[0]["tool_calls"]
    assert calls == [{"id": "1", "extra_content": llm.UNSIGNED}, {"id": "2"}]
