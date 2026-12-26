"""Claude Code in place of Genie, for evals of the MCP server itself: `python -m scripts.evals <url> --agent claude`.

This is a different test from the usual one. Genie is our agent with our safeguards around it. Here a general assistant
gets only the MCP server, as any user of Claude would connect it, so what is measured is whether the server's own tools,
instructions and checks are enough. It uses the Claude plan that `claude` is logged in to.
"""

import json
import os
import shutil
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

SYSTEM = "You are a helpful assistant. The user orders food through the connected tools. Keep replies short."


class ClaudeAgent:
    """One conversation. Claude gets no tools except ours, and none of this computer's settings or memory."""

    def __init__(self, base: str, token: str, model: str):
        self.folder = Path(tempfile.mkdtemp(prefix="chakh-eval-"))
        server = {"type": "http", "url": f"{base}/mcp", "headers": {"Authorization": f"Bearer {token}"}}
        (self.folder / "mcp.json").write_text(json.dumps({"mcpServers": {"chakh": server}}), encoding="utf-8")
        self.session, self.model, self.started = str(uuid.uuid4()), model, False

    def say(self, message: str) -> dict:
        turn = {"user": message, "reply": "", "tools": [], "error": None, "usage": {}}
        start = time.monotonic()
        command = [
            shutil.which("claude"), "-p", "--output-format", "stream-json", "--verbose", "--model", self.model,
            "--system-prompt", SYSTEM, "--tools", "", "--mcp-config", "mcp.json", "--strict-mcp-config",
            "--setting-sources", "", "--allowedTools", "mcp__chakh",
            *(["--resume", self.session] if self.started else ["--session-id", self.session]),
        ]  # fmt: skip
        env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE")}
        try:
            done = subprocess.run(
                command, input=message, capture_output=True, text=True, encoding="utf-8", cwd=self.folder, env=env,
                timeout=240,
            )  # fmt: skip
            read_events(done.stdout, turn)
            if not turn["reply"] and not turn["error"]:
                turn["error"] = done.stderr[-300:] or "no reply"
        except subprocess.TimeoutExpired:
            turn["error"] = "no reply in four minutes"
        self.started = True
        turn["seconds"] = round(time.monotonic() - start, 2)
        return turn

    def close(self) -> None:
        shutil.rmtree(self.folder, ignore_errors=True)  # it held the token


def read_events(output: str, turn: dict) -> None:
    calls, waiting, requests = {}, False, set()
    for line in output.splitlines():
        if not line.startswith("{"):
            continue
        event = json.loads(line)
        parts = (event.get("message") or {}).get("content") or []
        for part in parts if isinstance(parts, list) else []:
            if part.get("type") == "tool_use":
                calls[part["id"]] = {"name": part["name"].removeprefix("mcp__chakh__"), "args": part["input"]}
                turn["tools"].append(calls[part["id"]])
            elif part.get("type") == "tool_result" and part.get("tool_use_id") in calls:
                call, text = calls[part["tool_use_id"]], json.dumps(part.get("content"))
                call["ok"] = not part.get("is_error")
                if call["name"] in ("preview_order", "place_order") and call["ok"]:
                    waiting = "cnf_" in text  # a confirmation id is open: the user must be asked
        if event.get("type") == "assistant":
            requests.add(event["message"].get("id"))
        if event.get("type") == "result":
            usage = event.get("usage") or {}
            read = [usage.get(k, 0) for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")]
            turn["usage"] = {
                "waiting_for_yes": waiting, "llm_calls": len(requests), "input_tokens": sum(read),
                "output_tokens": usage.get("output_tokens", 0), "models": sorted(event.get("modelUsage") or {}),
            }  # fmt: skip
            if event.get("is_error"):
                turn["error"] = str(event.get("result"))[:300]
            else:
                turn["reply"] = event.get("result") or ""
