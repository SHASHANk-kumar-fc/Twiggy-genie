import contextlib
import json
import logging
import re
import time
from statistics import median
from collections import Counter
from collections.abc import AsyncIterator

import openai
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.agent import arguments, choice, diet, forget, language, llm, others, people, phrases, prompt, truth, unsure, which, who
from app.agent.consent import (
    asks_to_cancel_all,
    asks_to_cancel_order,
    is_clear_yes,
    is_explicit,
    is_sure_yes,
    is_yes_to_cancel,
    may_confirm_later,
    only_ok,
    only_polite,
    place_to_cancel,
    refuses,
)
from app.agent.llm import Reply, Usage
from app.agent.tools import ONLY_CODE_MAY_CALL, call_tool, search_all, tools_for_llm
from app.core.db import transaction
from app.core.errors import TwiggyError
from app.models import Cart, Chat, Dish, Restaurant, User, now
from app.services import cart_service, catalog_service, food_search, order_service, rules

log = logging.getLogger("genie")

LIMITS = (
    "allergens", "avoid", "removed", "diets", "max_total", "max_eta_minutes", "raised_from",
    "limits_set_at",
)
MAX_STEPS = 7
KEEP_MESSAGES = 30
TOLD_TO_THE_AI = 20  # of a long list. The customer sees all of it
SHOWS_FOOD = {"search_restaurants", "get_menu", "add_to_cart"}
MOST_AT_ONCE = 25  # a longer list is only shown after a yes
MOST_TO_ASK = 10  # sizes and restaurants, when one dish name fits more than one
RECOMMENDED = 5  # the best ones first. "Show more" brings all the others
ORDERS = {
    "price": lambda d: (d["price"], -d["rating"]), "eta": lambda d: (d["eta_minutes"], -d["rating"]),
    "rating": lambda d: (-d["rating"], d["price"]),
}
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
FITS_SEVERAL = {
    "error": "USER_MUST_CHOOSE",
    "message": "Nothing was added, because more than one dish fits what the user said. The app is asking them which one.",
}
NOT_ONE_PLACE = {
    "error": "NOT_ONE_RESTAURANT",
    "message": "The user didn't ask for one restaurant. Call search_restaurants with the cuisine or dish, without restaurant_name.",
}
NOT_WHAT_THEY_ASKED = {
    "error": "USER_MUST_CHOOSE",
    "message": "Nothing was added. We don't have what the user asked for, and they haven't agreed to anything else. "
    "Say that we don't have it, and ask them to pick from the other matches that the app shows.",
}
NOT_ASKED_TO_REMOVE = {
    "error": "NOT_ASKED_TO_REMOVE",
    "message": "Nothing was removed, because the user didn't ask for that. If the dish is blocked, tell them, and ask "
    "if they want it removed.",
}
SEARCH_FIRST = {
    "error": "SEARCH_FIRST",
    "message": "Nothing was added. The user has not seen this dish. Search for it first.",
}
SEARCH_NOW = (
    "[From the app, not from the customer] You didn't call a tool, so the customer sees no dishes. Call search_restaurants "
    "now for what they asked, with restaurant_name if they named a restaurant. Don't repeat your last sentence."
)
PICK_NOW = (
    "[From the app, not from the customer] The customer asked you to choose, so don't stop at the "
    "options. Add the best match with add_to_cart, then call preview_order. Say in one sentence what "
    "you picked."
)
TODAY = "today"  # beside the names of people, for "no eggs today"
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
        # The price and diet limits of an old chat end with it, unless food chosen under them is in the
        # cart. What it avoided for other people always ends.
        cart = cart_service.lock_cart(db, db.get(User, user_id))
        cart.removed = None  # the new chat has no old message to repeat it from
        cart_service.set_chat_foods(cart, set())
        if not cart.items:
            cart_service.forget_limits(cart)
        chat = Chat(user_id=user_id, title=text[:60])
        db.add(chat)
        db.flush()
        return chat.id


def chat_foods(messages: list[dict]) -> set[str]:
    """What this chat avoids until it ends: "no eggs today" and the allergies of other people. After
    their order too, because "also get a lemon rice" doesn't say who will eat it. It is worked out from
    the messages each time, so a new chat starts without it."""
    wishes = {food for m in messages for food in m.get("wishes", [])}
    return wishes | who.guests(who.in_chat(messages))


def wait_for_yes(db: Session, user_id: str, chat_id: str, preview_id: str, renewed: bool = False) -> None:
    """The website showed a preview in this chat, so a "yes" typed there now answers it. A renewed one
    only takes the place of the preview that was waiting for the yes."""
    if renewed and not db.scalar(select(Chat.id).where(Chat.id == chat_id, Chat.user_id == user_id, Chat.awaiting_yes)):
        return
    mine = update(Chat).where(Chat.user_id == user_id)
    db.execute(mine.values(awaiting_yes=False))
    shown = {"id": preview_id, "asked": False}
    db.execute(mine.where(Chat.id == chat_id).values(awaiting_yes=True, shown_preview=shown))


def block_for_chat(db: Session, user: User, chat_id: str) -> None:
    """The customer may open a chat and order from the menu, without writing a word in it."""
    if chat_id == "new":
        cart_service.set_chat_foods(cart_service.lock_cart(db, user), set())
    chat = db.get(Chat, chat_id)
    if chat and chat.user_id == user.id:
        _apply_chat(cart_service.lock_cart(db, user), user, chat.messages)


def _apply_chat(cart: Cart, user: User, messages: list[dict]) -> None:
    cart_service.set_chat_foods(cart, chat_foods(messages) - set(user.allergens))
    cart_service.set_chat_diets(cart, diet.in_chat(messages))


def _not_now(messages: list[dict]) -> set[str]:
    """What the customer said "no" to in our question, unless this chat named it again since."""
    foods: set[str] = set()
    for m in messages:
        foods = (foods | set(m.get("not_now", []))) - who.said(m.get("people") or {}) - set(m.get("wishes", []))
    return foods


def ordered_with_the_button(user_id: str) -> None:
    """The preview is used up, so a "yes" in the chat has nothing left to answer."""
    with transaction() as db:
        chat = db.scalar(select(Chat).where(Chat.user_id == user_id, Chat.awaiting_yes).with_for_update())
        if chat and chat.messages:
            chat.awaiting_yes, chat.shown_preview = False, None
            chat.messages = [*chat.messages[:-1], chat.messages[-1] | {"ordered": True}]


def _load(user_id: str, chat_id: str) -> tuple:
    """The chat so far, whether we just asked for a yes, the facts, the preview it showed, the cart."""
    with transaction() as db:
        user = db.get(User, user_id)
        chat = db.get(Chat, chat_id)
        saved = cart_service.lock_cart(db, user)
        # Each chat has its own guests and wishes, and another chat may be open in a second tab.
        if chat and chat.messages:
            _apply_chat(saved, user, chat.messages)
        cart = cart_service.cart_out(saved, user)
        facts = prompt.context(
            user, cart, order_service.recent_orders(db, user, 3), order_service.recent_orders(db, user),
            food_search.open_cuisines(db, user.city),
        )
        shown = chat.shown_preview if chat else None
        about = {
            "diet": user.diet, "budget": user.budget, "limit": cart.max_total,
        }
        return (chat.messages if chat else []), bool(chat and chat.awaiting_yes), facts, shown, [
            (item.dish_id, item.name) for item in cart.items
        ], about, sorted({*(saved.removed or []), *_not_now(chat.messages if chat else [])}), {
            "in_cart": {item.dish_id: item.quantity for item in cart.items}, "place": cart.restaurant_name, "words": food_search.known_words(db)["all"],
            "mine": {*user.allergens, *saved.allergens},
            "saved": {person["who"]: person["foods"] for person in user.others or []},
            "blocked": {*user.allergens, *saved.allergens, *(saved.avoid or [])},
        }


def _remember(user_id: str, limit: int, minutes: int) -> None:
    with transaction() as db:
        cart = cart_service.lock_cart(db, db.get(User, user_id))
        cart_service.remember_limits(cart, [], max_total=limit, max_eta_minutes=minutes, typed_by_user=True)


def _block(user_id: str, mine: set[str], in_this_chat: set[str], said_again: set[str]) -> set[str]:
    """Blocks all of it. Only the customer's own allergies are kept after this chat: returns the new ones."""
    with transaction() as db:
        user = db.get(User, user_id)
        cart = cart_service.lock_cart(db, user)
        # Not the list from the start of this turn: they may press Remove while the AI is thinking.
        cart.removed = sorted(set(cart.removed or []) - said_again) or None
        mine = mine - set(cart.removed or [])
        new = mine - set(user.allergens) - set(cart.allergens)
        if mine:
            cart_service.remember_limits(cart, sorted(mine - set(user.allergens)))
        cart_service.set_chat_foods(cart, in_this_chat - set(user.allergens))
        return new


def _remember_others(user_id: str, new: who.People) -> None:
    with transaction() as db:
        user = db.get(User, user_id, with_for_update=True)
        user.others = others.remember(user.others, new)


