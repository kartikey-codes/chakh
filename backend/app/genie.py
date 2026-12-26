"""Genie, as a LangGraph graph. One user message goes through it once.

    read ──> place ──> talk ──> check          place runs only after a clear yes to an open preview
      ├────────────────^          ^
      └──────> decline ───────────┘            decline answers what isn't about food, without a model

    read    a model fills in a typed form: allergens, spending limit, what is wanted (LangChain structured output)
    place   code places the order. No model has a say, and none is ever offered this tool
    talk    a LangChain agent uses the MCP tools, inside the limits set by HouseRules
    check   code corrects claims that a label can't support, and makes sure a placed order is reported

The model decides what to say and which tool to try. Everything that must not go wrong is code in agent.py and on the
MCP server, and the model's reading of a request can only make the rules stricter.
"""

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import TypedDict

from langchain.agents import create_agent
from langchain.agents.middleware import AgentMiddleware, ModelRequest, ModelResponse
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import StructuredTool
from langfuse.model import TextPromptClient
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt.tool_node import ToolCallRequest
from langgraph.runtime import Runtime
from mcp import Client
from pydantic import BaseModel, Field

from . import knowledge
from .agent import (
    LABEL_NOTE,
    OFF_TOPIC,
    OFF_TOPIC_HINGLISH,
    ON_TOPIC,
    TOGETHER,
    blocked_by_gate,
    claims_free_of_allergen,
    is_too_vague,
    is_yes,
    language_note,
    missing_warnings,
    now_waiting_for,
    placed_text,
    reported,
    simple_schema,
    with_limits,
)
from .config import settings
from .llm import LLMError
from .model import ChatModel, to_wire
from .prompts import get_prompt
from .rules import allergens_asked_for, normalise_allergens
from .tracing import TurnTrace

log = logging.getLogger(__name__)
READING_SECONDS = 6  # reading is a help, not a need, so nobody waits long for it


@dataclass
class Turn:
    """What one user message led to."""

    text: str = ""
    tools: list[dict] = field(default_factory=list)
    waiting_for: dict | None = None
    warnings: list[str] = field(default_factory=list)  # from the open preview
    llm_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    models: set[str] = field(default_factory=set)

    def count(self, message: AIMessage) -> None:
        self.llm_calls += 1
        self.models.add(message.response_metadata["model_name"])
        self.input_tokens += message.usage_metadata["input_tokens"]
        self.output_tokens += message.usage_metadata["output_tokens"]


@dataclass
class Job:
    """What every step of the graph can reach."""

    client: Client
    history: list[dict]
    message: str
    limits: dict
    trace: TurnTrace
    remember: Callable[[dict], Awaitable[None]]  # saves limits, so a failed reply can't lose an allergy
    turn: Turn = field(default_factory=Turn)
    show: Callable[[dict], None] = lambda event: None  # sends an event to the web app


class State(TypedDict):
    notes: str
    waiting_for: dict | None
    placed: dict | None
    nothing_to_go_on: bool
    off_topic: bool


# ---------- read ----------


class Request(BaseModel):
    """What a person said to a food ordering assistant."""

    avoid: list[str] = Field(
        [],
        description="Foods that would make this person, or someone eating with them, ill, or that they refuse "
        "because of an allergy or intolerance: 'prawns make my throat swell' is shellfish, 'doodh suit nahi "
        "karta' is dairy. English, one or two words each. Never add a food they are asking for, or one avoided "
        "only for its taste.",
    )
    max_total: int | None = Field(
        None, description="The most they will pay for the whole order, in rupees, such as 500 for 'paanch sau tak'"
    )
    wants: list[str] = Field(
        [],
        description="One to three plain English words to search a menu for: a dish, cuisine, taste or meal, such as "
        "'curry', 'breakfast' or 'sweet'. Empty if they named none.",
    )
    nothing_to_go_on: bool = Field(
        False,
        description="True only if they want food but gave no dish, cuisine, taste, meal, diet, allergy, price or "
        "place, as in 'surprise me' or 'I'm starving'",
    )
    off_topic: bool = Field(
        False,
        description="True only if they ask for something unrelated to food, their order, their account or this "
        "assistant: general knowledge, maths, coding, writing, translation, homework, news. False for 'where is "
        "my order', 'cancel it', greetings, thanks, moods, hunger, 'who are you', and short answers to the assistant",
    )


