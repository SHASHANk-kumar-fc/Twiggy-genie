"""The only file that talks to the AI: OpenAI, or Gemini for its free tier."""

import asyncio
import json
import logging
import random
import re
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

import openai

from app.core.config import settings

log = logging.getLogger("genie")

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
client = openai.AsyncOpenAI(
    api_key=settings.ai_key or "missing",
    base_url=GEMINI_URL if settings.ai_provider == "gemini" else None,
    timeout=60,
    max_retries=0,  # `stream` does it, because it knows how long Google asks us to wait
)


WAIT_AT_MOST = 25  # seconds for one customer message, over all its AI calls


@dataclass
class Waiting:
    """Sent instead of text, so the website can say why it takes longer."""

    seconds: float


@dataclass
class Reply:
    text: str = ""
    tool_calls: list[dict] = field(default_factory=list)
    # Exactly what OpenAI sent. It works better if it gets this back during the same turn.
    raw_items: list[dict] = field(default_factory=list)

    def as_message(self) -> dict:
        message: dict = {"role": "assistant", "content": self.text or None}
        if self.tool_calls:
            message["tool_calls"] = self.tool_calls
        if self.raw_items:
            message["raw_items"] = self.raw_items
        return message


@dataclass
class Usage:
    llm_calls: int = 0
    input_tokens: int = 0
    cached_tokens: int = 0
    cache_write_tokens: int = 0
    output_tokens: int = 0
    waited_seconds: float = 0


def to_input(messages: list[dict]) -> list[dict]:
    """Our saved messages, in the shape the Responses API wants."""
    items: list[dict] = []
    for m in messages:
        if m.get("raw_items"):
            items += m["raw_items"]
        elif m["role"] == "tool":
            items.append(
                {
                    "type": "function_call_output",
                    "call_id": m["tool_call_id"],
                    "output": m["content"],
                }
            )
        else:
            if m["content"]:
                items.append({"role": m["role"], "content": m["content"]})
            for call in m.get("tool_calls", []):
                items.append({"type": "function_call", "call_id": call["id"], **call["function"]})
    return items


async def stream(
    instructions: str, messages: list[dict], tools: list[dict], usage: Usage, reply: Reply,
    must_answer: bool = False,
) -> AsyncIterator[str | Waiting]:
    """Yields text as it arrives, and collects the whole answer in `reply`."""
    usage.llm_calls += 1
    provider = _gemini if settings.ai_provider == "gemini" else _openai
    # "none" makes the AI answer with what it already knows, instead of calling another tool.
    tool_choice = "none" if must_answer else "auto"
    for attempt in range(3):
        try:
            async for piece in provider(instructions, messages, tools, tool_choice, usage, reply):
                yield piece
            return
        except (openai.RateLimitError, openai.InternalServerError, openai.APIConnectionError) as e:
            seconds = wait_for(e)
            too_long = seconds is None or usage.waited_seconds + seconds > WAIT_AT_MOST
            # After the first words, a second try would say them twice.
            if attempt == 2 or too_long or reply.text or reply.tool_calls:
                raise
        usage.waited_seconds += seconds
        if seconds > 2:
            yield Waiting(seconds)
        await asyncio.sleep(seconds)


async def fill_in(instructions: str, messages: list[dict], tool: dict, usage: Usage) -> dict | None:
    """One short question whose answer must be a call of this tool. None if it doesn't work out."""
    usage.llm_calls += 1
    provider = _gemini if settings.ai_provider == "gemini" else _openai
    reply = Reply()
    try:
        async for _ in provider(instructions, messages, [tool], "required", usage, reply):
            pass
        answer = json.loads(reply.tool_calls[0]["function"]["arguments"])
    except (openai.OpenAIError, IndexError, ValueError) as e:
        log.warning("No answer from the AI about who eats: %s", type(e).__name__)
        return None
    return answer if isinstance(answer, dict) else None


def wait_for(error: openai.OpenAIError) -> float | None:
    """How long to wait before trying again. None means that it makes no sense today."""
    text = str(getattr(error, "body", "") or error)
    if isinstance(error, openai.RateLimitError):
        if "PerDay" in text or "insufficient_quota" in text:
            return None
        if found := re.search(r"(?:retry|try again) in ([\d.]+) ?(ms|s)", text):
            seconds = float(found[1]) / (1000 if found[2] == "ms" else 1)
            # Not everyone who waits should come back in the same moment.
            return seconds + random.uniform(0.2, 1.5)
    return 1 + random.random()


