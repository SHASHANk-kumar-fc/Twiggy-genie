import json
import logging
from collections.abc import AsyncIterator

import openai
from fastapi.concurrency import run_in_threadpool

from app.agent import llm, prompt
from app.agent.consent import is_clear_yes, is_explicit
from app.agent.llm import Reply, Usage
from app.agent.tools import ONLY_CODE_MAY_CALL, call_tool, tools_for_llm
from app.core.db import transaction
from app.models import Conversation, User
from app.services import cart_service, order_service

log = logging.getLogger("genie")

MAX_STEPS = 8
KEEP_MESSAGES = 30
NOT_FOR_AI = {
    "error": "NOT_ALLOWED",
    "message": "Only the app places orders, after the user says yes. Call preview_order.",
}
NEEDS_NEW_PREVIEW = {"CONFIRMATION_EXPIRED", "CART_CHANGED", "CONFIRMATION_INVALID"}


def _load(user_id: str) -> tuple[list[dict], bool, str, tuple[str, bool] | None]:
    """The chat so far, whether we just asked for a yes, the facts, and the open preview."""
    with transaction() as db:
        user = db.get(User, user_id)
        chat = db.get(Conversation, user_id)
        cart = cart_service.cart_out(cart_service.lock_cart(db, user), user)
        facts = prompt.context(user, cart, order_service.recent_orders(db, user, 3))
        saved = order_service.open_preview(db, user)
        waiting = (saved.id, saved.asked_again_at is not None) if saved else None
        return (chat.messages if chat else []), bool(chat and chat.awaiting_yes), facts, waiting


def _save(user_id: str, messages: list[dict], awaiting_yes: bool) -> None:
    # OpenAI's raw items only help within one turn, so they aren't stored.
    messages = [{k: v for k, v in m.items() if k != "raw_items"} for m in messages]
    if len(messages) > KEEP_MESSAGES:
        messages = messages[-KEEP_MESSAGES:]
        # Start at a user message, so no tool result is cut from its call.
        first = next((i for i, m in enumerate(messages) if m["role"] == "user"), len(messages))
        messages = messages[first:]
    with transaction() as db:
        db.merge(Conversation(user_id=user_id, messages=messages, awaiting_yes=awaiting_yes))


async def chat(user_id: str, text: str) -> AsyncIterator[dict]:
    """Handles one message. Yields events: text, tool, preview, order, done."""
    messages, awaiting_yes, facts, waiting = await run_in_threadpool(_load, user_id)
    turn = Turn(user_id, [*messages, {"role": "user", "content": text}])
    problem = None
    try:
        # Code decides whether to order. The AI is not asked.
        if is_clear_yes(text) and (awaiting_yes or is_explicit(text)):
            steps = turn.place(waiting)
        else:
            steps = turn.think(facts)
        async for event in steps:
            yield event
    except openai.OpenAIError as e:
        # The body holds the reason, such as a wrong key or no credit left.
        log.warning("AI call failed: %s %s", type(e).__name__, str(getattr(e, "body", e))[:400])
        busy = isinstance(e, openai.RateLimitError)
        problem = "ai_busy" if busy else "ai_error"
        yield turn.say(
            "I'm getting too many requests right now. Please try again in a minute. "
            "Your cart is saved." if busy else
            "I couldn't reach the AI service. Your cart is saved, and you can still edit it "
            "and order with the buttons."
        )
    await run_in_threadpool(_save, user_id, turn.messages, turn.awaiting_yes)
    yield {
        "type": "done", "tool_calls": turn.tool_count, "usage": vars(turn.usage),
        "problem": problem,
    }