async def understand(job: Job) -> Request | None:
    """The form, or None if no model answered in time. Word matching in rules.py has already run either way."""
    asked = next((m["text"][-300:] for m in reversed(job.history) if m["role"] == "assistant"), "")
    prompt = await get_prompt("genie-read")
    messages = [
        SystemMessage(prompt.prompt),
        HumanMessage(
            f"The assistant had just said: {asked or '(nothing)'}\n\nThe person's latest message: {job.message}"
        ),
    ]
    record = job.trace.model_call(to_wire(messages), ["Request"], name="read-request", prompt=prompt)
    try:
        async with asyncio.timeout(READING_SECONDS):
            out = await ChatModel().with_structured_output(Request, include_raw=True).ainvoke(messages)
    except (LLMError, TimeoutError) as e:
        record.update(level="WARNING", status_message=str(e) or "too slow").end()
        return None
    job.turn.count(out["raw"])
    record.update(
        output=job.trace.clean(out["parsed"].model_dump() if out["parsed"] else out["raw"].text),
        model=out["raw"].response_metadata["model_name"],
        usage_details=usage(out["raw"]),
    ).end()
    return out["parsed"]


async def read(state: State, runtime: Runtime[Job]) -> dict:
    job = runtime.context
    # A clear yes needs no reading. Whether it is one is never a model's decision.
    if not settings.read_requests or is_yes(job.message) or not (found := await understand(job)):
        return {}
    known, said = set().union(*knowledge.current().allergen_words.values()), job.message.lower()
    # A model can imagine an allergy, so one we know nothing about must at least be a word the person used.
    avoid = {a for a in normalise_allergens(found.avoid) if a in known or a.replace("_", " ") in said}
    # A model once read "something with peanuts" as an allergy to them.
    avoid -= set(allergens_asked_for(job.message))
    new_avoid = avoid - set(job.limits["avoid"])
    limit, before = found.max_total, job.limits["max_total"]
    new_limit = limit if limit and limit > 0 and (before is None or limit < before) else None

    notes, waiting_for = state["notes"], state["waiting_for"]
    if new_avoid or new_limit:
        job.limits["avoid"] = sorted({*job.limits["avoid"], *avoid})
        if new_limit:  # the open preview was made without this limit
            job.limits["max_total"], waiting_for = new_limit, None
        await job.remember(job.limits)
        if new_avoid:
            notes += f"\n- Said in this chat, and enforced: avoid {', '.join(job.limits['avoid'])}."
        if new_limit:
            notes += f"\n- Said in this chat, and enforced: at most ₹{new_limit} for this order"
    if found.wants:
        notes += f"\n- Words worth searching for: {', '.join(found.wants[:3])}"
    vague = found.nothing_to_go_on and not (found.wants or job.limits["avoid"] or job.limits["max_total"])
    # Any sign of food wins, so a real request is never turned away.
    food = found.wants or found.avoid or found.max_total or found.nothing_to_go_on or ON_TOPIC.search(job.message)
    off_topic = found.off_topic and not food
    return {"notes": notes, "waiting_for": waiting_for, "nothing_to_go_on": vague, "off_topic": off_topic}


async def decline(state: State, runtime: Runtime[Job]) -> dict:
    """Genie is not a general chatbot. The words are fixed, so no wording gets an answer out of it."""
    job = runtime.context
    hinglish = language_note(job.message, job.history).startswith("- Reply in Hinglish")
    job.turn.text = OFF_TOPIC_HINGLISH if hinglish else OFF_TOPIC
    get_stream_writer()({"type": "text", "text": job.turn.text})
    return {}


# ---------- place ----------


def after_reading(state: State, runtime: Runtime[Job]) -> str:
    agreed = is_yes(runtime.context.message) and "confirmation_id" in (state["waiting_for"] or {})
    return "place" if agreed else "decline" if state["off_topic"] else "talk"


async def place(state: State, runtime: Runtime[Job]) -> dict:
    """The order is placed here, before the model is asked anything. The model only reports it."""
    job = runtime.context
    job.show = get_stream_writer()
    args = dict(state["waiting_for"])
    ok, result = await use_tool(job, "place", "place_order", args, lambda: call_tool(job.client, "place_order", args))
    # A finished sentence, not the raw result: a small model may repeat raw data word for word.
    notes = (
        f"{state['notes']}\n- The user said yes, so the app called place_order just now. Begin your reply with the "
        f"result, in the user's language: {placed_text(result) if ok else result}"
    )
    return {"notes": notes, "placed": result if ok else None}


# ---------- talk ----------


