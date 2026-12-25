import json
import logging
import time
from collections import Counter
from collections.abc import AsyncIterator

import openai
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.agent import arguments, choice, language, llm, people, phrases, prompt, truth
from app.agent.consent import (
    asks_to_cancel_order,
    is_clear_yes,
    is_explicit,
    is_yes_to_cancel,
    may_confirm_later,
    only_polite,
    refuses,
)
from app.agent.llm import Reply, Usage
from app.agent.tools import ONLY_CODE_MAY_CALL, call_tool, tools_for_llm
from app.core.db import transaction
from app.core.errors import TwiggyError
from app.models import Chat, User, now
from app.services import cart_service, food_search, order_service

log = logging.getLogger("genie")

LIMITS = (
    "allergens", "avoid", "removed", "diets", "max_total", "max_eta_minutes", "raised_from",
    "limits_set_at",
)
MAX_STEPS = 7
KEEP_MESSAGES = 30
OPTION_FIELDS = (
    "dish_id", "name", "price", "spice_level", "eta_minutes", "rating", "your_taste",
    "over_usual_budget",
)
NOT_FOR_AI = {
    "error": "NOT_ALLOWED",
    "message": "Only the app places orders, after the user says yes. Call preview_order.",
}
ASK_BEFORE_CANCEL = {
    "error": "ASK_FIRST",
    "message": "Nothing is cancelled yet. The app is asking the user if they are sure.",
}
USER_MUST_CHOOSE = {
    "error": "USER_MUST_CHOOSE",
    "message": "Nothing was added, because the user has not picked a dish. The app is showing "
    "them the matches. Write one friendly sentence that asks them to pick, and stop.",
}
SEARCH_FIRST = {
    "error": "SEARCH_FIRST",
    "message": "Nothing was added. The user has not seen this dish. Search for it first.",
}
PICK_NOW = (
    "[From the app, not from the customer] The customer asked you to choose, so don't stop at the "
    "options. Add the best match with add_to_cart, then call preview_order. Say in one sentence what "
    "you picked."
)
NEEDS_NEW_PREVIEW = {"CONFIRMATION_EXPIRED", "CART_CHANGED", "CONFIRMATION_INVALID"}


def open_chat(user_id: str, chat_id: str | None, text: str) -> str:
    """Returns the chat to use: a given one, a "new" one, or by default the latest."""
    with transaction() as db:
        mine = select(Chat.id).where(Chat.user_id == user_id)
        if chat_id and chat_id != "new":
            if found := db.scalar(mine.where(Chat.id == chat_id)):
                return found
            raise TwiggyError("CHAT_NOT_FOUND", "No such chat.", 404)
        if not chat_id and (latest := db.scalar(mine.order_by(Chat.updated_at.desc()).limit(1))):
            return latest
        # Limits said in an old chat end with it, unless food chosen under them is in the cart.
        cart = cart_service.lock_cart(db, db.get(User, user_id))
        cart.removed = None  # the new chat has no old message to repeat it from
        if not cart.items:
            cart_service.forget_limits(cart)
        chat = Chat(user_id=user_id, title=text[:60])
        db.add(chat)
        db.flush()
        return chat.id


def since_last_order(messages: list[dict]) -> list[str]:
    """What the customer typed for the order they are working on."""
    ordered = max((i for i, m in enumerate(messages) if m.get("ordered")), default=-1)
    return [m["content"] for m in messages[ordered + 1 :] if m["role"] == "user"]


def chat_foods(messages: list[dict]) -> set[str]:
    """What this chat avoids now: the customer's "no eggs today" all through the chat, and other
    people's allergies only until the order for them is placed. It is worked out from the messages
    each time, so nothing about other people is kept anywhere else."""
    ordered = max((i for i, m in enumerate(messages) if m.get("ordered")), default=-1)
    return {
        food for i, m in enumerate(messages)
        for food in [*m.get("wishes", []), *(m.get("guests", []) if i > ordered else [])]
    }


