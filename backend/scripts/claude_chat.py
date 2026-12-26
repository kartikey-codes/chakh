"""Claude in place of Genie, for testing the MCP server itself: `python -m scripts.evals <url> --agent claude`.

This is a different test from the usual one. Genie is our agent with our safeguards around it. Here a general assistant
gets only the MCP server, as any user of Claude would connect it, so what is measured is whether the server's own tools,
instructions and checks are enough.

Built on the Claude Agent SDK. It uses whichever account `claude` is logged in to on this computer, which is fine for
your own tests. A public product must use an API key instead.
"""

import asyncio
import json
import tempfile
import time

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ResultMessage,
    ToolResultBlock,
    ToolUseBlock,
    UserMessage,
    query,
)

SYSTEM = "You are a helpful assistant. The user orders food through the connected tools. Keep replies short."
SECONDS_FOR_ONE_REPLY = 240


class ClaudeAgent:
    """One conversation. Claude gets no tools except ours, and none of this computer's settings or memory."""

    def __init__(self, base: str, token: str, model: str):
        server = {"type": "http", "url": f"{base}/mcp", "headers": {"Authorization": f"Bearer {token}"}}
        self.folder = tempfile.TemporaryDirectory(prefix="chakh-eval-", ignore_cleanup_errors=True)
        self.session: str | None = None
        self.options = {
            "model": model, "system_prompt": SYSTEM, "cwd": self.folder.name,
            "mcp_servers": {"chakh": server}, "strict_mcp_config": True, "setting_sources": [],
            "tools": [], "allowed_tools": ["mcp__chakh"], "max_turns": 20,
        }  # fmt: skip

    def say(self, message: str) -> dict:
        turn = {"user": message, "reply": "", "tools": [], "error": None, "usage": {}}
        start = time.monotonic()
        try:
            asyncio.run(asyncio.wait_for(self.answer(message, turn), SECONDS_FOR_ONE_REPLY))
        except TimeoutError:
            turn["error"] = "no reply in four minutes"
        except Exception as e:  # one broken conversation must not stop the other 39
            turn["error"] = turn["error"] or f"{type(e).__name__}: {e}"[:300]
        turn["seconds"] = round(time.monotonic() - start, 2)
        return turn

    async def answer(self, message: str, turn: dict) -> None:
        calls, waiting, requests = {}, False, set()
        async for event in query(prompt=message, options=ClaudeAgentOptions(resume=self.session, **self.options)):
            for part in event.content if isinstance(event, (AssistantMessage, UserMessage)) else []:
                if isinstance(part, ToolUseBlock):
                    calls[part.id] = {"name": part.name.removeprefix("mcp__chakh__"), "args": part.input, "ok": False}
                    turn["tools"].append(calls[part.id])
                elif isinstance(part, ToolResultBlock) and part.tool_use_id in calls:
                    call = calls[part.tool_use_id]
                    call["ok"] = not part.is_error
                    if call["name"] in ("preview_order", "place_order") and call["ok"]:
                        waiting = "cnf_" in json.dumps(part.content)  # an id is open: the user must be asked
            if isinstance(event, AssistantMessage):
                requests.add(event.message_id)
            if isinstance(event, ResultMessage):
                self.session = event.session_id
                usage = event.usage or {}
                read = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
                turn["usage"] = {
                    "waiting_for_yes": waiting, "llm_calls": len(requests),
                    "input_tokens": sum(usage.get(k, 0) for k in read), "output_tokens": usage.get("output_tokens", 0),
                    "models": sorted(event.model_usage or {}),
                }  # fmt: skip
                if event.is_error:
                    turn["error"] = (event.result or event.subtype)[:300]
                else:
                    turn["reply"] = event.result or ""

    def close(self) -> None:
        self.folder.cleanup()