class Turn:
    """One user message and everything Genie does about it."""

    def __init__(self, user_id: str, messages: list[dict]) -> None:
        self.user_id = user_id
        self.messages = messages
        self.user_index = len(messages) - 1
        self.user_text = messages[-1]["content"]
        self.usage = Usage()
        self.tool_count = 0
        self.awaiting_yes = False

    def say(self, text: str) -> dict:
        last = self.messages[-1]
        if last["role"] == "assistant" and not last.get("tool_calls"):
            last["content"] = (last["content"] or "") + text
        else:
            self.messages.append({"role": "assistant", "content": text})
        return {"type": "text", "text": text}

    async def run_tool(self, name: str, args: dict) -> tuple[dict, bool, dict]:
        self.tool_count += 1
        worked, result = await call_tool(self.user_id, name, args)
        event = {"type": "tool", "name": name, "args": args, "ok": worked}
        if not worked:
            event["message"] = result["message"]
        return event, worked, result

    async def place(self, waiting: tuple[str, bool] | None) -> AsyncIterator[dict]:
        """The user said a clear yes, so order what they were shown."""
        if waiting:
            confirmation_id, asked_again = waiting
            event, worked, result = await self.run_tool(
                "place_order", {"confirmation_id": confirmation_id, "second_yes": asked_again}
            )
            yield event
            if worked and result["result"] == "needs_second_yes":
                reasons = result["message"].split(" Nothing was ordered.")[0]
                self.awaiting_yes = True
                yield self.say(f"{reasons} Are you sure? Say **yes** again to place this order.")
                return
            if worked:
                order = result["order"]
                yield {"type": "order", "order": order}
                yield self.say(
                    f"Done! {order['restaurant_name']} has your order for ₹{order['total']}. "
                    f"It should arrive in about {order['eta_minutes']} minutes."
                )
                return
            if result["error"] not in NEEDS_NEW_PREVIEW:
                yield self.say(f"I didn't place the order. {result['message']}")
                return
        async for event in self.show_preview("Here is the latest version of your order."):
            yield event

    async def show_preview(self, intro: str) -> AsyncIterator[dict]:
        event, worked, result = await self.run_tool("preview_order", {})
        yield event
        if worked:
            yield {"type": "preview", "preview": result}
            self.awaiting_yes = True
            yield self.say(f"{intro} Say **yes** to place it, or tell me what to change.")
        elif result["error"] == "CART_EMPTY":
            yield self.say("Your cart is empty. What would you like to eat?")
        else:
            yield self.say(f"I can't place this order yet. {result['message']}")

    async def think(self, facts: str) -> AsyncIterator[dict]:
        """Lets the AI search, fill the cart and preview, or ask a question."""
        tools = await tools_for_llm()
        preview = None
        retried = False
        for _ in range(MAX_STEPS):
            reply = Reply()
            request = [
                *self.messages[: self.user_index],
                {"role": "user", "content": f"{facts}\n\n[Customer]\n{self.user_text}"},
                *self.messages[self.user_index + 1 :],
            ]
            async for piece in llm.stream(prompt.SYSTEM, request, tools, self.usage, reply):
                yield {"type": "text", "text": piece}

            if not reply.text and not reply.tool_calls:
                if retried or preview:
                    break
                retried = True
                continue
            self.messages.append(reply.as_message())
            if not reply.tool_calls:
                break

            for call in reply.tool_calls:
                name = call["function"]["name"]
                try:
                    args = json.loads(call["function"]["arguments"] or "{}")
                    assert isinstance(args, dict)
                except (ValueError, AssertionError):
                    worked, result = False, {"error": "BAD_ARGUMENTS", "message": "Send JSON."}
                    args = {}
                else:
                    if name in ONLY_CODE_MAY_CALL:
                        worked, result = False, NOT_FOR_AI
                    else:
                        event, worked, result = await self.run_tool(name, args)
                        yield event
                if name == "preview_order":
                    preview = result if worked else None
                elif name == "add_to_cart":
                    preview = None  # the cart changed, so an earlier preview is out of date
                self.messages.append(
                    {
                        "role": "tool", "tool_call_id": call["id"],
                        "content": json.dumps(result, ensure_ascii=False, separators=(",", ":")),
                    }
                )
        else:
            yield self.say("This is taking me too long. Could you say it in a simpler way?")
            return

        if preview:
            yield {"type": "preview", "preview": preview}
            self.awaiting_yes = True
            yield self.say("\n\nSay **yes** to place this order, or tell me what to change.")
        elif self.messages[-1]["role"] != "assistant":
            yield self.say("Sorry, I lost my train of thought. Could you say that again?")