def asks_about_others(messages: list[dict]) -> bool:
    """Only if the customer said, for this order, that someone else is eating, and we neither know
    about an allergy yet nor asked before. After an order, it starts again."""
    ordered = max((i for i, m in enumerate(messages) if m.get("ordered")), default=-1)
    typed = since_last_order(messages)
    replies = [m["content"] or "" for m in messages[ordered + 1 :] if m["role"] == "assistant"]
    asked = any(phrases.say("others", lang) in reply for reply in replies for lang in range(3))
    return (
        any(people.someone_else_eats(t) for t in typed)
        and not asked and not any(arguments.of_guests(t) for t in typed)
    )


def wait_for_yes(db: Session, user_id: str, chat_id: str, preview_id: str) -> bool:
    """The website showed a preview in this chat, so a "yes" typed there now answers it."""
    mine = update(Chat).where(Chat.user_id == user_id)
    db.execute(mine.values(awaiting_yes=False))
    chat = db.get(Chat, chat_id)
    others = chat is not None and chat.user_id == user_id and asks_about_others(chat.messages)
    shown = {"id": preview_id, "asked": False, "others": others}
    db.execute(mine.where(Chat.id == chat_id).values(awaiting_yes=True, shown_preview=shown))
    return others


def ordered_with_the_button(user_id: str) -> None:
    """The next order in this chat may be for somebody else, so then we ask again."""
    with transaction() as db:
        chat = db.scalar(select(Chat).where(Chat.user_id == user_id, Chat.awaiting_yes).with_for_update())
        if chat and chat.messages:
            chat.messages = [*chat.messages[:-1], chat.messages[-1] | {"ordered": True}]
            chat.awaiting_yes, chat.shown_preview = False, None
            cart = cart_service.lock_cart(db, db.get(User, user_id))
            cart_service.set_chat_foods(cart, chat_foods(chat.messages))


def _load(user_id: str, chat_id: str) -> tuple:
    """The chat so far, whether we just asked for a yes, the facts, the preview it showed, the cart."""
    with transaction() as db:
        user = db.get(User, user_id)
        chat = db.get(Chat, chat_id)
        saved = cart_service.lock_cart(db, user)
        cart = cart_service.cart_out(saved, user)
        facts = prompt.context(
            user, cart, order_service.recent_orders(db, user, 3),
            food_search.open_cuisines(db, user.city),
        )
        shown = chat.shown_preview if chat else None
        about = {
            "diet": user.diet, "budget": user.budget, "limit": cart.max_total,
            "removed": saved.removed or [],
        }
        return (chat.messages if chat else []), bool(chat and chat.awaiting_yes), facts, shown, [
            (item.dish_id, item.name) for item in cart.items
        ], about


def _remember(
    user_id: str, allergies: set[str], avoid: set[str], limit: int, minutes: int
) -> list[str]:
    """Saves what the newest message says. Returns what the user has taken off the list."""
    with transaction() as db:
        cart = cart_service.lock_cart(db, db.get(User, user_id))
        cart_service.remember_limits(
            cart, list(allergies), max_total=limit, max_eta_minutes=minutes, typed_by_user=True,
            avoid=avoid - set(cart.allergens),
        )
        return cart.removed or []


def _start_turn(user_id: str, blocked: set[str]) -> set[str]:
    """Blocks what this chat avoids, and returns the customer's own allergies."""
    with transaction() as db:
        cart = cart_service.lock_cart(db, db.get(User, user_id))
        cart_service.set_chat_foods(cart, blocked)
        return set(cart.allergens)


def _after_the_ai(user_id: str, own: set[str], blocked: set[str], typed: list[str]) -> set[str]:
    """The AI has one field for every allergy. Those of other people must not stay for good."""
    with transaction() as db:
        cart = cart_service.lock_cart(db, db.get(User, user_id))
        new = set(cart.allergens) - own
        theirs = new & blocked | {f for t in typed for f in arguments.about_someone_else(t, new)}
        cart_service.only_for_this_chat(cart, theirs)
        return theirs