async def _openai(
    instructions: str, messages: list[dict], tools: list[dict], tool_choice: str,
    usage: Usage, reply: Reply,
) -> AsyncIterator[str]:
    events = await client.responses.create(
        model=settings.openai_model,
        instructions=instructions,
        input=to_input(messages),
        tools=tools,
        tool_choice=tool_choice,
        reasoning={"effort": settings.openai_reasoning_effort},
        stream=True,
        # Keep no copy at OpenAI. The model's reasoning then comes to us encrypted instead.
        store=False,
        include=["reasoning.encrypted_content"],
    )
    async for event in events:
        if event.type in ("response.output_text.delta", "response.refusal.delta"):
            reply.text += event.delta
            yield event.delta
        elif event.type == "response.output_item.done":
            item = event.item
            reply.raw_items.append(item.model_dump(mode="json", exclude_none=True))
            if item.type == "function_call":
                reply.tool_calls.append(
                    {"id": item.call_id, "function": {"name": item.name, "arguments": item.arguments}}
                )
        elif event.type in ("response.completed", "response.incomplete"):
            if used := event.response.usage:
                usage.input_tokens += used.input_tokens
                usage.cached_tokens += used.input_tokens_details.cached_tokens
                usage.cache_write_tokens += used.input_tokens_details.cache_write_tokens or 0
                usage.output_tokens += used.output_tokens
        elif event.type in ("response.failed", "error"):
            raise openai.OpenAIError("OpenAI stopped in the middle of an answer")


# Notes for our own code. "ordered", "asked" and "guests" are from older versions, in saved chats.
NOT_FOR_THE_AI = ("raw_items", "ordered", "wishes", "people", "asked", "ask_others", "ask_allergy", "ask_forget", "diet", "not_now", "list", "on_screen", "guests", "which_dish", "which_place", "show_all")


def to_chat(messages: list[dict]) -> list[dict]:
    """Our saved messages, in the older Chat Completions shape that Gemini supports."""
    chat = []
    for m in messages:
        m = {k: v for k, v in m.items() if k not in NOT_FOR_THE_AI}
        if m.get("tool_calls"):
            m["tool_calls"] = [{"type": "function", **call} for call in m["tool_calls"]]
        chat.append(m)
    return chat


async def _gemini(
    instructions: str, messages: list[dict], tools: list[dict], tool_choice: str,
    usage: Usage, reply: Reply,
) -> AsyncIterator[str]:
    fields = ("name", "description", "parameters")
    chunks = await client.chat.completions.create(
        model=settings.gemini_model,
        messages=[{"role": "system", "content": instructions}, *to_chat(messages)],
        tools=[{"type": "function", "function": {k: t[k] for k in fields}} for t in tools],
        tool_choice=tool_choice,
        reasoning_effort="low",
        stream=True,
        stream_options={"include_usage": True},
    )
    used = None
    async for chunk in chunks:
        used = chunk.usage or used
        if not chunk.choices:
            continue
        delta = chunk.choices[0].delta
        if delta.content:
            reply.text += delta.content
            yield delta.content
        for part in delta.tool_calls or []:
            # A part with a name starts a new call. Others continue the last one.
            if part.function.name:
                reply.tool_calls.append(
                    {
                        "id": part.id or f"call_{uuid.uuid4().hex[:12]}",
                        "function": {"name": part.function.name, "arguments": ""},
                    }
                )
            call = reply.tool_calls[-1]
            call["function"]["arguments"] += part.function.arguments or ""
            # Gemini signs its calls, and wants the signature back unchanged.
            if signature := (part.model_extra or {}).get("extra_content"):
                call["extra_content"] = signature
    if used:
        details = used.prompt_tokens_details
        usage.input_tokens += used.prompt_tokens
        usage.cached_tokens += (details.cached_tokens or 0) if details else 0
        usage.output_tokens += used.total_tokens - used.prompt_tokens
