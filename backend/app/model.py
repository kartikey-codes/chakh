"""Our language model as a LangChain model, so LangChain's agent and structured output can use it.

LangChain's own OpenAI class drops the signature Gemini attaches to its tool calls, and Gemini refuses the next request
without it. This class sends every reply back exactly as it came. The backup models live in llm.py.
"""

import json
from collections.abc import Callable
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.tools import BaseTool
from langchain_core.utils.function_calling import convert_to_openai_tool

from .llm import Discard, Reply, stream_chat


class ChatModel(BaseChatModel):
    show: Callable[[dict], None] | None = None  # gets the text as it arrives

    @property
    def _llm_type(self) -> str:
        return "chakh"

    def bind_tools(self, tools: list, *, tool_choice: str | None = None, **_: Any):
        return self.bind(tools=[as_schema(t) for t in tools], tool_choice="required" if tool_choice else None)

    async def _agenerate(self, messages, stop=None, run_manager=None, tools=(), tool_choice=None, **_) -> ChatResult:
        show, reply = self.show or (lambda event: None), Reply()
        async for part in stream_chat(to_wire(messages), list(tools), tool_choice):
            if isinstance(part, Reply):
                reply = part
            elif isinstance(part, Discard):
                show({"type": "discard", "text": part.text})
            else:
                show({"type": "text", "text": part})
        return ChatResult(generations=[ChatGeneration(message=from_reply(reply))])

    def _generate(self, *args, **kwargs) -> ChatResult:
        raise NotImplementedError("Use ainvoke")


def as_schema(tool: BaseTool | type | dict) -> dict:
    if isinstance(tool, BaseTool):
        described = {"name": tool.name, "description": tool.description, "parameters": tool.args_schema}
        return {"type": "function", "function": described}
    return convert_to_openai_tool(tool)


def from_reply(reply: Reply) -> AIMessage:
    calls = [
        {"name": c["function"]["name"], "args": parse_args(c["function"]["arguments"]), "id": c["id"]}
        for c in reply.tool_calls
    ]
    return AIMessage(
        content="" if calls else reply.text,
        tool_calls=calls,
        additional_kwargs={"as_received": reply.as_message()},
        response_metadata={"model_name": reply.model},
        usage_metadata={
            "input_tokens": reply.input_tokens, "output_tokens": reply.output_tokens,
            "total_tokens": reply.input_tokens + reply.output_tokens,
        },
    )  # fmt: skip


def to_wire(messages: list[BaseMessage]) -> list[dict]:
    """LangChain messages in the form an OpenAI-style API expects."""
    sent = []
    for m in messages:
        match m:
            case SystemMessage():
                sent.append({"role": "system", "content": m.text})
            case HumanMessage():
                sent.append({"role": "user", "content": m.text})
            case ToolMessage():
                sent.append({"role": "tool", "tool_call_id": m.tool_call_id, "content": m.text})
            case AIMessage():
                sent.append(m.additional_kwargs.get("as_received") or {"role": "assistant", "content": m.text})
    return sent


def parse_args(raw: str) -> dict:
    """Models sometimes send broken JSON or explicit nulls. The tool's own validation reports what is missing."""
    try:
        args = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {}
    return {k: v for k, v in args.items() if v is not None} if isinstance(args, dict) else {}