def _forget(user_id: str, gone: who.People, messages: list[dict]) -> set[str]:
    """Removes allergies for good. The same food of somebody else stays. Returns what nobody needs any more."""
    for m in messages:
        if m.get("people"):
            m["people"] = {n: [f for f in foods if f not in gone.get(n, [])] for n, foods in m["people"].items() if foods}
        if m.get("wishes") and gone.get(TODAY):
            m["wishes"] = [f for f in m["wishes"] if f not in gone[TODAY]]
    with transaction() as db:
        user = db.get(User, user_id, with_for_update=True)
        cart = cart_service.lock_cart(db, user)
        mine = set(gone.get(who.ME, []))
        user.allergens = [a for a in user.allergens if a not in mine]
        cart.allergens = [a for a in cart.allergens if a not in mine]
        user.others = [
            {"who": p["who"], "foods": left} for p in user.others or []
            if (left := [f for f in p["foods"] if f not in gone.get(p["who"], [])])
        ]
        free = who.said(gone) - {*user.allergens, *cart.allergens} - chat_foods(messages)
        cart.removed = sorted({*(cart.removed or []), *free}) or None
        cart_service.set_chat_foods(cart, chat_foods(messages) - set(user.allergens))
        return free


def _set_diet(user_id: str, diets: set[str]) -> None:
    with transaction() as db:
        cart_service.set_chat_diets(cart_service.lock_cart(db, db.get(User, user_id)), diets, ended=True)


def _left_out(user_id: str) -> tuple[set[str], set[str]]:
    with transaction() as db:
        user = db.get(User, user_id)
        cart = cart_service.lock_cart(db, user)
        return {*user.allergens, *cart.allergens} & rules.TRACKED, set(cart.avoid or []) & rules.TRACKED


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


def _orders_on_the_way(user_id: str) -> list[dict]:
    with transaction() as db:
        orders = order_service.recent_orders(db, db.get(User, user_id))
        return [order_service.order_out(o).model_dump() for o in orders if order_service.is_active(o)]


def _order_named(user_id: str, text: str, cart_place: str | None) -> str | None:
    """The order that "cancel my order from Sweet Co" means. None if it isn't clear, or may be about the cart."""
    with transaction() as db:
        orders = order_service.recent_orders(db, db.get(User, user_id))
        place = place_to_cancel(text, {o.restaurant_name for o in orders})
        if not place or place == cart_place:
            return None
        here = [o for o in orders if o.restaurant_name == place]
        open_ones = [o.id for o in here if order_service.order_out(o).can_cancel]
        if open_ones:
            return open_ones[0] if len(open_ones) == 1 else None
        return next((o.id for o in here if order_service.is_active(o)), here[0].id)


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
            first_kept = {
                "wishes": sorted({f for m in [*gone, messages[0]] for f in m.get("wishes", [])}),
                "people": who.merge(who.in_chat(gone), messages[0].get("people") or {}),
            }
            messages = [messages[0] | first_kept, *messages[1:]]
    with transaction() as db:
        if awaiting_yes:
            # A "yes" may only answer the newest question, not one in an older chat.
            db.execute(update(Chat).where(Chat.user_id == user_id).values(awaiting_yes=False))
        if chat := db.get(Chat, chat_id, populate_existing=True):
            chat.messages, chat.awaiting_yes, chat.updated_at = messages, awaiting_yes, now()
            chat.shown_preview = shown


def _dishes(user_id: str, ids: list[str]) -> list[dict]:
    """Dishes from a list we made earlier. Whatever was ruled out since then is left out."""
    with transaction() as db:
        user = db.get(User, user_id)
        limits = rules.limits_for(user, cart_service.lock_cart(db, user))
        found = {d.id: d for d in db.scalars(select(Dish).where(Dish.id.in_(ids)))}
        options = []
        for dish in (found[i] for i in ids if i in found):
            out = catalog_service.dish_out(dish, user, limits)
            if out.allowed and not (limits.max_total and dish.price > limits.max_total):
                place = {"restaurant_name": dish.restaurant.name, "restaurant_rating": dish.restaurant.rating}
                over = bool(user.budget and not limits.max_total and dish.price > user.budget)
                kept = {k: v for k, v in out.model_dump().items() if k in OPTION_FIELDS}
                options.append({**place, "quantity": 1, **kept, "over_usual_budget": over})
        return options


def _open_places(user_id: str) -> list[dict]:
    with transaction() as db:
        user = db.get(User, user_id)
        places = db.scalars(select(Restaurant).where(Restaurant.city == user.city, Restaurant.is_open).order_by(Restaurant.name))
        sold: dict[str, set[str]] = {}
        for place, dish in db.execute(select(Dish.restaurant_id, Dish.name).join(Dish.restaurant).where(Restaurant.city == user.city, Restaurant.is_open)):
            sold.setdefault(place, set()).add(choice.base_name(dish))
        return [{"name": p.name, "cuisine": p.cuisine, "rating": p.rating, "dishes": sold.get(p.id, set())} for p in places]


def _place_name(restaurant_id: str) -> str:
    with transaction() as db:
        place = db.get(Restaurant, restaurant_id.strip().upper())
        return place.name if place else ""