def _limits(user_id: str, put_back: dict | None = None) -> dict:
    """Emptying the cart clears the limits. In a chat, "remove that, show me another" must not."""
    with transaction() as db:
        cart = cart_service.lock_cart(db, db.get(User, user_id))
        for name, value in (put_back or {}).items():
            setattr(cart, name, value)
        return {name: getattr(cart, name) for name in LIMITS}


def _only_order_to_cancel(user_id: str) -> str | None:
    """With two orders on their way, the AI has to find out which one the user means."""
    with transaction() as db:
        orders = order_service.recent_orders(db, db.get(User, user_id))
        ids = [o.id for o in orders if order_service.order_out(o).can_cancel]
        return ids[0] if len(ids) == 1 else None


def _dish_words() -> set[str]:
    with transaction() as db:
        return {w.removesuffix("s") for w in food_search.known_words(db)["foods"]}


def _dish_names() -> set[str]:
    with transaction() as db:
        return food_search.known_words(db)["dishes"]


def _save(
    user_id: str, chat_id: str, messages: list[dict], awaiting_yes: bool, shown: dict | None
) -> None:
    # OpenAI's raw items only help within one turn, so they aren't stored.
    messages = [{k: v for k, v in m.items() if k != "raw_items"} for m in messages]
    if len(messages) > KEEP_MESSAGES:
        everything = messages
        messages = messages[-KEEP_MESSAGES:]
        # Start at a user message, so no tool result is cut from its call.
        first = next((i for i, m in enumerate(messages) if m["role"] == "user"), len(messages))
        messages = messages[first:]
        if messages:  # what still counts must not be cut off in a long chat
            gone = everything[: len(everything) - len(messages)]
            ordered = max((i for i, m in enumerate(gone) if m.get("ordered")), default=-1)
            keep = {
                "wishes": {f for m in gone for f in m.get("wishes", [])},
                "guests": {f for m in gone[ordered + 1 :] for f in m.get("guests", [])},
            }
            first_kept = {k: sorted({*v, *messages[0].get(k, [])}) for k, v in keep.items()}
            messages = [messages[0] | first_kept, *messages[1:]]
    with transaction() as db:
        if awaiting_yes:
            # A "yes" may only answer the newest question, not one in an older chat.
            db.execute(update(Chat).where(Chat.user_id == user_id).values(awaiting_yes=False))
        if chat := db.get(Chat, chat_id, populate_existing=True):
            chat.messages, chat.awaiting_yes, chat.updated_at = messages, awaiting_yes, now()
            chat.shown_preview = shown


def dish_options(found: list[dict], preview: dict | None, max_total: int | None) -> list[dict]:
    """The matches from a search, best and most varied first, without the dish in the preview."""
    if preview and len(preview["items"]) != 1:
        return []
    chosen = preview["items"][0] if preview else {"dish_id": "", "name": "", "quantity": 1}
    from_place = Counter([preview["restaurant_name"]] if preview else [])
    dishes_seen = {choice.base_name(chosen["name"])}
    matches = sorted(
        ((place, dish) for place in found for dish in place["dishes"]),
        key=lambda match: (match[1]["over_usual_budget"], match[1]["rank"]),
    )
    options = []
    for place, dish in matches:
        too_much = max_total and dish["price"] * chosen["quantity"] > max_total
        if dish["dish_id"] == chosen["dish_id"] or not dish["allowed"] or too_much:
            continue
        # New places and dishes first, then more of the same, at most 2 from one restaurant.
        # Whatever is left, and everything above the usual budget, goes to the end.
        name = choice.base_name(dish["name"])
        repeats = (
            0 if not from_place[place["name"]] and name not in dishes_seen
            else 1 if from_place[place["name"]] < 2 else 2
        )
        from_place[place["name"]] += 1
        dishes_seen.add(name)
        option = {
            "restaurant_name": place["name"], "restaurant_rating": place["rating"],
            "quantity": chosen["quantity"],
        }
        option |= {k: dish[k] for k in OPTION_FIELDS}
        options.append((dish["over_usual_budget"], repeats, option))
    return [option for *_, option in sorted(options, key=lambda o: o[:2])]


