"""Talks to the language model. Any service with an OpenAI-style chat API works: Gemini, Groq, OpenRouter, Ollama."""

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

import httpx2

from .config import settings

log = logging.getLogger(__name__)
FIRST_RETRY_SECONDS = 5


class LLMError(Exception):
    """The model could not answer. The message is safe to show to the user."""


@dataclass
class Reply:
    """One finished model message, in the exact form it must be sent back."""

    text: str = ""
    tool_calls: list[dict] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0

    def as_message(self) -> dict:
        # Gemini rejects a message that has both tool calls and text, so tool calls win.
        if self.tool_calls:
            calls = [{k: v for k, v in call.items() if k != "_index"} for call in self.tool_calls]
            return {"role": "assistant", "tool_calls": calls}
        return {"role": "assistant", "content": self.text}


async def stream_chat(messages: list[dict], tools: list[dict]) -> AsyncIterator[str | Reply]:
    """Yields pieces of text as they arrive, then one Reply."""
    if not settings.llm_api_key:
        raise LLMError("Genie has no language model yet. Set LLM_API_KEY on the server.")
    body = {
        "model": settings.llm_model,
        "messages": messages,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    if tools:
        body["tools"] = tools
    headers = {"Authorization": f"Bearer {settings.llm_api_key}"}
    url = settings.llm_base_url.rstrip("/") + "/chat/completions"

    async with httpx2.AsyncClient(timeout=60) as http:
        for attempt in range(4):
            try:
                async with http.stream("POST", url, json=body, headers=headers) as response:
                    if response.status_code == 200:
                        reply = Reply()
                        async for line in response.aiter_lines():
                            if text := read_line(line, reply):
                                yield text
                        yield reply
                        return
                    detail = (await response.aread()).decode(errors="replace")[:500]
            except httpx2.RequestError as e:
                raise LLMError("The assistant's connection dropped. Please try again.") from e
            if response.status_code not in (429, 500, 502, 503) or attempt == 3:
                break
            await asyncio.sleep(FIRST_RETRY_SECONDS * 2**attempt)  # 5, 10, 20 seconds
    log.error("Model error %s: %s", response.status_code, detail)  # for the server log, never the user
    if response.status_code == 429:
        raise LLMError("The assistant is busy right now. Please try again in a minute.")
    raise LLMError("The assistant is not available right now.")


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
