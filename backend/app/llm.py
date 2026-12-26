"""Talks to the language model. Any service with an OpenAI-style chat API works: Gemini, Groq, OpenRouter, Ollama."""

import asyncio
import json
import logging
import re
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

import httpx2

from .config import settings

log = logging.getLogger(__name__)
FIRST_RETRY_SECONDS = 5
ATTEMPTS = 5
SILENCE_SECONDS = 12  # a healthy model starts answering in 1 to 3
_resting: dict[str, float] = {}  # models in trouble, and when to try them again


class LLMError(Exception):
    """The model could not answer. The message is safe to show to the user."""


@dataclass
class Reply:
    """One finished model message, in the exact form it must be sent back."""

    text: str = ""
    tool_calls: list[dict] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    model: str = ""
    finished: bool = False  # a stream can end early without any error

    def as_message(self) -> dict:
        # Gemini rejects a message that has both tool calls and text, so tool calls win.
        if self.tool_calls:
            calls = [{k: v for k, v in call.items() if k != "_index"} for call in self.tool_calls]
            return {"role": "assistant", "tool_calls": calls}
        return {"role": "assistant", "content": self.text}


@dataclass
class Discard:
    """The stream broke off after this text. It will be asked again, so the text must be taken back."""

    text: str


async def stream_chat(messages: list[dict], tools: list[dict]) -> AsyncIterator[str | Discard | Reply]:
    """Yields pieces of text as they arrive, then one Reply. If a model fails, the next one is asked."""
    if not settings.llm_models:
        raise LLMError("Genie has no language model yet. Set LLM_API_KEY on the server.")
    body = {"stream": True, "stream_options": {"include_usage": True}}
    if tools:
        body["tools"] = tools
    models = [m for m in settings.llm_models if _resting.get(m[2], 0) < time.monotonic()] or settings.llm_models
    problem = ""

    async with httpx2.AsyncClient(timeout=SILENCE_SECONDS) as http:
        for attempt in range(ATTEMPTS):
            if attempt and attempt % len(models) == 0:  # every model has failed, so give them a moment
                await asyncio.sleep(FIRST_RETRY_SECONDS * 2 ** (attempt // len(models) - 1))
            base_url, key, model = models[attempt % len(models)]
            reply, headers = Reply(model=model), {"Authorization": f"Bearer {key}"}
            request = {"model": model, "messages": messages_for(base_url, messages), **body}
            try:
                async with http.stream(
                    "POST", f"{base_url}/chat/completions", json=request, headers=headers
                ) as response:
                    if response.status_code == 200:
                        async for line in response.aiter_lines():
                            if text := read_line(line, reply):
                                yield text
                        if reply.finished:
                            yield reply
                            return
                        problem = "cut off"
                    else:
                        problem = str(response.status_code)
                        detail = (await response.aread()).decode(errors="replace")
                        log.warning("%s answered %s: %s", reply.model, problem, detail[:300])  # never shown to users
                        if response.status_code in (429, 503):
                            _resting[reply.model] = time.monotonic() + rest_seconds(detail)
                        elif response.status_code < 500 and len(models) == 1:
                            break  # asking again can't fix a bad request
            except httpx2.RequestError as e:
                problem = "connection"
                _resting[reply.model] = time.monotonic() + 60
                log.warning("%s: %s", reply.model, type(e).__name__)
            if reply.text:
                yield Discard(reply.text)
    log.error("No model answered. Last problem: %s", problem)
    if problem == "429":
        raise LLMError("The assistant is busy right now. Please try again in a minute.")
    if problem in ("connection", "cut off"):
        raise LLMError("The assistant's connection dropped. Please try again.")
    raise LLMError("The assistant is not available right now.")


def messages_for(base_url: str, messages: list[dict]) -> list[dict]:
    """Gemini's signatures on tool calls mean nothing to another service, and some refuse unknown fields."""
    if "openrouter.ai" not in base_url:
        return messages
    return [
        {**m, "tool_calls": [{k: v for k, v in c.items() if k != "extra_content"} for c in m["tool_calls"]]}
        if m.get("tool_calls")
        else m
        for m in messages
    ]


def rest_seconds(detail: str) -> float:
    """How long to skip a model that is out of quota. Gemini says when to come back; look again within the hour."""
    said = re.search(r'"retryDelay":\s*"(\d+)', detail)
    return min(int(said[1]), 3600) if said else 30


def read_line(line: str, reply: Reply) -> str:
    """Add one line of the stream to `reply` and return any new text in it."""
    if not line.startswith("data:") or line.strip() == "data: [DONE]":
        return ""
    chunk = json.loads(line[5:])
    if usage := chunk.get("usage"):
        # Totals so far, not additions. Thinking tokens are billed but only show in the total.
        reply.input_tokens = usage.get("prompt_tokens", 0)
        reply.output_tokens = usage.get("total_tokens", 0) - reply.input_tokens
    if not chunk.get("choices"):
        return ""
    if chunk["choices"][0].get("finish_reason") in ("stop", "tool_calls", "function_call"):
        reply.finished = True
    delta = chunk["choices"][0].get("delta") or {}
    for part in delta.get("tool_calls") or []:
        add_tool_call_part(reply.tool_calls, part)
    text = delta.get("content") or ""
    reply.text += text
    return text


def add_tool_call_part(calls: list[dict], part: dict) -> None:
    """Some services send a call in pieces, joined by id or index. Gemini sends each one whole."""
    piece = part.get("function") or {}
    index = part.get("index")
    same = (part.get("id") in (None, "", calls[-1]["id"])) if calls else False
    if same and (index is None or index == calls[-1].get("_index")):
        calls[-1]["function"]["arguments"] += piece.get("arguments") or ""
        return
    call = {
        "id": part.get("id") or f"call_{len(calls)}",
        "type": "function",
        "function": {"name": piece.get("name", ""), "arguments": piece.get("arguments") or ""},
        "_index": index,
    }
    if "extra_content" in part:  # holds Gemini's thought signature, which must be sent back
        call["extra_content"] = part["extra_content"]
    calls.append(call)
