"""Optional tracing with Langfuse: see each reply as a tree of model calls and tool calls.

Recorded: every chat message, every MCP tool call from any assistant, and what people do in the app (search, cart,
preview, order). Sign-in, profile and the app's own polling are not. Addresses, emails and phone numbers are hidden
before anything is sent. Without keys this does nothing, so no other file needs to check whether it is on.
"""

import logging
import os
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime
from functools import wraps
from typing import Any
from zoneinfo import ZoneInfo

from langfuse import Langfuse, propagate_attributes
from langfuse.span_filter import is_default_export_span
from langfuse.types import MaskOtelSpansParams, MaskOtelSpansResult, OtelSpanPatch
from mcp.server.auth.middleware.auth_context import get_access_token
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.trace import get_current_span

from .config import settings

log = logging.getLogger(__name__)
PRIVATE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+|(?<![\w-])(?:\+?91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}(?![\w-])")
ADDRESS_IN_JSON = re.compile(r'(\\*\w*address\\*":\s*(\\*)").*?(?=(?<!\\)\2")')
FREE_TEXT = ("langfuse.observation.input", "langfuse.observation.output", "langfuse.observation.status_message")


def hide(text: str) -> str:
    """Take out addresses, emails and phone numbers."""
    return PRIVATE.sub("[private]", ADDRESS_IN_JSON.sub(r"\1[address]", text))


def hide_in_spans(*, params: MaskOtelSpansParams) -> MaskOtelSpansResult:
    """Runs on everything just before it is sent, whoever recorded it."""
    patches = {}
    for key, span in params.spans.items():
        hidden = {k: hide(v) for k, v in span.attributes.items() if k.startswith(FREE_TEXT) and isinstance(v, str)}
        if changed := {k: v for k, v in hidden.items() if v != span.attributes[k]}:
            patches[key] = OtelSpanPatch(set_attributes=changed)
    return MaskOtelSpansResult(span_patches=patches)


genie_is_at_work: set[int] = set()  # trace ids of the replies being written now


def worth_sending(span: ReadableSpan) -> bool:
    """Genie records its own tool calls, so the MCP server's record of the same call would only repeat them."""
    repeated = "mcp.method.name" in (span.attributes or {}) and span.context.trace_id in genie_is_at_work
    return is_default_export_span(span) and not repeated


langfuse = Langfuse(
    public_key=settings.langfuse_public_key or "off",
    secret_key=settings.langfuse_secret_key or "off",
    base_url=settings.langfuse_base_url,
    tracing_enabled=bool(settings.langfuse_public_key and settings.langfuse_secret_key),
    environment="live" if settings.is_https else "local",
    release=os.environ.get("RENDER_GIT_COMMIT"),
    mask_otel_spans=hide_in_spans,
    should_export_span=worth_sending,
)


# What kind of step a tool is. Langfuse draws and filters each kind differently.
LOOKUPS = {"search_restaurants", "get_menu", "suggest_dishes", "suggestions"}


def kind_of(tool: str) -> str:
    return "retriever" if tool in LOOKUPS else "tool"