async def chat(
    user_id: str, chat_id: str, text: str, arrived: float | None = None
) -> AsyncIterator[dict]:
    """Handles one message. Yields events: chat, text, tool, preview, options, order, done."""
    messages, awaiting_yes, facts, shown, cart, about = await run_in_threadpool(
        _load, user_id, chat_id
    )
    cancelling = shown.get("cancel") if shown else None  # the last question was "cancel it?"
    answers = awaiting_yes and shown and shown.get("others")  # our line was the last thing we said
    if cancelling or refuses(text):
        shown = None  # after a "no", an old preview can't be confirmed any more
    turn = Turn(user_id, [*messages, {"role": "user", "content": text}], cart, about, shown)
    turn.arrived = arrived or time.time()
    turn.keeps_order = bool(cancelling) and refuses(text) and not is_yes_to_cancel(text)
    last_reply = next((m["content"] or "" for m in reversed(messages) if m["role"] == "assistant"), "")
    problem = None
    yield {"type": "chat", "chat_id": chat_id}
    try:
        # Code decides whether to order or cancel. The AI is not asked. A yes answers the last
        # question, so a yes to "cancel it?" can never place another order.
        if cancelling and awaiting_yes and is_yes_to_cancel(text):
            steps = turn.cancel(cancelling)
        elif cancelling and awaiting_yes and only_polite(text):
            steps = turn.keep_order()
        elif is_clear_yes(text) and not cancelling and (awaiting_yes or is_explicit(text)):
            if not awaiting_yes and not may_confirm_later(text, last_reply):
                turn.shown = None  # so it shows the order again and asks, instead of placing it
            steps = turn.place()
        elif (
            asks_to_cancel_order(text) and not cart and not awaiting_yes
            and (only := await run_in_threadpool(_only_order_to_cancel, user_id))
        ):
            steps = turn.start_cancelling(only)
        else:
            steps = turn.think(facts, bool(answers))
        async for event in steps:
            yield event
    except openai.OpenAIError as e:
        # The body holds the reason, such as a wrong key or no credit left.
        log.warning("AI call failed: %s %s", type(e).__name__, str(getattr(e, "body", e))[:900])
        busy = isinstance(e, openai.RateLimitError)
        problem = "ai_busy" if busy else "ai_error"
        yield turn.say(
            turn.phrase("busy") if busy else
            "I couldn't reach the AI service. Your cart is saved, and you can still edit it "
            "and order with the buttons."
        )
    await run_in_threadpool(
        _save, user_id, chat_id, turn.messages, turn.awaiting_yes, turn.shown
    )
    yield {
        "type": "done", "tool_calls": turn.tool_count, "usage": vars(turn.usage),
        "problem": problem,
    }


