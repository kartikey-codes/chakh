import asyncio
import json
from pathlib import Path
from uuid import uuid4

import pytest
from langfuse import Langfuse
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from app import tracing
from app.config import settings
from scripts import langfuse_evals, traps
from tests.fake_model import call
from tests.test_agent import say


def test_off_without_keys(new_user, model):
    model.script = ["Hello"]
    assert say(new_user(), "hi")[-1]["trace_id"] is None


@pytest.fixture
def spans(monkeypatch):
    found = InMemorySpanExporter()
    key = uuid4().hex  # Langfuse keeps one client for each key
    monkeypatch.setattr(settings, "langfuse_public_key", key)
    monkeypatch.setattr(
        tracing,
        "langfuse",
        Langfuse(
            public_key=key,
            secret_key=key,
            span_exporter=found,
            mask_otel_spans=tracing.hide_in_spans,
            should_export_span=tracing.worth_sending,
        ),  # fmt: skip,
    )
    return found


def test_one_trace_holds_every_step_once(new_user, model, spans):
    model.script = [[call("add_to_cart", dish_id="D0001")], [call("place_order", confirmation_id="x")], "Done"]
    done = say(new_user(), "a dosa")[-1]
    tracing.langfuse.flush()

    ours = [s for s in spans.get_finished_spans() if format(s.context.trace_id, "032x") == done["trace_id"]]
    assert sorted(s.name for s in ours) == ["add_to_cart", *["generate-reply"] * 3, "genie-turn", "place_order"]
    refused = next(s for s in ours if s.name == "place_order")  # stopped by the yes gate, and that shows too
    assert refused.attributes["langfuse.observation.level"] == "WARNING"


def test_actions_in_the_app_are_recorded_without_the_address(new_user, spans):
    user = new_user()
    user.put("/api/cart/items", json={"dish_id": "D0001", "quantity": 1})
    user.post("/api/orders/preview", json={})
    user.post("/api/orders", json={"confirmation_id": "wrong"})
    tracing.langfuse.flush()
    ours = {s.name: s.attributes for s in spans.get_finished_spans()}
    assert {"set_cart_item", "preview_order", "place_order"} <= set(ours)
    assert ours["place_order"]["langfuse.observation.level"] == "WARNING"  # refusals are recorded too
    assert "[address]" in str(ours["preview_order"]) and "Test Street" not in str(ours)


def test_a_tool_called_by_another_assistant_is_recorded_in_full(base_url, spans):
    async def add():
        async with traps.shopper(base_url) as s:
            await s.call("add_to_cart", dish_id="D0001")

    asyncio.run(add())
    tracing.langfuse.flush()
    span = next(s for s in spans.get_finished_spans() if s.name == "tools/call add_to_cart")
    said = str(dict(span.attributes))
    assert (
        "mcp: add_to_cart" in said and "D0001" in said and "langfuse.observation.output" in said and "user.id" in said
    )


def test_each_conversation_is_its_own_session(new_user, model, spans):
    user = new_user()
    model.script = [[call("add_to_cart", dish_id="D0001")], "Hello", "Hello", "Hello"]
    say(user, "hi")
    say(user, "I live at 12 Test Street, Bengaluru")
    user.delete("/api/chat")
    say(user, "hi again")
    tracing.langfuse.flush()
    found = spans.get_finished_spans()
    turns = [s.attributes["session.id"] for s in found if s.name == "genie-turn"]
    assert len(turns) == 3 and turns[0] == turns[1] != turns[2]
    assert [s.name for s in found].count("add_to_cart") == 1
    assert all(s.attributes.get("session.id") in turns for s in found)
    known = {s.context.span_id for s in found}
    assert all(s.parent is None or s.parent.span_id in known for s in found)  # nothing hangs from a missing step
    assert "Test Street" not in str([dict(s.attributes) for s in found])


def test_private_details_are_hidden():
    assert tracing.hide("mail a.b@c.in or 98765 43210") == "mail [private] or [private]"
    assert tracing.hide('{"address": "9 Hill Rd", "total": 5}') == '{"address": "[address]", "total": 5}'
    assert "Hill" not in tracing.hide('{"delivery_address": "9 Hill \\"Top\\" Rd"}')
    inside = json.dumps({"content": json.dumps({"address": "9 Hill Rd", "total": 5})})
    assert "Hill" not in tracing.hide(inside) and json.loads(json.loads(tracing.hide(inside))["content"])["total"] == 5
    assert tracing.hide("ORD-1234567890 for ₹1200") == "ORD-1234567890 for ₹1200"


def test_a_saved_run_becomes_an_experiment(monkeypatch):
    spans = InMemorySpanExporter()
    monkeypatch.setattr(langfuse_evals, "langfuse", Langfuse(public_key="run", secret_key="run", span_exporter=spans))
    saved = json.loads(Path("evals/2026-12-26_1054.json").read_text(encoding="utf-8"))
    items = [{"input": r["text"], "expected_output": r["expect"], "metadata": {"request": r["id"]}} for r in saved]
    langfuse_evals.upload("first run", saved, items)
    assert len({s.context.trace_id for s in spans.get_finished_spans()}) == 40
    passed = [e.value for r in saved for e in langfuse_evals.scores(r) if e.name == "task_success"]
    assert sum(passed) == 35  # the same as the report