class TurnTrace:
    """One user message and everything Genie did about it."""

    def __init__(self, user_id: int, message: str, chat_id: str, address: str = ""):
        self.address = address  # Genie repeats it in plain words, so it must be known to be hidden
        # One session is one conversation, so Langfuse can replay it from the first message. Users are only a number.
        self.who = {"user_id": str(user_id), "session_id": f"chat-{chat_id}", "trace_name": "genie-turn"}
        with propagate_attributes(**self.who):
            self.root = langfuse.start_observation(as_type="agent", name="genie-turn", input=self.clean(message))
        genie_is_at_work.add(int(self.root.trace_id, 16))

    def clean(self, data: Any) -> Any:
        """The user's address is hidden here, in any wording. The other private details are hidden on sending."""
        if isinstance(data, str):
            return data.replace(self.address, "[address]") if self.address else data
        if isinstance(data, dict):
            return {k: self.clean(v) for k, v in data.items()}
        return [self.clean(v) for v in data] if isinstance(data, list) else data

    @property
    def trace_id(self) -> str | None:
        """Lets the eval script attach its scores. None when tracing is off."""
        return self.root.trace_id if settings.langfuse_public_key else None

    def model_call(self, messages: list[dict], tools: list[str], name: str = "generate-reply", prompt=None):
        """Call .update(output=...) and .end() on the result."""
        with propagate_attributes(**self.who):
            return self.root.start_observation(
                as_type="generation",
                name=name,
                model=settings.llm_model,
                input=self.clean(messages),
                metadata={"tools_offered": tools},
                prompt=prompt,  # which version of the prompt this was
            )

    @contextmanager
    def tool_call(self, name: str, args: dict) -> Iterator:
        with (
            propagate_attributes(**self.who),
            self.root.start_as_current_observation(as_type=kind_of(name), name=name, input=self.clean(args)) as span,
        ):
            yield span

    def end(self, reply: str, error: str | None = None) -> None:
        self.root.update(output=self.clean(reply), **({"level": "ERROR", "status_message": error} if error else {}))
        self.root.end()
        genie_is_at_work.discard(int(self.root.trace_id, 16))


BAD_REPLIES = "chakh-bad-replies"


def save_feedback(trace_id: str, liked: bool, before: list[dict], address: str) -> None:
    """Score the reply. For a bad one, also keep the conversation before it, to test the next version with.

    The right answer is left for a person to fill in, in Langfuse.
    """
    langfuse.create_score(
        name="user_thumbs", value=float(liked), data_type="BOOLEAN", trace_id=trace_id, score_id=f"thumbs-{trace_id}"
    )
    if liked:
        return
    # Datasets aren't covered by hide_in_spans.
    said = [{**m, "text": hide(m["text"].replace(address, "[address]") if address else m["text"])} for m in before]
    try:
        langfuse.create_dataset(name=BAD_REPLIES, description="Conversations whose next reply got a thumbs down")
        langfuse.create_dataset_item(
            dataset_name=BAD_REPLIES, id=f"thumbs-{trace_id}", input={"conversation": said}, source_trace_id=trace_id
        )
    except Exception as e:  # Langfuse being down must not matter to anyone
        log.warning("Bad reply not kept: %s", type(e).__name__)


def recorded(action: Callable) -> Callable:
    """Record one MCP tool or app action: who, with what, and what came back, including refusals.

    The MCP SDK already opens a span for each call from another assistant, so that one is filled in. An app action
    gets a new trace. Neither has a conversation id: our MCP server keeps no sessions, and the app is just buttons. So
    their session is one user's day. Genie's own calls are recorded by TurnTrace.
    """
    name = action.__name__

    @wraps(action)
    def run(**args):
        given = {k: v for k, v in args.items() if k not in ("user", "db") and v not in (None, [], False)}
        if "user" in args:
            with (
                who("app", args["user"].id),
                langfuse.start_as_current_observation(as_type=kind_of(name), name=name) as own,
            ):
                return watch(own.update, given, args)
        span = get_current_span()
        if not span.is_recording() or span.get_span_context().trace_id in genie_is_at_work:
            return action(**args)
        span.set_attribute("langfuse.observation.type", kind_of(name))
        with who("mcp", get_access_token().subject):
            return watch(langfuse.update_current_span, given, args)

    def who(source: str, user_id: int | str):
        day = datetime.now(ZoneInfo("Asia/Kolkata")).date()
        return propagate_attributes(
            user_id=str(user_id), session_id=f"{source}-{user_id}-{day}", trace_name=f"{source}: {name}"
        )

    def watch(update: Callable, given: dict, args: dict):
        try:
            result = action(**args)
        except Exception as e:
            update(input=given, output=str(e), level="WARNING")
            raise
        update(input=given, output=result)
        return result

    return run
