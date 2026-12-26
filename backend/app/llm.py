"""Talks to the language model through the OpenAI SDK.

Any service with an OpenAI-style chat API works: Gemini, Groq, OpenRouter, Ollama. If one fails, the next is asked.
"""

import asyncio
import logging
import re
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

from openai import APIError, APIStatusError, AsyncOpenAI

from .config import settings

log = logging.getLogger(__name__)
FIRST_RETRY_SECONDS = 5
ATTEMPTS = 5
SILENCE_SECONDS = 12  # a healthy model starts answering in 1 to 3
# OpenRouter sets credit aside for the longest possible reply. Without a cap, a few users at once used up all of it.
OPENROUTER_MAX_TOKENS = 4000
UNSIGNED = {"google": {"thought_signature": "skip_thought_signature_validator"}}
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


async def stream_chat(
    messages: list[dict], tools: list[dict], tool_choice: str | None = None
) -> AsyncIterator[str | Discard | Reply]:
    """Yields pieces of text as they arrive, then one Reply. If a model fails, the next one is asked."""
    if not settings.llm_models:
        raise LLMError("Genie has no language model yet. Set LLM_API_KEY on the server.")
    options = {"tools": tools} if tools else {}
    if tool_choice:
        options["tool_choice"] = tool_choice
    models = [m for m in settings.llm_models if _resting.get(m[2], 0) < time.monotonic()] or settings.llm_models
    problem = ""

    for attempt in range(ATTEMPTS):
        if attempt and attempt % len(models) == 0:  # every model has failed, so give them a moment
            await asyncio.sleep(FIRST_RETRY_SECONDS * 2 ** (attempt // len(models) - 1))
        base_url, key, model = models[attempt % len(models)]
        reply = Reply(model=model)
        cap = {"max_tokens": OPENROUTER_MAX_TOKENS} if "openrouter.ai" in base_url else {}
        # The SDK would retry the same model. Moving on to the next one is faster.
        async with AsyncOpenAI(api_key=key, base_url=base_url, timeout=SILENCE_SECONDS, max_retries=0) as service:
            try:
                stream = await service.chat.completions.create(
                    model=model, messages=messages_for(base_url, messages), stream=True,
                    stream_options={"include_usage": True}, **options, **cap,
                )  # fmt: skip
                async for chunk in stream:
                    if text := read_chunk(chunk.model_dump(exclude_unset=True), reply):
                        yield text
                if reply.finished:
                    yield reply
                    return
                problem = "cut off"
            except APIStatusError as e:
                problem, detail = str(e.status_code), e.response.text
                log.warning("%s answered %s: %s", model, problem, detail[:300])  # never shown to users
                if e.status_code in (402, 429, 503):  # 402: no credit left
                    _resting[model] = time.monotonic() + rest_seconds(detail)
                elif e.status_code < 500 and len(models) == 1:
                    break  # asking again can't fix a bad request
            except APIError as e:  # no connection, silence, or an error in the middle of a reply
                problem = "connection"
                _resting[model] = time.monotonic() + 60
                log.warning("%s: %s", model, type(e).__name__)
        if reply.text:
            yield Discard(reply.text)
    log.error("No model answered. Last problem: %s", problem)
    if problem == "429":
        raise LLMError("The assistant is busy right now. Please try again in a minute.")
    if problem in ("connection", "cut off"):
        raise LLMError("The assistant's connection dropped. Please try again.")
    raise LLMError("The assistant is not available right now.")


def messages_for(base_url: str, messages: list[dict]) -> list[dict]:
    """Make the tool calls of one service acceptable to another, because a backup can take over in mid-reply.

    Gemini refuses a call without its signature, so a call another model made gets Gemini's own placeholder for that.
    To OpenRouter a signature means nothing, and some services behind it refuse unknown fields.
    """

    def fixed(call: dict, first: bool) -> dict:
        if "openrouter.ai" in base_url:
            return {k: v for k, v in call.items() if k != "extra_content"}
        return {
            **({"extra_content": UNSIGNED} if first and "googleapis.com" in base_url else {}),
            **call,
        }  # only the first of several is signed

    return [
        {**m, "tool_calls": [fixed(c, i == 0) for i, c in enumerate(m["tool_calls"])]} if m.get("tool_calls") else m
        for m in messages
    ]


def rest_seconds(detail: str) -> float:
    """How long to skip a model that is out of quota. Gemini says when to come back; look again within the hour."""
    said = re.search(r'"retryDelay":\s*"(\d+)', detail)
    return min(int(said[1]), 3600) if said else 30


def read_chunk(chunk: dict, reply: Reply) -> str:
    """Add one piece of the stream to `reply` and return any new text in it."""
    if usage := chunk.get("usage"):
        # Totals so far, not additions. Thinking tokens are billed but only show in the total.
        reply.input_tokens = usage.get("prompt_tokens") or 0
        reply.output_tokens = (usage.get("total_tokens") or 0) - reply.input_tokens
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