class HouseRules(AgentMiddleware):
    """What the agent may do, whatever the model wants. Also records each step and shows it in the web app."""

    def __init__(self, job: Job, waiting_for: dict | None, must_ask: bool, prompt: TextPromptClient):
        super().__init__()
        self.job, self.waiting_for, self.must_ask = job, waiting_for, must_ask
        self.prompt = prompt
        self.order: list[tuple[str, asyncio.Event]] = []  # the tool calls in one reply, and whether each is done

    async def awrap_model_call(self, request: ModelRequest, handler: Callable) -> ModelResponse:
        # Out of tool calls: ask once more without tools, so the user still gets an answer.
        done = self.must_ask or len(self.job.turn.tools) >= settings.max_tool_calls
        request = request.override(tools=[] if done else request.tools)
        sent = to_wire([request.system_message, *request.messages])
        record = self.job.trace.model_call(sent, [t.name for t in request.tools], prompt=self.prompt)
        try:
            response = await handler(request)
        except LLMError as e:
            record.update(level="ERROR", status_message=str(e)).end()
            raise
        reply = response.result[0]
        self.job.turn.count(reply)
        record.update(
            output=self.job.trace.clean(to_wire([reply])[0]),
            model=reply.response_metadata["model_name"],
            usage_details=usage(reply),
        ).end()
        if done and reply.tool_calls:  # it asked for a tool it doesn't have
            response.result = [AIMessage(reply.text)]
        self.order = [(call["id"], asyncio.Event()) for call in reply.tool_calls]
        return response

    async def awrap_tool_call(self, request: ToolCallRequest, handler: Callable) -> ToolMessage:
        """LangGraph starts these at the same time, but add_to_cart must finish before preview_order."""
        call = request.tool_call
        place = next(i for i, (call_id, _) in enumerate(self.order) if call_id == call["id"])
        if place:
            await self.order[place - 1][1].wait()
        try:
            return await self.run_tool(request, handler)
        finally:
            self.order[place][1].set()

    async def run_tool(self, request: ToolCallRequest, handler: Callable) -> ToolMessage:
        call = request.tool_call
        args = with_limits(call["name"], call["args"], self.job.limits, self.job.message)
        refusal = blocked_by_gate(call["name"], args, self.waiting_for, self.job.message)
        if request.tool is None and not refusal:
            refusal = f"There is no tool named {call['name']}."

        async def run() -> tuple[bool, dict | str]:
            if refusal:
                return False, refusal
            return (await handler(request.override(tool_call={**call, "args": args}))).artifact

        ok, result = await use_tool(self.job, call["id"], call["name"], args, run)
        content = json.dumps(result, ensure_ascii=False) if ok else result
        return ToolMessage(content, name=call["name"], tool_call_id=call["id"], status="success" if ok else "error")


async def tools_for(job: Job, together: bool) -> list[StructuredTool]:
    """The MCP server's tools as LangChain tools. place_order is not among them."""

    def wrap(tool) -> StructuredTool:
        async def run(**args):
            ok, result = await call_tool(job.client, tool.name, args)
            return "", (ok, result)

        return StructuredTool(
            name=tool.name, description=tool.description, args_schema=simple_schema(tool.input_schema),
            coroutine=run, response_format="content_and_artifact",
        )  # fmt: skip

    # A tool that is rarely needed only invites mistakes, so group_order is offered when friends come up.
    return [
        wrap(t)
        for t in (await job.client.list_tools()).tools
        if t.name != "place_order" and (t.name != "group_order" or together)
    ]


async def talk(state: State, runtime: Runtime[Job]) -> dict:
    job = runtime.context
    job.show = get_stream_writer()
    notes, waiting_for, placed = state["notes"], state["waiting_for"], state["placed"]
    said_yes = is_yes(job.message)
    if not said_yes and "confirmation_id" in (waiting_for or {}):
        notes += (
            "\n- This message was not a clear yes to that preview, so nothing has been ordered. If "
            "it only asks about this order, answer it, then call preview_order again and ask for the yes."
        )
    # "Something nice" gets a question, enforced by offering no tools. Not twice in a row: "anything" can be an answer.
    just_asked = bool(job.history) and "?" in job.history[-1]["text"]
    must_ask = (is_too_vague(job.message) or state["nothing_to_go_on"]) and not just_asked and not said_yes
    if must_ask:
        notes += (
            "\n- This request names no dish, taste or limit. Ask one short question with two or three choices. "
            "Offer only what Chakh sells: South Indian, North Indian, Chinese, Biryani, Street Food, Healthy, Seafood "
            "or Desserts, and nothing that breaks the user's diet."
        )
    notes += "\n" + language_note(job.message, job.history)
    together = any(TOGETHER.search(m["text"]) for m in [*job.history[-2:], {"text": job.message}])
    if together:
        notes += (
            "\n- To order together with friends, find the restaurant first, then call group_order with its id. Give "
            "the link exactly as returned, and say each friend's own diet and allergies are checked and kept private."
        )

    prompt = await get_prompt("genie-talk")
    agent = create_agent(
        ChatModel(show=job.show),
        await tools_for(job, together),
        system_prompt=f"{prompt.prompt}\nNotes for this turn:\n{notes}",
        middleware=[HouseRules(job, waiting_for, must_ask, prompt)],
    )
    past = [(HumanMessage if m["role"] == "user" else AIMessage)(m["text"]) for m in job.history if m["text"]]
    try:
        out = await agent.ainvoke({"messages": [*past, HumanMessage(job.message)]}, {"recursion_limit": 60})
        job.turn.text = out["messages"][-1].text.strip()
    except LLMError:
        if not placed:
            raise
        # The order went through (or needs its second yes), so an error alone would mislead the user.
        job.turn.text = placed_text(placed)
        job.show({"type": "text", "text": job.turn.text})
    return {}


