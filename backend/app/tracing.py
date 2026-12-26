"""Optional tracing with Langfuse: see each reply as a tree of model calls and tool calls.

Without keys this does nothing and sends nothing, so no other file needs to check whether it is on.
The MCP SDK adds the server's side of each tool call to the same trace by itself.
"""

from collections.abc import Iterator
from contextlib import contextmanager

from langfuse import Langfuse, propagate_attributes

from .config import settings

langfuse = Langfuse(
    public_key=settings.langfuse_public_key or "off",
    secret_key=settings.langfuse_secret_key or "off",
    base_url=settings.langfuse_base_url,
    tracing_enabled=bool(settings.langfuse_public_key and settings.langfuse_secret_key),
)


class TurnTrace:
    """One user message and everything Genie did about it."""

    def __init__(self, user_id: int, message: str):
        # Users are labelled by number, never email. The chat itself, with any address in a preview, is recorded.
        self.who = {"user_id": str(user_id), "session_id": f"chat-{user_id}", "trace_name": "genie-turn"}
        with propagate_attributes(**self.who):
            self.root = langfuse.start_observation(as_type="agent", name="genie-turn", input=message)

    @property
    def trace_id(self) -> str | None:
        """Lets the eval script attach its scores. None when tracing is off."""
        return self.root.trace_id if settings.langfuse_public_key else None

    def model_call(self, messages: list[dict]):
        """Call .update(output=...) and .end() on the result."""
        with propagate_attributes(**self.who):
            return self.root.start_observation(
                as_type="generation", name="model", model=settings.llm_model, input=messages
            )

    @contextmanager
    def tool_call(self, name: str, args: dict) -> Iterator:
        with (
            propagate_attributes(**self.who),
            self.root.start_as_current_observation(as_type="tool", name=name, input=args) as span,
        ):
            yield span

    def end(self, reply: str, error: str | None = None) -> None:
        self.root.update(output=reply, **({"level": "ERROR", "status_message": error} if error else {}))
        self.root.end()