class Turn:
    """One user message and everything Genie does about it."""

    def __init__(
        self, user_id: str, messages: list[dict], cart: list[tuple[str, str]], about: dict,
        shown: dict | None,
    ) -> None:
        self.user_id = user_id
        self.messages = messages
        self.user_index = len(messages) - 1
        self.user_text = messages[-1]["content"]
        self.usage = Usage()
        self.tool_count = 0
        self.awaiting_yes = False
        self.arrived = 0.0
        self.keeps_order = False  # said no to "cancel it?"
        self.shown = shown  # the preview this chat showed last, see Chat.shown_preview
        self.about = about  # the customer's diet, usual budget and limit
        self.typed = [m["content"] for m in messages if m["role"] == "user"]
        self.reply_in = language.of(self.typed)
        self.lang = phrases.language(self.typed, self.reply_in)
        self.cart = cart  # dish ids and names, before this turn
        self.seen = choice.dishes_in([m["content"] for m in messages if m["role"] == "tool"])
        self.found: list[dict] | None = None  # this turn's search or menu
        self.must_choose = False
        self.to_cancel: dict | None = None
        self.based_on: list[str] = []
        self.max_total: int | None = None
        self.cart_changed = False

    def phrase(self, key: str, **values: object) -> str:
        return phrases.say(key, self.lang, **values)

    def say(self, text: str) -> dict:
        last = self.messages[-1]
        if last["role"] == "assistant" and not last.get("tool_calls"):
            last["content"] = (last["content"] or "") + text
        else:
            self.messages.append({"role": "assistant", "content": text})
        return {"type": "text", "text": text}

    def may_add(self, args: dict) -> bool:
        in_cart = {dish_id for dish_id, _ in self.cart}
        dish_id = str(args.get("dish_id", "")).strip().upper()
        return args.get("quantity") == 0 or choice.may_add(
            self.user_text, dish_id, in_cart, self.seen, self.found
        )

    async def run_tool(self, name: str, args: dict) -> tuple[dict, bool, dict]:
        self.tool_count += 1
        worked, result = await call_tool(self.user_id, name, args)
        event = {"type": "tool", "name": name, "args": args, "ok": worked}
        if not worked:
            event["message"] = result["message"]
        return event, worked, result

    def show(self, preview: dict) -> dict:
        self.awaiting_yes = True
        self.shown = {
            "id": preview["confirmation_id"], "asked": False,
            "others": asks_about_others(self.messages),
        }
        return {"type": "preview", "preview": preview}

    def before_the_yes(self, preview: dict) -> str:
        """What the customer should know, and then the only question that a yes can answer."""
        lines = [phrases.translate(w, self.lang) for w in preview["warnings"]]
        if self.shown["others"]:
            if preview["avoiding"]:
                lines.append(self.phrase("known", foods=phrases.foods(preview["avoiding"], self.lang)))
            lines.append(self.phrase("others"))
        return " ".join([*lines, self.phrase("place")])

    async def place(self) -> AsyncIterator[dict]:
        """The user said a clear yes, so order what they were shown."""
        if self.shown:
            # Two quick taps on "yes" are one answer: the second yes must be sent after we asked.
            asked = self.shown["asked"]
            event, worked, result = await self.run_tool("place_order", {
                "confirmation_id": self.shown["id"],
                "second_yes": bool(asked) and self.arrived > asked,
            })
            yield event
            if worked and result["result"] == "needs_second_yes":
                reasons = result["message"].split(" Nothing was ordered.")[0]
                self.awaiting_yes = True
                self.shown = self.shown | {"asked": time.time()}
                reasons = phrases.translate(reasons, self.lang)
                yield self.say(self.phrase("sure", reasons=reasons))
                return
            if worked:
                self.shown = None
                order = result["order"]
                yield {"type": "order", "order": order}
                yield self.say(self.phrase(
                    "done", restaurant=order["restaurant_name"], total=order["total"],
                    minutes=order["eta_minutes"],
                ))
                self.messages[-1]["ordered"] = True
                await run_in_threadpool(_start_turn, self.user_id, chat_foods(self.messages))
                return
            if result["error"] not in NEEDS_NEW_PREVIEW:
                yield self.say(f"I didn't place the order. {result['message']}")
                return
        async for event in self.show_preview(self.phrase("latest")):
            yield event

    async def ask_to_cancel(self, order_id: str) -> tuple[bool, dict]:
        """Returns what the AI is told. The question itself comes from code."""
        if self.keeps_order:
            return False, {"error": "USER_SAID_NO", "message": "The user wants to keep the order."}
        worked, order = await call_tool(self.user_id, "track_order", {"order_id": order_id})
        if not worked:
            return False, order
        if not order["can_cancel"]:
            return False, {
                "error": "TOO_LATE_TO_CANCEL",
                "message": f"The order is {order['status']}, so it can't be cancelled.",
            }
        self.to_cancel = order
        return False, ASK_BEFORE_CANCEL

    async def start_cancelling(self, order_id: str) -> AsyncIterator[dict]:
        """In a live run the AI once asked "are you sure?" in its own words, and then we asked again."""
        _, result = await self.ask_to_cancel(order_id)
        yield self.cancel_question() if self.to_cancel else self.say(result["message"])

    def cancel_question(self) -> dict:
        order = self.to_cancel
        self.awaiting_yes, self.shown = True, {"cancel": order["order_id"]}
        food = ", ".join(f"{i['quantity']} x {i['name']}" for i in order["items"])
        return self.say("\n\n" + self.phrase(
            "cancel?", restaurant=order["restaurant_name"], food=food, total=order["total"]
        ))

    async def cancel(self, order_id: str) -> AsyncIterator[dict]:
        """The user said a clear yes to our question about cancelling this order."""
        event, worked, result = await self.run_tool("cancel_order", {"order_id": order_id})
        yield event
        if worked:
            yield self.say(self.phrase(
                "cancelled", restaurant=result["restaurant_name"], fee=result["cancel_fee_charged"]
            ))
        else:
            yield self.say(f"I couldn't cancel it. {result['message']}")

    async def keep_order(self) -> AsyncIterator[dict]:
        """They said "ok thanks" or "confirm my order" to "cancel it?". Keeping it is safer."""
        yield self.say(self.phrase("kept"))

    async def show_preview(self, intro: str) -> AsyncIterator[dict]:
        event, worked, result = await self.run_tool("preview_order", {})
        yield event
        if worked:
            yield self.show(result)
            yield self.say(f"{intro} {self.before_the_yes(result)}")
        elif result["error"] == "CART_EMPTY":
            yield self.say(self.phrase("empty"))
        else:
            yield self.say(f"I can't place this order yet. {result['message']}")

    async def show_real_dishes(self, shown: str, preview: dict | None) -> AsyncIterator[dict]:
        """The AI made something up twice, so code searches. Known limits still apply."""
        self.messages.append({"role": "assistant", "content": shown})
        if preview:
            return
        event, worked, result = await self.run_tool("search_restaurants", {})
        yield event
        if worked and result["restaurants"]:
            self.found, self.based_on = result["restaurants"], result["based_on"]
            yield self.say("\n\nHere is what I found that fits you.")
        else:
            yield self.say("\n\nI couldn't find anything else that fits you right now.")

    async def think(self, facts: str, answers: bool = False) -> AsyncIterator[dict]:
        """`answers`: we just asked for the allergies of others, so "peanuts" alone is one."""
        told: set[str] = set()
        newest = self.messages[self.user_index]
        newest["wishes"] = sorted(arguments.avoided(self.user_text))
        newest["guests"] = sorted(arguments.of_guests(self.user_text))
        if answers:
            dish_words = await run_in_threadpool(_dish_words)
            told = arguments.answer(self.user_text, dish_words)
            newest["guests"] = sorted({*newest["guests"], *told})
        async for event in self._think(facts):
            yield event
        if told:  # from code, so it is only said when it is true
            yield self.say(f"\n\n{self.phrase('avoiding', foods=phrases.foods(told, self.lang))}")

    async def _think(self, facts: str) -> AsyncIterator[dict]:
        """Lets the AI search, fill the cart and preview, or ask a question."""
        tools = await tools_for_llm()
        dish_names = await run_in_threadpool(_dish_names)
        preview = None
        retried = False
        searches, pick_now, told_to_pick, refused = 0, False, False, False
        shown, correction = "", ""  # set after the AI made something up
        facts = f"{facts}\nReply in {self.reply_in}."
        # Kept at once, so an allergy or a limit counts even if the AI forgets to pass it on.
        limit, allergies = arguments.order_limit(self.user_text), arguments.own_allergies(self.user_text)
        minutes = arguments.minutes(self.user_text)
        # Only the newest message adds something, or a food the user removed would come back.
        newest = self.messages[self.user_index]
        avoid = {*newest["wishes"], *newest["guests"]}
        if limit or allergies or avoid or minutes:
            self.about["removed"] = await run_in_threadpool(
                _remember, self.user_id, allergies, avoid, limit, minutes
            )
            self.about["limit"] = limit or self.about["limit"]
        blocked = chat_foods(self.messages)
        own = await run_in_threadpool(_start_turn, self.user_id, blocked)
        if over := {f for m in self.messages for f in m.get("guests", [])} - blocked - own:
            facts += (
                f"\nThe order for other people is done, so their allergies ({', '.join(sorted(over))}) no "
                "longer count. Don't pass them on, unless the customer mentions those people again."
            )
            if not any(people.someone_else_eats(t) for t in since_last_order(self.messages)):
                self.about["removed"] = [*self.about["removed"], *over]
        for step in range(1, MAX_STEPS + 1):
            reply = Reply()
            request = [
                *self.messages[: self.user_index],
                {"role": "user", "content": f"{facts}\n\n[Customer]\n{self.user_text}"},
                *self.messages[self.user_index + 1 :],
            ]
            if correction:
                request += [{"role": "assistant", "content": shown}] if shown else []
                request.append({"role": "user", "content": correction})
            elif pick_now:
                request += [{"role": "assistant", "content": shown}] if shown else []
                request.append({"role": "user", "content": PICK_NOW})
            pick_now = False
            known = "\n".join([facts, *(m["content"] or "" for m in self.messages)])
            waiting, said, invented = "", "", None
            results = "".join(
                m["content"] for m in self.messages[self.user_index :] if m["role"] == "tool"
            )

            def check(sentence: str, known: str = known, results: str = results) -> str | None:
                return truth.made_up(sentence, known, dish_names) or truth.false_claim(sentence, results)

            async for piece in llm.stream(
                prompt.SYSTEM, request, tools, self.usage, reply, must_answer=step == MAX_STEPS
            ):
                if isinstance(piece, llm.Waiting):
                    yield {"type": "waiting", "seconds": round(piece.seconds)}
                    continue
                waiting += piece
                while not invented and (end := truth.SENTENCE_END.search(waiting)):
                    sentence, waiting = waiting[: end.end()], waiting[end.end() :]
                    if preview and not (sentence := choice.without_yes_question(sentence)).strip():
                        continue  # our own question comes next
                    if not (invented := check(sentence)):
                        said += sentence
                        yield {"type": "text", "text": sentence}
            if preview:
                waiting = choice.without_yes_question(waiting)
            if not invented and waiting.strip():
                if not (invented := check(waiting)):
                    said += waiting
                    yield {"type": "text", "text": waiting}

            shown += said
            if invented:
                log.warning("Not shown, because no tool returned it: %s", invented)
                if (correction or step == MAX_STEPS) and invented in truth.CLAIMS:
                    self.messages.append({"role": "assistant", "content": shown})
                    yield self.say(f"\n\n{truth.CLAIMS[invented]}")
                    break
                if correction or step == MAX_STEPS:
                    async for event in self.show_real_dishes(shown, preview):
                        yield event
                    break
                correction = truth.CORRECTION.format(what=invented)
                continue

            if not reply.text and not reply.tool_calls:
                if retried or preview:
                    if shown:
                        self.messages.append({"role": "assistant", "content": shown})
                    break
                retried = True
                continue
            # "You choose", but the AI only showed options. After a second search or a refused dish it
            # is different: the wish wasn't possible, and the customer should pick something else.
            if (
                not reply.tool_calls and not told_to_pick and not correction and not refused
                and searches == 1 and self.found
                and not self.cart_changed and not preview and step < MAX_STEPS - 2
                and choice.asks_us_to_pick(self.user_text)
            ):
                pick_now = told_to_pick = True
                shown += "\n\n"
                yield {"type": "text", "text": "\n\n"}
                continue
            self.messages.append(reply.as_message() | {"content": shown or None})
            shown = ""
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
                    args = arguments.correct(name, args, self.typed, **self.about)
                    if name in ONLY_CODE_MAY_CALL:
                        worked, result = False, NOT_FOR_AI
                    elif name == "cancel_order":
                        worked, result = await self.ask_to_cancel(str(args.get("order_id", "")))
                    elif name == "add_to_cart" and not self.may_add(args):
                        self.must_choose = self.found is not None
                        worked, result = False, USER_MUST_CHOOSE if self.found else SEARCH_FIRST
                    elif name == "preview_order" and self.must_choose:
                        worked, result = False, USER_MUST_CHOOSE
                    else:
                        emptying = name == "add_to_cart" and args.get("quantity") == 0
                        limits = await run_in_threadpool(_limits, self.user_id) if emptying else {}
                        event, worked, result = await self.run_tool(name, args)
                        if emptying:
                            await run_in_threadpool(_limits, self.user_id, limits)
                        if args.get("extra_allergens"):
                            theirs = await run_in_threadpool(
                                _after_the_ai, self.user_id, own, blocked,
                                since_last_order(self.messages),
                            )
                            newest["guests"] = sorted({*newest["guests"], *(theirs - blocked)})
                        yield event
                searches += name == "search_restaurants"
                refused |= not worked
                if worked and name == "search_restaurants" and result["restaurants"]:
                    self.based_on = result["based_on"]
                    # A search for restaurants is answered with restaurants, not dish cards.
                    by_place = args.get("sort_by") == "restaurant_rating"
                    self.found = [] if by_place else result["restaurants"]
                elif worked and name == "get_menu":
                    self.found = [result["restaurant"] | {"dishes": result["dishes"]}]
                if name == "preview_order":
                    preview = result if worked else None
                elif name == "add_to_cart":
                    self.max_total = result.get("max_total")
                    self.cart_changed |= worked
                    preview = None  # the cart changed, so an earlier preview is out of date
                self.messages.append(
                    {
                        "role": "tool", "tool_call_id": call["id"],
                        "content": json.dumps(result, ensure_ascii=False, separators=(",", ":")),
                    }
                )
            if self.to_cancel:
                yield self.cancel_question()
                return
        else:
            yield self.say("This is taking me too long. Could you say it in a simpler way?")
            return

        if preview:
            yield self.show(preview)
            if options := dish_options(self.found or [], preview, self.max_total):
                yield {"type": "options", "options": options, "based_on": self.based_on}
            yield self.say(f"\n\n{self.before_the_yes(preview)}")
        elif self.messages[-1]["role"] == "assistant" and (self.must_choose or not self.cart_changed):
            replaces = choice.dish_to_replace(self.user_text, self.cart)
            options = dish_options(self.found or [], None, None)
            options = [o for o in options if o["dish_id"] != replaces]
            if not options:
                return
            yield {
                "type": "options", "options": options, "based_on": self.based_on,
                "replaces": replaces,
            }
            # Saved with the chat, so "the second one" makes sense later.
            self.messages[-1]["content"] += "\n\n" + "\n".join(
                f"{n}. {o['name']}, {o['restaurant_name']}, ₹{o['price']}"
                for n, o in enumerate(options, 1)
            )
        elif self.messages[-1]["role"] != "assistant":
            yield self.say("Sorry, I lost my train of thought. Could you say that again?")