# ---------- check ----------


async def check(state: State, runtime: Runtime[Job]) -> dict:
    turn, placed, show = runtime.context.turn, state["placed"], get_stream_writer()

    def add(extra: str) -> None:
        turn.text += extra
        show({"type": "text", "text": extra})

    # Labels can't support "gluten-free", and the prompt alone doesn't stop the model from writing it.
    if claims_free_of_allergen(turn.text):
        add(f"\n\n{LABEL_NOTE}")
    # Nobody should say yes to a dish without seeing its warning, so code adds what the model left out.
    if turn.waiting_for and turn.text and (left_out := missing_warnings(turn.warnings, turn.text)):
        add("\n\nBefore you say yes: " + " ".join(left_out))
    # The user must always learn that an order was placed, whatever the model chose to talk about.
    if placed and turn.text and not reported(placed, turn.text):
        add("\n\n" + placed_text(placed))
    if not turn.text:
        add(placed_text(placed) if placed else "Sorry, I lost my train of thought. Could you say that again?")
    return {}


# ---------- running it ----------


def build():
    graph = StateGraph(State, context_schema=Job)
    for step in (read, place, decline, talk, check):
        graph.add_node(step.__name__, step)
    graph.add_edge(START, "read")
    graph.add_conditional_edges("read", after_reading, ["place", "decline", "talk"])
    graph.add_edge("place", "talk")
    graph.add_edge("talk", "check")
    graph.add_edge("decline", "check")
    graph.add_edge("check", END)
    return graph.compile(name="genie")


GENIE = build()


async def run_turn(
    client: Client, notes: str, history: list[dict], message: str, waiting_for: dict | None, limits: dict,
    trace: TurnTrace, remember: Callable[[dict], Awaitable[None]],
) -> AsyncIterator[dict | Turn]:  # fmt: skip
    """Yields events for the web app as they happen, then the finished Turn."""
    job = Job(client, history, message, limits, trace, remember)
    # An open preview lasts for one message. If the user asks something else ("what about desserts?"), their next yes
    # may be about that, so turn.waiting_for starts empty and only a new preview fills it.
    state = State(notes=notes, waiting_for=waiting_for, placed=None, nothing_to_go_on=False, off_topic=False)
    async for event in GENIE.astream(state, context=job, stream_mode="custom"):
        yield event
    yield job.turn


async def use_tool(
    job: Job, call_id: str, name: str, args: dict, run: Callable[[], Awaitable[tuple[bool, dict | str]]]
) -> tuple[bool, dict | str]:
    """Run one tool, show it in the web app and record it."""
    job.show({"type": "tool_call", "id": call_id, "name": name, "args": args})
    with job.trace.tool_call(name, args) as span:
        ok, result = await run()
        span.update(output=job.trace.clean(result), level="DEFAULT" if ok else "WARNING")
    if ok:
        job.turn.waiting_for = now_waiting_for(name, result, job.turn.waiting_for)
        if name == "preview_order":
            job.turn.warnings = [line["warning"] for line in result["cart"]["items"] if line.get("warning")]
    job.turn.tools.append({"name": name, "args": args, "ok": ok})
    job.show({"type": "tool_result", "id": call_id, "name": name, "ok": ok, "result": result})
    return ok, result


async def call_tool(client: Client, name: str, args: dict) -> tuple[bool, dict | str]:
    result = await client.call_tool(name, args)
    if result.is_error:
        return False, result.content[0].text if result.content else "The tool failed."
    return True, result.structured_content


def usage(message: AIMessage) -> dict:
    return {"input": message.usage_metadata["input_tokens"], "output": message.usage_metadata["output_tokens"]}