def dish_options(found: list[dict], preview: dict | None, max_total: int | None, turns: bool = True) -> list[dict]:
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
        # New places and dishes first, then the restaurants take turns: with a long list, the best rated one
        # had 10 of 25. If the customer wants the cheapest or the fastest first, only that order counts.
        # Whatever is left, and everything above the usual budget, goes to the end.
        name = choice.base_name(dish["name"])
        repeats = (
            0 if not turns or not from_place[place["name"]] and name not in dishes_seen
            else max(1, from_place[place["name"]])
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
    user_id: str, chat_id: str, text: str, arrived: float | None = None, filters: dict | None = None,
) -> AsyncIterator[dict]:
    """Handles one message. Yields events: chat, text, tool, preview, options, order, done."""
    messages, awaiting_yes, facts, shown, cart, about, removed, known = await run_in_threadpool(
        _load, user_id, chat_id
    )
    cancelling = shown.get("cancel") if shown else None  # the last question was "cancel it?"
    if cancelling or refuses(text):
        shown = None  # after a "no", an old preview can't be confirmed any more
    turn = Turn(user_id, [*messages, {"role": "user", "content": text}], cart, about, shown)
    turn.arrived = arrived or time.time()
    turn.removed = removed
    turn.others = known
    turn.filters = {k: v for k, v in ((filters or {}) | choice.rating_said(text)).items() if v and v != "best"}
    turn.keeps_order = bool(cancelling) and refuses(text) and not is_yes_to_cancel(text)
    last_reply = next((m["content"] or "" for m in reversed(messages) if m["role"] == "assistant"), "")
    problem = None
    yield {"type": "chat", "chat_id": chat_id}
    try:
        # Code decides whether to order or cancel. The AI is not asked. A yes answers the last
        # question, so a yes to "cancel it?" can never place another order.
        if cancelling and awaiting_yes and is_yes_to_cancel(text):
            steps = turn.cancel(cancelling)
        elif not cart and (cancelling or not awaiting_yes) and asks_to_cancel_all(text) and (
            on_the_way := await run_in_threadpool(_orders_on_the_way, user_id)
        ):
            steps = turn.start_cancelling_all(on_the_way)
        elif cancelling and awaiting_yes and only_ok(text):
            steps = turn.ask_for_a_clear_yes(cancelling)
        elif cancelling and awaiting_yes and only_polite(text):
            steps = turn.keep_order()
        elif gone := turn.may_forget():
            # Before the next lines: this yes is about an allergy, and must never place an order.
            steps = turn.forget(gone)
        elif (is_one := turn.answer_about_allergy()) is not None:
            steps = turn.after_saving(is_one, facts)
        elif question := turn.question_about_others():
            steps = turn.after_the_question(question, facts)
        elif turn.pending("show_all") and not is_explicit(text) and (
            refuses(text) and len(text.split()) <= 3 or choice.YES_SHOW.fullmatch(text) or choice.asks_for_every_dish(text)
        ):
            steps = turn.after_show_all(refuses(text))
        elif is_clear_yes(text) and not cancelling and (awaiting_yes or is_explicit(text)):
            if not awaiting_yes and not may_confirm_later(text, last_reply):
                turn.shown = None  # so it shows the order again and asks, instead of placing it
            steps = turn.place()
        elif (
            asks_to_cancel_order(text) and not cart and not awaiting_yes
            and (only := await run_in_threadpool(_only_order_to_cancel, user_id))
        ):
            steps = turn.start_cancelling(only)
        elif not cancelling and "cancel" in text.lower() and (
            named := await run_in_threadpool(_order_named, user_id, text, turn.others.get("place"))
        ):
            steps = turn.start_cancelling(named)
        elif (asked := turn.asked_to_forget())[0]:
            steps = turn.ask_to_forget(*asked)
        elif choice.asks_for_every_dish(text) and not cancelling:
            steps = turn.every_dish()
        elif len(turn.list) > MOST_AT_ONCE and choice.says_all(text) and (
            choice.asks_for_the_list_again(text) == (True, 1000) or choice.asks_for_more(text)
        ):
            steps = turn.ask_to_show_all()
        elif turn.list and (again := choice.asks_for_the_list_again(text))[0]:
            steps = turn.show_again(again[1])
        elif turn.list and choice.asks_for_more(text):
            steps = turn.show_more()
        elif ask := turn.sort_out_others():
            steps = turn.ask_about_others(ask)
        elif not cancelling and (dishes := turn.answered_dish() or turn.named_on_screen()):
            steps = turn.add_or_ask(dishes, facts)
        elif turn.answered_place():
            steps = turn.think(facts)
        else:
            steps = turn.think(facts)
        async for event in steps:
            yield event
        if line := await turn.settle():
            yield turn.say(f"\n\n{line}")
    except TwiggyError as e:
        yield turn.say(e.message)
    except openai.OpenAIError as e:
        # The body holds the reason, such as a wrong key or no credit left.
        log.warning("AI call failed: %s %s", type(e).__name__, str(getattr(e, "body", e))[:900])
        busy = isinstance(e, openai.RateLimitError)
        problem = "ai_busy" if busy else "ai_error"
        yield turn.say(
            turn.phrase("used up" if re.search(r"per ?day", f"{e} {getattr(e, 'body', '')}", re.IGNORECASE) else "busy") if busy else
            "I couldn't reach the AI service. Your cart is saved, and you can still edit it "
            "and order with the buttons."
        )
        turn.asked_again = True  # no use in asking it now
        if line := await turn.settle():  # an allergy counts, whatever happened to the AI
            yield turn.say(f"\n\n{line}")
    if turn.unsure:
        turn.messages[-1]["ask_allergy"] = turn.unsure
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
        self.found: list[dict] | None = None  # this turn's search or menu, all of it
        newest = next((m for m in reversed(messages) if m.get("list")), {})
        self.list = newest.get("list", [])  # everything that fitted the last search, best first
        self.on_screen = newest.get("on_screen", 0)  # how many of them the customer has seen
        words = self.user_text.lower()
        self.seen |= {
            dish_id: name for dish_id, name, *_ in self.list[: self.on_screen] if choice.base_name(name) in words
        }
        self.picked = choice.by_number(self.user_text, self.list[: self.on_screen])
        self.everything: list[dict] = []
        self.to_ask: list[list] = []  # dishes that all fit what they said
        self.filters: dict = {}  # set on the screen or said in this message, so the AI can't forget them
        self.places: list[dict] = []  # the answer to "which restaurants are there?"
        self.turns = True  # restaurants take turns in the list, unless it is sorted by price or time
        self.must_choose = False
        self.to_cancel: dict | None = None
        self.based_on: list[str] = []
        self.max_total: int | None = None
        self.cart_changed = False
        self.removed: list[str] = []  # foods the customer took off with the Remove button
        self.said_again: set[str] = set()  # and then named again
        self.heard: set[str] = set()  # allergies found by code, and nobody said yet whose they are
        self.told: set[str] = set()  # the part of it that the customer's own words name
        self.known: who.People = {}  # from the newest message
        self.saved: set[str] = set()
        self.unsure: who.People = {}  # may be an allergy, or just for today
        self.others: dict = {"saved": {}, "blocked": set(), "mine": set(), "in_cart": {}}  # what we remember about other people
        self.agreed: who.People = {}  # the part of it that counts this time
        self.declined: who.People = {}
        self.wanted: set[str] = set()  # the AI says that they want to eat it
        self.to_be_safe: set[str] = set()  # nobody could tell, so it is left out of this chat
        self.not_here = False  # they asked for something that we don't have
        self.told_what_is_left_out = False
        self.confirmed: set[str] = set()  # "yes, it's an allergy"
        self.asked_again = self.settled = False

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
        refused = choice.STOPS.search(self.user_text) or choice.TURNS_DOWN.search(self.user_text)
        if dish_id in {dish[0] for dish in self.picked.values()} and not refused:
            return True
        if dish_id in in_cart and args.get("quantity") != 0 and choice.only_asks(self.user_text):
            return False  # "is it spicy?" must not turn one dosa into seven
        named = choice.base_name(self.seen.get(dish_id, "?")) in self.spelled().lower()
        if self.picked and not named and dish_id not in in_cart:
            return args.get("quantity") == 0  # they said "number 57", and this is another dish
        return args.get("quantity") == 0 or choice.may_add(
            self.spelled(), dish_id, in_cart, self.seen, self.found
        )

    def keep_to_what_they_said(self, args: dict) -> dict | None:
        """The AI sometimes added two when nobody said two, or took a dish out by itself. Changes the
        amount to what the customer said, or returns why the call is refused."""
        dish_id, amount = str(args.get("dish_id", "")).strip().upper(), args.get("quantity", 1)
        have, text = self.others["in_cart"].get(dish_id, 0), self.user_text
        if args.get("replace_cart") and self.others["in_cart"] and not choice.may_replace_cart(text):
            del args["replace_cart"]  # then the tool tells it to ask first
        if not isinstance(amount, int):
            return None
        if amount == 0:
            return None if not have or choice.may_take_out(text) else NOT_ASKED_TO_REMOVE
        if have:
            args["quantity"] = choice.amount_they_mean(text, amount, have)
        elif amount > 1:
            said = choice.amounts_in(text)
            recent = " ".join(self.typed[-3:])
            if self.picked and choice.is_only_a_number(text):
                said = []  # "45" picks number 45 in the list
            if people.someone_else_eats(text):
                return None
            if len(said) == 1 and 0 < said[0] <= cart_service.MAX_IN_CART:
                args["quantity"] = said[0]
            elif not said and (amount in self.picked or not choice.says_an_amount(recent)):
                args["quantity"] = 1
        return None

    def is_a_substitute(self, args: dict) -> bool:
        """"Order sushi, you choose": we have none, so another dish needs their yes first."""
        dish_id = str(args.get("dish_id", "")).strip().upper()
        names = {d["dish_id"]: d["name"] for place in self.found or [] for d in place["dishes"]} | self.seen
        return self.not_here and args.get("quantity") != 0 and dish_id not in self.others["in_cart"] and (
            choice.base_name(names.get(dish_id, "?")) not in self.user_text.lower())

    async def forgotten_portions(self) -> dict | None:
        """"Chicken biryani for two", "you choose", and the AI added one. Two different dishes are already
        enough for two, so this looks at the whole cart, right before the preview."""
        if self.cart or not self.cart_changed or not choice.LEAVES_IT_TO_US.search(self.user_text):
            return None
        many = choice.for_how_many(self.typed)
        worked, cart = await call_tool(self.user_id, "view_cart", {}) if many else (False, {})
        if worked and len(cart["items"]) == 1 and cart["items"][0]["quantity"] == 1:
            return {"dish_id": cart["items"][0]["dish_id"], "quantity": many}
        return None

    async def run_tool(self, name: str, args: dict) -> tuple[dict, bool, dict]:
        self.tool_count += 1
        if name == "search_restaurants":
            args = self.with_filters(args)
            self.turns = args.get("sort_by", "best") == "best"
            worked, result, self.everything = await search_all(self.user_id, args)
        else:
            worked, result = await call_tool(self.user_id, name, args)
        if name == "get_menu" and worked and self.filters:
            result["dishes"] = self.filtered(result["dishes"])
            result["note"] = f"Only dishes that fit the customer's filters: {self.filters}."
        event = {"type": "tool", "name": name, "args": args, "ok": worked}
        if not worked:
            event["message"] = result["message"]
        return event, worked, result

    def with_filters(self, args: dict) -> dict:
        """A number keeps the stricter one. "Cheap" and the order only count if this message didn't ask for another."""
        args = dict(args)
        for field, value in self.filters.items():
            old = args.get(field)
            if field in ("price_level", "sort_by"):
                args[field] = old if old and old != "best" else value
            else:
                old = old if isinstance(old, (int, float)) else 0
                args[field] = min(old or value, value) if field == "max_price" else max(old, value)
        return args

    def filtered(self, dishes: list[dict]) -> list[dict]:
        """The same filters for a menu or an older list, which no search made."""
        dishes = [d for d in dishes if self.fits_filters(d)]
        level, order = self.filters.get("price_level"), self.filters.get("sort_by")
        if dishes and level:
            middle = median(d["price"] for d in dishes)
            dishes = [d for d in dishes if (d["price"] <= middle if level == "cheap" else d["price"] >= middle)]
        return sorted(dishes, key=ORDERS[order]) if order in ORDERS else dishes

    def fits_filters(self, dish: dict) -> bool:
        most = self.filters.get("max_price")
        return (
            dish["rating"] >= self.filters.get("min_rating", 0) and (not most or dish["price"] <= most)
            and dish.get("restaurant_rating", 5) >= self.filters.get("min_restaurant_rating", 0)
        )

    async def from_list(self, dishes: list[list]) -> list[dict]:
        """Dishes of an older list, without what was ruled out or filtered out since then."""
        found = await run_in_threadpool(_dishes, self.user_id, [d[0] for d in dishes])
        return self.filtered(found)

    def show(self, preview: dict) -> dict:
        self.awaiting_yes = True
        self.shown = {
            "id": preview["confirmation_id"], "asked": False,
        }
        return {"type": "preview", "preview": preview}

    def before_the_yes(self, preview: dict) -> str:
        """What the customer should know, and then the only question that a yes can answer."""
        lines = [phrases.translate(w, self.lang) for w in preview["warnings"]]
        if refused := self.refused_before():
            lines.insert(0, self.phrase("not in it", dish=refused[0], why=refused[1]))
        return " ".join([*lines, self.phrase("place")])

    def refused_before(self) -> tuple[str, str] | None:
        """We couldn't add a dish, and now they say "ok, let's order it". The preview shows the older cart."""
        if self.cart_changed or not re.search(r"\b(?:it|this|that|yeh|ise)\b", self.user_text, re.IGNORECASE):
            return None
        start = max((i for i, m in enumerate(self.messages[: self.user_index]) if m["role"] == "user"), default=0)
        for m in reversed(self.messages[start : self.user_index]):
            if m["role"] == "tool" and '"DISH_BLOCKED"' in m["content"]:
                about = json.loads(m["content"])["message"].split(". It can't be added")[0]
                name = next((n for n in sorted(self.seen.values(), key=len, reverse=True) if about.startswith(f"{n} ")), None)
                return (name, about.removeprefix(name).strip()) if name else None
            if m["role"] == "tool" and '"blocked_because":["' in m["content"]:  # a menu shows them too
                dishes = json.loads(m["content"]).get("dishes", [])
                asked = which.same_dish(self.messages[start]["content"] or "", [[d["dish_id"], d["name"], "", 0] for d in dishes])
                blocked = [d["blocked_because"] for d in dishes if d["dish_id"] in {a[0] for a in asked}]
                if blocked and all(blocked):
                    return choice.base_name(asked[0][1]).title(), " and ".join(blocked[0])
        return None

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
                self.messages[-1]["ordered"] = True  # for the next order, we may ask about others again
                order = result["order"]
                yield {"type": "order", "order": order}
                yield self.say(self.phrase(
                    "done", restaurant=order["restaurant_name"], total=order["total"],
                    minutes=order["eta_minutes"],
                ))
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
                "message": self.phrase(
                    "too late", restaurant=order["restaurant_name"], status=self.phrase(order["status"]),
                    food=", ".join(f"{i['quantity']} x {i['name']}" for i in order["items"]),
                ),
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

    async def start_cancelling_all(self, on_the_way: list[dict], first: str = "") -> AsyncIterator[dict]:
        """One question for all of them, and it names those that it is too late for."""
        def food(order: dict) -> str:
            return ", ".join(f"{i['quantity']} x {i['name']}" for i in order["items"])

        can = [o for o in on_the_way if o["can_cancel"]]
        lines = [first, *(
            self.phrase("too late", restaurant=o["restaurant_name"], food=food(o), status=self.phrase(o["status"]))
            for o in on_the_way if not o["can_cancel"]
        )]
        if len(can) == 1:
            self.to_cancel = can[0]
        elif can:
            self.awaiting_yes, self.shown = True, {"cancel": [o["order_id"] for o in can]}
            lines.append(self.phrase(
                "cancel all?", count=len(can), total=sum(o["total"] for o in can),
                lines="\n".join(f"• {o['restaurant_name']} ({food(o)}), ₹{o['total']}" for o in can),
            ))
        if text := "\n\n".join(line for line in lines if line):
            yield self.say(text)
        if self.to_cancel:
            yield self.cancel_question()

    async def ask_for_a_clear_yes(self, asked: str | list[str]) -> AsyncIterator[dict]:
        """They said "ok". The same question again, instead of "I kept your order"."""
        ids = [asked] if isinstance(asked, str) else asked
        orders = [o for o in await run_in_threadpool(_orders_on_the_way, self.user_id) if o["order_id"] in ids]
        async for event in self.start_cancelling_all(orders, self.phrase("clear yes")) if orders else self.keep_order():
            yield event

    async def cancel(self, asked: str | list[str]) -> AsyncIterator[dict]:
        """The user said a clear yes to our question about cancelling this order, or all of these."""
        for n, order_id in enumerate([asked] if isinstance(asked, str) else asked):
            if n:
                yield self.say("\n\n")
            async for event in self.cancel_one(order_id):
                yield event

    async def cancel_one(self, order_id: str) -> AsyncIterator[dict]:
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

    def best_of(self, options: list[dict], many: int) -> dict:
        return {
            "type": "options", "options": options[:many], "based_on": self.based_on, "first": 1,
            "total": len(options),
        }

    @staticmethod
    def numbered(options: list[dict], first: int) -> str:
        return "\n".join(
            f"{n}. {o['name']}, {o['restaurant_name']}, ₹{o['price']}" for n, o in enumerate(options, first)
        )

    def keep_list(self, options: list[dict], on_screen: int) -> None:
        for m in self.messages:
            m.pop("list", None)  # only the newest list can be continued
            m.pop("on_screen", None)
        kept = [[o["dish_id"], o["name"], o["restaurant_name"], o["price"]] for o in options]
        self.messages[-1] |= {"list": kept, "on_screen": min(on_screen, len(kept))}

    async def show_more(self) -> AsyncIterator[dict]:
        """The rest of the last list. The AI isn't needed for that, so it costs nothing."""
        seen, rest = self.list[: self.on_screen], self.list[self.on_screen :]
        options = await self.from_list(rest)
        if not options:
            yield self.say(self.phrase("no more"))
            return
        now = options[:MOST_AT_ONCE]
        left = len(options) - len(now)
        yield self.say(self.phrase("next", count=len(now), left=left) if left else self.phrase("rest"))
        self.based_on = []
        yield self.best_of(options, len(now)) | {
            "first": len(seen) + 1, "replaces": choice.dish_to_replace(" ".join(self.typed[-3:]), self.cart),
        }
        self.messages[-1]["content"] += "\n\n" + self.numbered(now[:TOLD_TO_THE_AI], len(seen) + 1)
        shown = [dict(zip(("dish_id", "name", "restaurant_name", "price"), dish, strict=True)) for dish in seen]
        self.keep_list([*shown, *options], len(shown) + len(now))

    def named_on_screen(self) -> list[list]:
        """They typed the name of a dish in the list, which is the same as pressing it. More than one is left if
        it comes in several sizes, or from several restaurants."""
        same = which.same_dish(self.spelled(), self.list)
        swapping = len(self.typed) > 1 and choice.dish_to_replace(self.typed[-2], self.cart)
        if not same or swapping or not which.only_names_a_dish(self.spelled(), same):
            return []
        fits = which.narrow(self.spelled(), same, self.others.get("place"))
        if any(d[0] in self.others["in_cart"] for d in fits) or self.cart and fits[0][2] != self.others.get("place"):
            return []  # another restaurant: the AI asks before it replaces the cart
        return fits

    def pending(self, key: str) -> dict | None:
        """Our own question, if it was the last thing we said."""
        before = self.messages[: self.user_index]
        return before[-1].get(key) if before else None

    def answered_dish(self) -> list[list]:
        if not self.pending("which_dish") or any(d[0] in self.others["in_cart"] for d in self.list):
            return []  # they pressed one already
        return which.dish_answer(self.spelled(), self.list)

    def amount_said(self) -> int:
        """"Order 10 paneer biryani" is still 10 after they said which one."""
        said = [n for n in choice.amounts_in(self.user_text) if n <= cart_service.MAX_IN_CART]
        if len(said) == 1 and which.by_position(self.user_text, 99) is None:
            return max(1, said[0])
        if question := self.pending("which_dish"):
            return question["quantity"]
        return 1 if self.cart else choice.for_how_many(self.typed) or 1

    async def add_or_ask(self, fits: list[list], facts: str) -> AsyncIterator[dict]:
        many = self.amount_said()
        if which.several(fits):
            async for event in self.ask_which_dish(fits, many):
                yield event
            return
        dish = fits[0]
        event, worked, _ = await self.run_tool("add_to_cart", {"dish_id": dish[0], "quantity": many})
        if not worked:  # closed or blocked since then, or the order is full
            async for other in self.think(facts):
                yield other
            return
        yield event
        self.cart_changed = True
        async for other in self.show_preview(self.phrase("added", dish=dish[1], place=dish[2])):
            yield other
        if also := (self.pending("which_dish") or {}).get("also"):
            yield self.say("\n\n" + self.phrase("also asked", dishes=", ".join(also)))

    def within(self, options: list[dict], many: int, limit: int) -> tuple[list[dict], str]:
        """The limit is for all of them together. What is left, and what to say if that is nothing."""
        least = min(o["price"] for o in options) * many
        too_dear = self.phrase("too dear together", many=many, least=least, limit=limit)
        return [o for o in options if o["price"] * many <= limit], too_dear

    async def ask_which_dish(self, fits: list[list], many: int) -> AsyncIterator[dict]:
        options = [o | {"quantity": many} for o in await self.from_list(fits)]
        if not options:
            yield self.say(self.phrase("no more"))
            return
        if many > 1 and (limit := self.about.get("limit")):
            options, too_dear = self.within(options, many, limit)
            if not options:
                yield self.say(too_dear)
                return
        places = len({o["restaurant_name"] for o in options})
        self.based_on = []
        yield self.say(self.phrase(
            "which dish" if places > 1 else "which size", dish=options[0]["name"].split(" (")[0],
            count=len(options), places=places, place=options[0]["restaurant_name"],
        ))
        shown = min(len(options), MOST_TO_ASK)
        yield self.best_of(options, shown) | {"replaces": None, "asked": True}
        self.messages[-1]["content"] += "\n\n" + self.numbered(options[:shown], 1)
        if len(options) > shown:
            yield self.say("\n\n" + self.phrase("more", shown=shown, count=len(options)))
        self.keep_list(options, shown)
        name = which.plain(choice.base_name(options[0]["name"]))
        added = {which.plain(choice.base_name(self.seen.get(d, ""))) for d in self.others["in_cart"]}
        also = [n for n in self.dishes_named() if n != name and n not in added]
        self.messages[-1]["which_dish"] = {"quantity": many, "also": [n.title() for n in also]}

    def dishes_named(self) -> list[str]:
        """"A masala dosa and a lemon rice": every dish in the message, as far as our lists have it."""
        names = [d["name"] for p in self.found or [] for d in p["dishes"]] + [d[1] for d in self.list] + [*self.seen.values()]
        return which.named_in(self.spelled(), names)

    def fits_several(self, dish_id: str) -> list[list]:
        """The AI wants to add a dish. All that the customer could have meant, if they didn't say which."""
        text = self.spelled()
        if self.picked or dish_id in self.others["in_cart"] or which.WE_MAY_CHOOSE.search(text) or set(which.plain(text).split()) & set(which.ORDINALS):
            return []
        dishes = self.list
        if self.found:
            dishes = [[d["dish_id"], d["name"], p["name"], d["price"]] for p in self.found for d in p["dishes"] if d["allowed"]]
        same = which.same_dish(text, dishes)
        this = next((which.plain(choice.base_name(d[1])) for d in dishes if d[0] == dish_id), "")
        if not same and this in which.named_in(text, [d[1] for d in dishes]):  # "a masala dosa and a lemon rice"
            same = [d for d in dishes if which.plain(choice.base_name(d[1])) == this]
        if dish_id not in {d[0] for d in same}:
            return []
        fits = which.narrow(text, same, self.others.get("place"))
        return fits if which.several(fits) else []

    def answered_place(self) -> bool:
        """"Urban co" to "which one?": the first request goes on, now with the full name."""
        question = self.pending("which_place")
        name = which.place_answer(self.spelled(), question["names"]) if question else None
        if not name:
            return False
        self.user_text = f"{question['request']}, any of them" if name == "any" else f"{question['request']}. From {name}"
        return True

    def spelled(self) -> str:
        """What they typed, with the names of our dishes and restaurants spelled right."""
        return which.fix_spelling(self.user_text, self.others.get("words") or set())

    async def ask_which_place(self) -> dict | None:
        """"Order from the urban restaurant", and there are three. The AI took all of them, or just one."""
        places = await run_in_threadpool(_open_places, self.user_id)
        text = self.spelled()
        foods = {w for p in places for name in p["dishes"] for w in name.split()}  # "crab masala" isn't Masala House
        names = choice.which_places(text, [p["name"] for p in places], foods)
        if not names:
            return None
        those = [p for p in places if p["name"] in names]
        # "Dabeli from urban": only those that sell it. With one left, there is nothing to ask.
        dish = which.same_dish(text, [["", name, "", 0] for p in places for name in p["dishes"]])
        if selling := [p for p in those if dish and dish[0][1] in p["dishes"]]:
            those = selling
        here = next((p["name"] for p in those if p["name"] == self.others.get("place")), None)
        if here and re.search(r"\b(?:add|also|more|another|too|bhi|aur)\b", text, re.IGNORECASE):
            those = [p for p in those if p["name"] == here]  # one more from where the cart is from
        if len(those) == 1:
            self.user_text = f"{self.user_text}. From {those[0]['name']}"
            return None
        lines = "\n".join(f"{n}. {p['name']}, {p['cuisine']}, ★ {p['rating']}" for n, p in enumerate(those, 1))
        self.forget_list()
        question = self.say(f"{self.phrase('which of them', count=len(those))}\n\n{lines}")
        self.messages[-1]["which_place"] = {"names": [p["name"] for p in those], "request": self.user_text}
        return question

    def forget_list(self) -> None:
        """"The second one" is about these restaurants now, not about a dish from an older list."""
        for m in self.messages:
            m.pop("list", None)
            m.pop("on_screen", None)

    def list_places(self, many: int) -> dict:
        """The AI only listed five, or stopped early. Without numbers: "1" picks a dish, not a restaurant."""
        def minutes(place: dict) -> int:
            return min(d["eta_minutes"] for d in place["dishes"])

        near = choice.NEAR.search(self.user_text)
        places = sorted(self.places, key=minutes) if near else self.places
        shown = places[:many]
        lines = "\n".join(f"• {p['name']}, {p['cuisine']}, ★ {p['rating']}, from {minutes(p)} min" for p in shown)
        intro = self.phrase(
            "places" if len(shown) < len(places) else "all places",
            shown=len(shown), count=len(places), order=self.phrase("nearest") if near else "",
        )
        self.forget_list()
        return self.say(f"{intro}\n\n{lines}\n\n{self.phrase('which place')}")

    async def every_dish(self, sure: bool = False) -> AsyncIterator[dict]:
        """"Show me all dishes": five to start with, how many there are, and a question. Not 450 cards at once."""
        event, worked, result = await self.run_tool("search_restaurants", {})
        yield event
        options = dish_options(self.everything, None, None, self.turns) if worked else []
        if not options:
            yield self.say((result.get("note") if worked else result["message"]) or self.phrase("no more"))
            return
        self.based_on = result["based_on"]
        if sure or len(options) <= MOST_AT_ONCE:
            yield self.say(self.phrase("all of them", count=len(options)))
            yield self.best_of(options, len(options)) | {"replaces": None}
            self.messages[-1]["content"] += "\n\n" + self.numbered(options[:TOLD_TO_THE_AI], 1)
            self.keep_list(options, len(options))
            return
        question = self.phrase("show all?", count=len(options), places=len({o["restaurant_name"] for o in options}))
        if older := len(self.list) > self.on_screen:
            question += "\n\n" + self.phrase("or the last list")
        yield self.say(question)
        if not older:
            yield self.best_of(options, RECOMMENDED) | {"replaces": None}
            self.messages[-1]["content"] += "\n\n" + self.numbered(options[:RECOMMENDED], 1)
            self.keep_list(options, RECOMMENDED)
        self.messages[-1]["show_all"] = "city"

    async def ask_to_show_all(self) -> AsyncIterator[dict]:
        """The same question for the list on the screen, if it is long."""
        yield self.say(self.phrase("show all?", count=len(self.list), places=len({d[2] for d in self.list})))
        self.messages[-1]["show_all"] = "list"

    async def after_show_all(self, no: bool) -> AsyncIterator[dict]:
        if no:
            yield self.say(self.phrase("not all"))
            return
        steps = self.show_again(1000, "all of them") if self.pending("show_all") == "list" else self.every_dish(sure=True)
        async for event in steps:
            yield event

    async def show_again(self, many: int | None, intro: str = "again") -> AsyncIterator[dict]:
        """The list from its first dish. The AI used to say "here they are" and showed nothing."""
        options = await self.from_list(self.list)
        if not options:
            yield self.say(self.phrase("no more"))
            return
        many = many or max(self.on_screen, RECOMMENDED)
        self.based_on = []
        yield self.say(self.phrase(intro, count=len(options)))
        yield self.best_of(options, many) | {"replaces": None}
        self.messages[-1]["content"] += "\n\n" + self.numbered(options[: min(many, TOLD_TO_THE_AI)], 1)
        if len(options) > many:
            yield self.say("\n\n" + self.phrase("more", shown=many, count=len(options)))
        self.keep_list(options, many)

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
            self.found, self.based_on = self.everything, result["based_on"]
            yield self.say("\n\nHere is what I found that fits you.")
        else:
            yield self.say("\n\nI couldn't find anything else that fits you right now.")

    async def block(self) -> None:
        """Every allergy, whoever has it, before anything is searched or added."""
        mine = {f for f in self.known.get(who.ME, []) if f not in self.not_allergies()}
        chat = chat_foods(self.messages) | self.heard | set(self.known.get(who.ME, []))
        self.saved |= await run_in_threadpool(_block, self.user_id, mine, chat, self.said_again)

    def came_back(self, foods: set[str]) -> None:
        """Said again, so it is blocked again, although it was removed before."""
        self.said_again |= foods & set(self.removed)
        self.removed = [f for f in self.removed if f not in foods]

    def known_before(self) -> who.People:
        """What this chat told us, without the foods that the customer removed since."""
        gone = {*self.removed, *self.said_again}
        earlier = who.in_chat(self.messages[: self.user_index])
        return {name: [f for f in foods if f not in gone] for name, foods in earlier.items()}

    def not_allergies(self) -> set[str]:
        """"No eggs today" is about today, even if the AI calls it an allergy, now or later in the chat.
        But "eggs make my throat close", said after it, is one."""
        now = set(self.messages[self.user_index].get("wishes", []))
        before = {f for m in self.messages for f in m.get("wishes", [])} - arguments.named(self.user_text)
        return (now | before) - self.told - self.confirmed

    async def note(self, sent: dict) -> None:
        """Takes what the AI says about people out of its call."""
        extra = sent.pop("extra_allergens", None)  # not offered to it, but it may know the name
        not_wanted = sent.pop("not_wanted", None)
        found = who.read(sent.pop("people", None))

        def still(foods: object) -> set[str]:
            foods = who.clean(foods) if isinstance(foods, list | str) else []
            return arguments.without_removed(foods, self.removed, self.user_text)

        # "ravi" is the "Ravi" that we know.
        names = {n.lower(): n for n in [*self.others["saved"], *who.in_chat(self.messages)]}
        found = others.without_pronouns(found, self.typed, who.in_chat(self.messages))
        found = others.sort_by_words(self.user_text, found, self.typed[:-1])
        found = {names.get(name.lower(), name): sorted(still(foods)) for name, foods in found.items()}
        newest = self.messages[self.user_index]
        found = self.only_clear(found)
        newest["wishes"] = sorted({*newest["wishes"], *(still(not_wanted) - self.heard - who.said(found))})
        guests = who.guests(who.in_chat(self.messages)) - set(self.removed)
        self.heard |= still(extra) - self.not_allergies() - guests
        who.merge(self.known, found)
        newest["people"] = self.known
        self.came_back({*who.said(found), *self.heard, *newest["wishes"]})
        await self.block()

    def only_clear(self, found: who.People) -> who.People:
        """Without what is only a wish for today. What could be either is kept, and marked as unsure."""
        newest = self.messages[self.user_index]
        clear = unsure.says_allergy(self.user_text, self.messages[: self.user_index])
        today, earlier = set(newest["wishes"]), self.known_before()
        before = {f for m in self.messages[: self.user_index] for f in m.get("wishes", [])}
        kept: who.People = {}
        for name, foods in found.items():
            known = {*(self.others["mine"] if name == who.ME else self.others["saved"].get(name, [])),
                     *earlier.get(name, []), *self.known.get(name, [])}
            for food in foods:
                sure = unsure.is_clear(food, self.user_text, clear, self.told)
                if food not in known and (food in today or food in before and not sure and food not in self.told):
                    newest["wishes"] = sorted({*newest["wishes"], food})
                    continue
                kept.setdefault(name, []).append(food)
                if food not in known and not sure and food in rules.TRACKED:
                    who.merge(self.unsure, {name: [food]})
        self.confirmed |= set(kept.get(who.ME, []))
        return kept

    def keep_diet(self, args: dict) -> None:
        """A diet that only the AI understood, such as one in Tamil. It must not forget it later either."""
        wanted, newest = args.get("diet"), self.messages[self.user_index]
        if wanted in ("veg", "jain", "eggetarian") and wanted != self.about["diet"] and "diet" not in newest:
            if wanted not in diet.in_chat(self.messages):
                newest["diet"] = {"is": wanted, "always": False}

    def answer_about_allergy(self) -> bool | None:
        last = self.messages[self.user_index - 1] if self.user_index else {}
        if not (saved := last.get("ask_allergy")):
            return None
        # "Just today, and no eggs": the second half is about something new, and the AI goes on with it.
        parts = [p for p in re.split(r"[,.;!?\n।]|\b(?:and|but|aur)\b", self.user_text) if not arguments.named(p) - who.said(saved)]
        return unsure.answered(", ".join(parts))

    async def after_saving(self, is_one: bool, facts: str) -> AsyncIterator[dict]:
        """The answer to "if it's only for today, say just today"."""
        saved = self.messages[self.user_index - 1]["ask_allergy"]
        only = arguments.named(self.user_text) & who.said(saved)  # "peanut just today"
        about = {n: left for n, foods in saved.items() if (left := [f for f in foods if not only or f in only])}
        foods = f"**{phrases.foods(who.said(about), self.lang)}**"
        if not is_one:
            self.messages[self.user_index]["wishes"] = sorted(who.said(about))
            await run_in_threadpool(_forget, self.user_id, about, self.messages)
            self.others["mine"] = set(self.others["mine"]) - set(about.get(who.ME, []))
            self.others["saved"] = {n: [f for f in f_ if f not in about.get(n, [])] for n, f_ in self.others["saved"].items()}
        if unsure.is_only_an_answer(self.user_text, who.said(saved)):
            self.settled = True
            yield self.say(self.phrase("stays" if is_one else "just today", foods=foods))
            return
        async for event in self.think(facts, today=set() if is_one else who.said(about)):
            yield event

    def asked_to_forget(self) -> tuple[who.People, bool]:
        """"Remove my peanut allergy". Only the customer's own words can start this, never the AI."""
        saved = who.merge(
            {n: list(f) for n, f in self.others["saved"].items()},
            {n: f for n, f in who.in_chat(self.messages).items() if n != who.ME},
        )
        last = next((m.get("people") for m in reversed(self.messages[: self.user_index]) if m["role"] == "user"), None)
        wishes = {f for m in self.messages for f in m.get("wishes", [])} - set(self.removed)
        if back := forget.fine_again(self.user_text, wishes - set(self.others["mine"]) - who.said(saved)):
            return {TODAY: sorted(back)}, True
        return forget.asked_to(self.user_text, self.others["mine"], saved, last)

    async def ask_to_forget(self, wanted: who.People, sure: bool) -> AsyncIterator[dict]:
        self.shown = None  # an older preview can't be confirmed by the answer
        foods = who.with_names(wanted, self.lang, "\n• ")
        if TODAY in wanted:
            yield self.say(self.phrase("fine again?", foods=phrases.foods(wanted[TODAY], self.lang)))
            self.messages[-1]["ask_forget"] = wanted
        elif sure:
            yield self.say(self.phrase("forget?", foods=foods))
            self.messages[-1]["ask_forget"] = wanted
        else:
            yield self.say(self.phrase("whose?", foods=foods, name=next(n for n in wanted if n != who.ME)))

    def may_forget(self) -> who.People | None:
        """The allergies that our last question was about, if this is a clear yes to it."""
        last = self.messages[self.user_index - 1] if self.user_index else {}
        return last.get("ask_forget") if is_sure_yes(self.user_text) else None

    async def forget(self, gone: who.People) -> AsyncIterator[dict]:
        await run_in_threadpool(_forget, self.user_id, gone, self.messages)
        if TODAY in gone:
            yield self.say(self.phrase("shown again", foods=phrases.foods(gone[TODAY], self.lang)))
        else:
            yield self.say(self.phrase("forgotten", foods=who.with_names(gone, self.lang)))

    def missed(self) -> set[str]:
        """Foods that the message says something about, and that neither the AI nor our code has noted."""
        newest = self.messages[self.user_index]
        noted = {*who.said(self.known), *newest["wishes"], *self.heard, *self.others["mine"], *self.removed, *self.wanted}
        return arguments.may_avoid(self.user_text) - noted

    def me_too(self) -> bool:
        """"She's allergic to peanuts, so am I", and the AI only noted hers."""
        return bool(others.ME_TOO.search(self.user_text)) and bool(who.said(self.known)) and not self.known.get(who.ME)

    async def ask_who(self) -> None:
        """The AI left out something that the words mention, so we ask it once more, about exactly that. We
        don't ask how sure it is: it doesn't know what it has missed. If it is still unclear, we play safe."""
        if self.asked_again:
            return
        foods, me_too = self.missed(), self.me_too()
        no_diet = diet.unread(self.user_text) and "diet" not in self.messages[self.user_index]
        if not (foods or me_too or no_diet or who.is_missing(self.user_text, self.heard, self.known)):
            return
        self.asked_again = True
        before = [
            {"role": m["role"], "content": m["content"]} for m in self.messages[: self.user_index]
            if m["role"] != "tool" and m["content"]
        ][-4:]
        facts = who.as_fact(self.known_before()).strip()
        about = [*sorted(foods), *(["the customer's own allergy"] if me_too else []), *(["the customer's diet"] if no_diet else [])]
        ask = f"\n\n[Question]\nWhat does the newest message say about: {', '.join(about)}?" if about else ""
        text = f"{facts}\n\n[Newest message]\n{self.user_text}{ask}".strip()
        while before and before[0]["role"] != "user":  # Gemini wants the customer first
            before.pop(0)
        request = [*before, {"role": "user", "content": text}]
        answer = await llm.fill_in(who.ASK_AGAIN, request, who.TOOL, self.usage) or {}
        self.wanted = set(who.clean(answer["wanted"])) if isinstance(answer.get("wanted"), list) else set()
        if no_diet and (wanted := answer.get("diet") or ("veg" if diet.is_sure(self.user_text) else "none")) != "none":
            await self.follow(wanted if wanted in ("veg", "jain", "eggetarian") else "veg")
        if answer:
            await self.note(answer)
        if self.me_too():  # added, never taken away
            who.merge(self.known, {who.ME: sorted(who.said(self.known))})
            self.confirmed |= who.said(self.known)
            self.messages[self.user_index]["people"] = self.known
            await self.block()
        if unclear := self.missed():
            newest = self.messages[self.user_index]
            newest["wishes"] = sorted({*newest["wishes"], *unclear})
            self.to_be_safe = unclear
            self.came_back(unclear)
            await self.block()

    async def follow(self, wanted: str) -> None:
        self.messages[self.user_index]["diet"] = {"is": wanted, "always": False}
        await run_in_threadpool(_set_diet, self.user_id, diet.in_chat(self.messages))

    async def settle(self) -> str:
        """If still nobody knows whose allergy it is, it is the customer's: that one is never forgotten."""
        if self.settled or "wishes" not in self.messages[self.user_index]:
            return ""  # done, or a yes or no that the AI never saw
        self.settled = True
        await self.ask_who()
        earlier = self.known_before()
        if unclear := self.heard - who.said(self.known):
            who.merge(self.known, self.only_clear(others.sort_by_words(self.user_text, {who.ME: sorted(unclear)}, self.typed[:-1])))
            self.messages[self.user_index]["people"] = self.known
            await self.block()
        new = {
            name: sorted(set(foods) - set(earlier.get(name, []))) for name, foods in self.known.items()
        }
        theirs = {n: foods for n, foods in self.known.items() if foods and n != who.ME and n.lower() not in who.IS_ALL}
        if any(set(foods) - set(self.others["saved"].get(n, [])) for n, foods in theirs.items()):
            await run_in_threadpool(_remember_others, self.user_id, theirs)
        line = who.understood(self.saved, new, self.lang, bool(self.unsure))
        if self.to_be_safe:
            line = f"{self.phrase('to be safe', foods=phrases.foods(self.to_be_safe, self.lang))} {line}".strip()
        if self.declined:
            foods = who.with_names(self.declined, self.lang)
            line = f"{self.phrase('not this time', foods=foods)} {line}".strip()
        return line

    def question_about_others(self) -> dict | None:
        """Our question, if it was the last thing we said."""
        before = self.messages[: self.user_index]
        return before[-1].get("ask_others") if before else None

    def sort_out_others(self) -> who.People:
        """Returns whom to ask about. Those that the message clearly names go to `agreed`."""
        before = self.messages[: self.user_index]
        told_here = who.guests(who.in_chat(before))  # counts until this chat ends, so nothing to ask
        blocked = self.others["blocked"] | told_here
        self.agreed, ask = others.sort_out(self.user_text, self.others["saved"], blocked)
        start = max((i for i, m in enumerate(before) if m.get("ordered")), default=-1) + 1
        return {} if any(m.get("ask_others") for m in before[start:]) else ask  # once for each order

    async def ask_about_others(self, asked: who.People) -> AsyncIterator[dict]:
        self.shown = None  # an older preview can't be confirmed by the answer
        if self.agreed or arguments.mentions_allergy(self.user_text) or arguments.allergies(self.user_text):
            # Done now, because the customer may never answer the question.
            self.heard = arguments.allergies(self.user_text)
            self.told = set(self.heard)
            self.known = who.merge({}, self.agreed)
            self.messages[self.user_index] |= {"wishes": [], "people": self.known}
            self.came_back(self.heard)
            await self.block()
            if line := await self.settle():
                yield self.say(f"{line}\n\n")
        several = sorted(who.said(asked))
        which = self.phrase("which", food=phrases.foods(several[:1], self.lang)) if len(several) > 1 else ""
        yield self.say(self.phrase("ask others", foods=who.with_names(asked, self.lang, "\n• "), which=which))
        self.messages[-1]["ask_others"] = {"people": asked, "request": self.user_text}

    async def after_the_question(self, question: dict, facts: str) -> AsyncIterator[dict]:
        """Goes on with the request that we interrupted, now that we know whose allergies count."""
        asked, answer = question["people"], self.user_text
        self.agreed = others.answered(answer, asked)
        left = {name: [f for f in foods if f not in self.agreed.get(name, [])] for name, foods in asked.items()}
        self.declined = {name: foods for name, foods in left.items() if foods}
        dropped = who.said(self.declined) - who.said(self.agreed)
        if dropped:
            # The AI still reads them in our question. This drops them if it passes them on.
            self.messages[self.user_index]["not_now"] = sorted(dropped)
            self.removed = [*self.removed, *dropped]
        self.came_back(who.said(self.agreed))
        only = others.is_only_an_answer(answer)
        self.user_text = question["request"] if only else f"{question['request']}\n{answer}"
        facts += (
            f"\nWe asked whose allergies count this time, and the customer answered: \"{answer}\". The app has "
            "set that already. Now go on with the request below."
        )
        async for event in self.think(facts):
            yield event

    async def what_is_left_out(self) -> str:
        """Shown while the AI works, once in a turn, when there is something to filter."""
        if self.told_what_is_left_out:
            return ""
        self.told_what_is_left_out = True
        mine, chat = await run_in_threadpool(_left_out, self.user_id)
        parts = [f"{phrases.foods(mine, self.lang)} ({self.phrase('you')})"] if mine else []
        in_chat = who.in_chat(self.messages)
        for name, foods in in_chat.items():
            if name != who.ME and (theirs := set(foods) & chat):
                parts.append(f"{phrases.foods(theirs, self.lang)} ({name})")
        if rest := chat - who.guests(in_chat):
            parts.append(f"{phrases.foods(rest, self.lang)} ({self.phrase('today')})")
        return self.phrase("leaving out", foods=", ".join(parts)) if parts else ""

    async def think(self, facts: str, today: set[str] | None = None) -> AsyncIterator[dict]:
        """Lets the AI search, fill the cart and preview, or ask a question."""
        # Blocked before the AI starts, so an allergy or a limit counts even if the AI misses it.
        self.heard = arguments.allergies(self.user_text) - arguments.only_today(self.user_text)
        self.told = set(self.heard)
        newest = self.messages[self.user_index]
        if self.agreed:
            self.known = who.merge({}, self.agreed)
            newest["people"] = self.known
        no_animals = {"dairy", "egg"} if diet.VEGAN.search(self.user_text) else set()  # "veg" alone still has both
        newest["wishes"] = sorted((arguments.avoided(self.user_text) | arguments.taken_out(self.user_text) | no_animals) - self.heard | (today or set()))
        limit, minutes = arguments.order_limit(self.user_text), arguments.minutes(self.user_text)
        if limit or minutes:
            await run_in_threadpool(_remember, self.user_id, limit, minutes)
            self.about["limit"] = limit or self.about["limit"]
        self.came_back({*self.heard, *newest["wishes"]})
        await self.block()

        if about_diet := diet.said(self.user_text) or diet.of_guests(self.user_text):
            newest["diet"] = about_diet
            await run_in_threadpool(_set_diet, self.user_id, diet.in_chat(self.messages))

        if question := await self.ask_which_place():
            yield question
            return
        tools = await tools_for_llm()
        dish_names = await run_in_threadpool(_dish_names)
        preview = None
        retried = False
        searches, pick_now, told_to_pick, refused = 0, False, False, False
        search_now = told_to_search = False
        shown, correction = "", ""  # set after the AI made something up
        facts = f"{facts}{who.as_fact(self.known_before())}\nReply in {self.reply_in}."
        if choice.LATER.search(self.user_text):
            facts += "\nWe can't schedule: an order is made and sent now. Tell the customer that first."
        if self.filters:
            facts += f"\nFilters the customer set, which every search already uses: {self.filters}. If nothing fits, say that these filters are on."
        for n, (dish_id, name, place, price) in self.picked.items():
            facts += f"\nNumber {n} on the customer's screen is {name} ({dish_id}) from {place}, ₹{price}."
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
            elif search_now:
                request += [{"role": "assistant", "content": shown}] if shown else []
                request.append({"role": "user", "content": SEARCH_NOW})
            pick_now = search_now = False
            known = "\n".join([facts, *(m["content"] or "" for m in self.messages)])
            waiting, said, invented, notes, cut = "", "", None, False, False
            results = "".join(
                m["content"] for m in self.messages[self.user_index :] if m["role"] == "tool"
            )

            def check(sentence: str, known: str = known, results: str = results) -> str | None:
                return truth.made_up(sentence, known, dish_names) or truth.false_claim(sentence, results)

            on_cards = set() if preview or self.cart_changed and not self.must_choose else {
                o["name"].lower() for o in dish_options(self.found or [], None, None, self.turns)
            }
            used_tools = any(m["role"] == "tool" for m in self.messages[self.user_index :])
            wants_list = not used_tools and choice.wants_a_list(self.user_text)
            if wants_list and not preview and not self.cart_changed:
                on_cards = {dish[1].lower() for dish in self.list}  # listed from memory: the cards come next

            async for piece in llm.stream(
                prompt.SYSTEM, request, tools, self.usage, reply, must_answer=step == MAX_STEPS
            ):
                if isinstance(piece, llm.Waiting):
                    yield {"type": "waiting", "seconds": round(piece.seconds)}
                    continue
                waiting += piece
                while not invented and not notes and (end := truth.SENTENCE_END.search(waiting)):
                    sentence, waiting = waiting[: end.end()], waiting[end.end() :]
                    if truth.thinks_aloud(sentence):  # notes to itself: wait for all of it, then keep the answer
                        notes, waiting = True, sentence + waiting
                        break
                    if preview and not (sentence := choice.without_yes_question(sentence)).strip():
                        continue  # our own question comes next
                    if truth.repeats_a_card(sentence, on_cards):
                        continue
                    if not (invented := check(sentence)):
                        sentence = truth.only_listed(sentence)
                        said += sentence
                        yield {"type": "text", "text": sentence}
            if notes or truth.thinks_aloud(waiting):
                log.warning("Not shown: the AI's notes to itself")
                notes, waiting = True, truth.after_thinking(waiting)
            if not reply.tool_calls and truth.is_cut_off(waiting):
                cut, waiting = True, ""
            if preview:
                waiting = choice.without_yes_question(waiting)
            if not invented and waiting.strip() and not truth.repeats_a_card(waiting, on_cards):
                if not (invented := check(waiting)):
                    waiting = truth.only_listed(waiting)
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

            if not reply.tool_calls and (not reply.text or (notes or cut) and not shown.strip()):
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
            # "Here are the options!", and it never searched: then the customer sees no dishes at all.
            if (
                not reply.tool_calls and not used_tools and not told_to_search and not preview and not refused
                and not self.cart_changed and step < MAX_STEPS and truth.promises_dishes(reply.text or "")
                and (wants_list or "?" not in (reply.text or ""))
            ):
                search_now = told_to_search = True
                shown += "\n\n"
                yield {"type": "text", "text": "\n\n"}
                continue
            self.messages.append(reply.as_message() | {"content": shown or None})
            shown = ""
            if not reply.tool_calls:
                break

            for call in reply.tool_calls:
                with contextlib.suppress(ValueError):
                    if isinstance(sent := json.loads(call["function"]["arguments"] or "{}"), dict):
                        if sent.get("diet") in ("veg", "jain", "eggetarian") and diet.unread(self.user_text):
                            await self.follow(sent["diet"])
                        await self.note(sent)
            await self.ask_who()
            if any(c["function"]["name"] in SHOWS_FOOD for c in reply.tool_calls):
                if line := await self.what_is_left_out():
                    yield {"type": "left_out", "text": line}

            for call in reply.tool_calls:
                name = call["function"]["name"]
                try:
                    args = json.loads(call["function"]["arguments"] or "{}")
                    assert isinstance(args, dict)
                except (ValueError, AssertionError):
                    worked, result = False, {"error": "BAD_ARGUMENTS", "message": "Send JSON."}
                    args = {}
                else:
                    for field in ("people", "not_wanted", "extra_allergens"):
                        args.pop(field, None)  # already noted, and blocked
                    args = arguments.correct(name, args, self.typed, **self.about)
                    if name == "search_restaurants" and args.get("sort_by") == "restaurant_rating":
                        args["limit"] = 20  # "just 5?" can only be answered if the AI knows the others
                    if name == "search_restaurants" and choice.how_many_places(self.spelled()) and not args.get("restaurant_name"):
                        args["sort_by"] = "restaurant_rating"
                    if name == "search_restaurants" and choice.asks_every_place(self.user_text, str(args.get("restaurant_name") or "")):
                        args.pop("restaurant_name", None)
                    self.keep_diet(args)
                    if name in ONLY_CODE_MAY_CALL:
                        worked, result = False, NOT_FOR_AI
                    elif name == "cancel_order":
                        worked, result = await self.ask_to_cancel(str(args.get("order_id", "")))
                    elif name == "add_to_cart" and self.is_a_substitute(args):
                        self.must_choose = True
                        worked, result = False, NOT_WHAT_THEY_ASKED
                    elif name == "add_to_cart" and (wrong := self.keep_to_what_they_said(args)):
                        worked, result = False, wrong
                    elif name == "add_to_cart" and args.get("quantity") != 0 and (
                        several := self.fits_several(str(args.get("dish_id", "")).strip().upper())
                    ):
                        self.to_ask = self.to_ask or several
                        worked, result = False, FITS_SEVERAL
                    elif name == "add_to_cart" and not self.may_add(args):
                        self.must_choose = self.found is not None
                        worked, result = False, USER_MUST_CHOOSE if self.found else SEARCH_FIRST
                    elif name == "get_menu" and not self.found and choice.asks_every_place(
                        self.user_text, await run_in_threadpool(_place_name, str(args.get("restaurant_id", ""))), menu=True
                    ):
                        worked, result = False, NOT_ONE_PLACE
                    elif name == "preview_order" and self.must_choose:
                        worked, result = False, USER_MUST_CHOOSE
                    else:
                        if name == "preview_order" and (portions := await self.forgotten_portions()):
                            event, *_ = await self.run_tool("add_to_cart", portions)
                            yield event
                        emptying = name == "add_to_cart" and args.get("quantity") == 0
                        limits = await run_in_threadpool(_limits, self.user_id) if emptying else {}
                        event, worked, result = await self.run_tool(name, args)
                        if emptying:
                            await run_in_threadpool(_limits, self.user_id, limits)
                        yield event
                searches += name == "search_restaurants"
                if name == "search_restaurants" and worked and not result["restaurants"]:
                    asked = " ".join(str(args.get(f) or "") for f in ("query", "cuisine", "restaurant_name")).lower()
                    self.not_here |= bool(set(re.findall(r"[^\W\d_]{3,}", asked)) & set(re.findall(r"[^\W\d_]{3,}", self.user_text.lower())))
                if name == "add_to_cart" and worked:
                    self.others["in_cart"] = {i["dish_id"]: i["quantity"] for i in result["items"]}
                refused |= not worked
                if worked and name == "search_restaurants" and result["restaurants"]:
                    self.based_on = result["based_on"]
                    # A search for restaurants is answered with restaurants, not dish cards.
                    by_place = args.get("sort_by") == "restaurant_rating"
                    self.found = [] if by_place else self.everything
                    self.places = self.everything if by_place else []
                elif worked and name == "get_menu" and not (
                    self.found and choice.asks_every_place(self.user_text, result["restaurant"]["name"], menu=True)
                ):
                    # A menu has its own order, so the best rated dishes come first here.
                    order = self.filters.get("sort_by")
                    self.turns = order not in ORDERS
                    best = sorted(result["dishes"], key=ORDERS.get(order, ORDERS["rating"]))
                    self.found = [result["restaurant"] | {"dishes": [d | {"rank": n} for n, d in enumerate(best, 1)]}]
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
            if self.to_ask:
                async for event in self.ask_which_dish(self.to_ask, self.amount_said()):
                    yield event
                return
            if self.places and not preview and (many := choice.how_many_places(self.spelled())) is not None:
                yield self.list_places(many or RECOMMENDED)
                return
        else:
            yield self.say("This is taking me too long. Could you say it in a simpler way?")
            return

        line = await self.settle()
        if preview:
            yield self.show(preview)
            options = dish_options(self.found or [], preview, self.max_total, self.turns)
            if options:
                yield self.best_of(options, RECOMMENDED - 1)
            yield self.say("\n\n" + f"{line}\n\n{self.before_the_yes(preview)}".strip())
            if options:
                self.keep_list(options, RECOMMENDED - 1)
            line = ""
        elif self.messages[-1]["role"] == "assistant" and (self.must_choose or not self.cart_changed):
            replaces = choice.dish_to_replace(self.user_text, self.cart)
            options = dish_options(self.found or [], None, None, self.turns)
            options = [o for o in options if o["dish_id"] != replaces]
            if spice := choice.spice_said(self.user_text):
                options = [o for o in options if spice[0] <= o["spice_level"] <= spice[1]] or options
            # "Two desserts under 250 for both": two of a 200 one don't fit.
            limit, together = arguments.order_limit(self.user_text), 0 if choice.how_many_to_show(self.user_text) else self.amount_said()
            if options and limit and 1 < together <= cart_service.MAX_IN_CART:
                options, too_dear = self.within(options, together, limit)
                if not options:
                    yield self.say(f"\n\n{too_dear}")
                    if line:
                        yield self.say(f"\n\n{line}")
                    return
            if not options and told_to_search and not used_tools and self.list:
                async for event in self.show_again(choice.how_many_to_show(self.user_text)):
                    yield event
            if not options:
                if line:
                    yield self.say(f"\n\n{line}")
                return
            if not self.cart and not self.cart_changed and choice.says_added(self.messages[-1]["content"] or ""):
                yield self.say("\n\n" + self.phrase("not added"))
            asked = choice.how_many_to_show(self.user_text)
            many = asked or RECOMMENDED
            all_of_it = not asked and choice.says_all(self.user_text) and len(options) > RECOMMENDED
            if all_of_it and len(options) <= MOST_AT_ONCE:
                many = len(options)  # "all north indian dishes"
            amount = self.amount_said() if choice.WANTS_FOOD_NOW.search(self.user_text) and not self.cart else 1
            options = [o | {"quantity": amount} for o in options]  # "order 10 paneer biryani", then they press one
            yield self.best_of(options, many) | {"replaces": replaces, "asked": amount > 1}
            # Saved with the chat, so "the second one" makes sense later.
            told = self.numbered(options[: min(many, TOLD_TO_THE_AI)], 1)
            self.messages[-1]["content"] = f"{self.messages[-1]['content'] or ''}\n\n{told}"
            if all_of_it and len(options) > many:
                yield self.say("\n\n" + self.phrase("show all?", count=len(options), places=len({o["restaurant_name"] for o in options})))
                self.messages[-1]["show_all"] = "list"
            elif len(options) > many:
                yield self.say("\n\n" + self.phrase("more", shown=many, count=len(options)))
            elif asked and len(options) < asked:
                yield self.say("\n\n" + self.phrase("fewer", count=len(options)))
            self.keep_list(options, many)
        elif self.messages[-1]["role"] != "assistant":
            yield self.say("Sorry, I lost my train of thought. Could you say that again?")
        if line:
            yield self.say(f"\n\n{line}")
