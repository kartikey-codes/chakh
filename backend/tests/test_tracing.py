from langfuse import Langfuse
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from app import tracing
from app.config import settings
from tests.fake_model import call
from tests.test_agent import say


def test_off_without_keys(new_user, model):
    model.script = ["Hello"]
    assert say(new_user(), "hi")[-1]["trace_id"] is None


def test_one_trace_holds_model_mcp_client_and_mcp_server(new_user, model, monkeypatch):
    spans = InMemorySpanExporter()
    monkeypatch.setattr(settings, "langfuse_public_key", "test")
    monkeypatch.setattr(tracing, "langfuse", Langfuse(public_key="test", secret_key="test", span_exporter=spans))
    user = new_user()
    model.script = [[call("add_to_cart", dish_id="D0001")], [call("place_order", confirmation_id="x")], "Done"]
    done = say(user, "a dosa")[-1]
    tracing.langfuse.flush()

    ours = [s for s in spans.get_finished_spans() if format(s.context.trace_id, "032x") == done["trace_id"]]
    names = [s.name for s in ours]
    assert names.count("model") == 3 and "genie-turn" in names
    assert "add_to_cart" in names and "tools/call add_to_cart" in names  # the client's side and the server's
    assert "tools/call place_order" not in names  # stopped by the yes gate before reaching the server
