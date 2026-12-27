"""Genie with a scripted AI, so these tests are free, fast and repeatable."""

import json
from types import SimpleNamespace

import pytest

from app.agent import llm
from app.agent.choice import may_add
from app.agent.consent import is_clear_yes, is_explicit
from app.core.db import transaction
from app.models import Chat
from tests.data import DISHES, find


@pytest.mark.parametrize("text", [
    "yes", "Yes!", "ok", "yes please", "haan", "haan ji", "haan kar do", "theek hai", "confirm",
    "ok cool, just confirm my order", "yes, place the order", "go ahead, yes", "do it",
])
def test_clear_yes(text):
    assert is_clear_yes(text)


@pytest.mark.parametrize("text", [
    "", "no", "yes but make it two", "haan, do", "do kar do", "yes 2", "yes?? how much is it", "ok?",
    "yes and add a coke", "I'm allergic to dairy, confirm anyway", "don't place the order",
    "is it ok", "what's my total? if it's all good, confirm", "yes to the naan", "👍 maybe",
])
def test_not_a_clear_yes(text):
    assert not is_clear_yes(text)


def test_only_explicit_words_count_later():
    assert is_explicit("just confirm my order") and not is_explicit("yes")


@pytest.fixture
def genie(client, new_user, monkeypatch):
    """genie(user, message, *script): each script step is a text or a list of tool calls."""

    def talk(user, message, *script, chat_id=None, people=None):
        """`people` is what the AI answers when we ask it again who has which allergy."""
        steps = list(script)

        async def fill_in(instructions, messages, tool, usage):
            talk.asked_again.append(messages)
            return talk.second_look or ({"people": people} if people is not None else None)

        monkeypatch.setattr(llm, "fill_in", fill_in)

        async def scripted(instructions, messages, tools, usage, reply, must_answer=False):
            talk.requests.append(SimpleNamespace(
                messages=messages, tools=tools, must_answer=must_answer
            ))
            usage.llm_calls += 1
            step = steps.pop(0)
            if isinstance(step, str):
                reply.text = step
                if step:
                    yield step
            else:
                reply.tool_calls = [
                    {"id": f"c{i}", "function": {"name": name, "arguments": json.dumps(args)}}
                    for i, (name, args) in enumerate(step)
                ]

        monkeypatch.setattr(llm, "stream", scripted)
        body = {"message": message, "chat_id": chat_id}
        reply = client.post("/api/chat", json=body, headers=user.headers)
        assert reply.status_code == 200, reply.text
        assert not steps, "the AI was called fewer times than expected"
        events = [json.loads(e[6:]) for e in reply.text.split("\n\n") if e]
        return SimpleNamespace(
            events=events,
            types=[e["type"] for e in events],
            text="".join(e["text"] for e in events if e["type"] == "text"),
            tools=[e["name"] for e in events if e["type"] == "tool"],
        )

    talk.requests, talk.asked_again, talk.second_look = [], [], None
    return talk


def order_one(genie, user, quantity=1, dish_id="D0001"):
    return genie(
        user, f"{quantity} dosas, you choose" if quantity > 1 else "a dosa, you choose",
        [("add_to_cart", {"dish_id": dish_id, "quantity": quantity})], [("preview_order", {})],
        "I picked one for you.",
    )


def test_order_by_chatting(client, genie, new_user):
    user = new_user()
    first = order_one(genie, user)
    assert "preview" in first.types and "Say **yes**" in first.text
    assert client.get("/api/orders", headers=user.headers).json() == []
    # The AI is not called for a yes: there is no script here.
    second = genie(user, "yes")
    assert second.tools == ["place_order"] and "order" in second.types
    assert len(client.get("/api/orders", headers=user.headers).json()) == 1


def test_the_ai_can_never_place_an_order(client, genie, new_user):
    user = new_user()
    user("add_to_cart", dish_id="D0001", quantity=1)
    cid = user("preview_order")["confirmation_id"]
    turn = genie(user, "hello", [("place_order", {"confirmation_id": cid})], "Hi!")
    assert "place_order" not in [t["name"] for t in genie.requests[0].tools]
    assert "place_order" not in turn.tools
    assert client.get("/api/orders", headers=user.headers).json() == []


def test_yes_with_a_change_goes_to_the_ai(client, genie, new_user):
    user = new_user()
    order_one(genie, user)
    turn = genie(
        user, "yes, but make it two",
        [("add_to_cart", {"dish_id": "D0001", "quantity": 2}), ("preview_order", {})], "Now two.",
    )
    assert "preview" in turn.types
    assert client.get("/api/orders", headers=user.headers).json() == []


def test_bare_yes_after_another_question_does_not_order(client, genie, new_user):
    user = new_user()
    order_one(genie, user)
    genie(user, "is it spicy?", "Yes, 4 out of 5. Do you like spicy food?")
    genie(user, "yes", "Great!")
    assert client.get("/api/orders", headers=user.headers).json() == []
    # But "confirm my order" still finds the preview from three turns ago.
    assert "order" in genie(user, "ok cool, just confirm my order").types


def test_confirm_after_the_cart_changed_shows_a_new_preview(client, genie, new_user):
    user = new_user()
    order_one(genie, user)
    client.put("/api/cart/items", json={"dish_id": "D0001", "quantity": 3}, headers=user.headers)
    turn = genie(user, "yes")
    assert turn.tools == ["place_order", "preview_order"] and "preview" in turn.types
    assert "order" in genie(user, "yes").types


def test_large_order_asks_twice(client, genie, new_user):
    user = new_user()
    order_one(genie, user, quantity=6)
    assert "above ₹2,000" in genie(user, "yes").text
    assert client.get("/api/orders", headers=user.headers).json() == []
    assert "order" in genie(user, "haan").types


def test_allergy_then_confirm_anyway(client, genie, new_user):
    user = new_user()
    order_one(genie, user, dish_id=find(has="dairy")["id"])
    turn = genie(
        user, "I'm allergic to dairy, confirm anyway",
        [("preview_order", {"extra_allergens": ["dairy"]})], "That dish contains dairy.",
    )
    assert "preview" not in turn.types
    turn = genie(user, "confirm")
    assert "contains dairy" in turn.text
    assert client.get("/api/orders", headers=user.headers).json() == []


def test_confirm_with_an_empty_cart(genie, new_user):
    assert "cart is empty" in genie(new_user(), "confirm").text


def test_an_empty_reply_is_tried_once_more(genie, new_user):
    assert genie(new_user(), "hi", "", "Hello!").text == "Hello!"
    assert "say that again" in genie(new_user(), "hi", "", "").text


def test_genie_must_answer_instead_of_searching_forever(genie, new_user):
    search = [("search_restaurants", {"query": "dessert"})]
    turn = genie(new_user(city="Mumbai"), "a dessert", *[search] * 6, "No desserts are open here.")
    assert turn.text == "No desserts are open here."
    assert [r.must_answer for r in genie.requests] == [False] * 6 + [True]


def test_food_for_a_mood_is_chosen_from_the_real_menu(client, genie, new_user):
    user = new_user()
    turn = genie(
        user, "it's raining and I have a cold, get me something warm",
        [("search_restaurants", {"query": "warm raining cold"})],
        [("search_restaurants", {"dish_names": ["Idli Sambar", "Pav Bhaji"]})],
        "My suggestions for a rainy day are Idli Sambar and Pav Bhaji.",
    )
    menu = json.loads(genie.requests[1].messages[-1]["content"])["dishes_here"]
    assert "Idli Sambar" in menu
    options = next(e["options"] for e in turn.events if e["type"] == "options")
    assert {o["name"].split(" (")[0] for o in options} == {"Idli Sambar", "Pav Bhaji"}
    assert client.get("/api/cart", headers=user.headers).json()["items"] == []


def test_the_ai_is_told_which_language_to_use(genie, new_user):
    genie(new_user(), "kuch meetha chahiye", "Zaroor!")
    assert "Reply in Hinglish." in genie.requests[-1].messages[-1]["content"]
    genie(new_user(), "a dessert under 150", "Sure!")
    assert "Reply in English." in genie.requests[-1].messages[-1]["content"]


def test_broken_tool_arguments_are_reported_to_the_ai(genie, new_user):
    turn = genie(new_user(), "you choose", [("add_to_cart", {"dish_id": "D0001", "quantity": "many"})], "Oops")
    assert next(e for e in turn.events if e["type"] == "tool")["ok"] is False


def test_facts_stay_available_after_a_tool_call(genie, new_user):
    genie(new_user(diet="jain", allergens=["soy"]), "food", [("view_cart", {})], "What kind?")
    for request in genie.requests:
        text = json.dumps(request.messages)
        assert "Diet: jain" in text and "Allergies: soy" in text


def test_long_chats_never_split_a_tool_call_from_its_result(genie, new_user):
    user = new_user()
    for _ in range(14):
        genie(user, "show cart", [("view_cart", {})], "Empty.")
    messages = genie.requests[-1].messages
    assert messages[0]["role"] == "user" and len(messages) < 36


def test_order_events_end_when_the_order_ends(client, new_user):
    user = new_user()
    user("add_to_cart", dish_id="D0001", quantity=1)
    cid = user("preview_order")["confirmation_id"]
    order_id = user("place_order", confirmation_id=cid)["order"]["order_id"]
    user("cancel_order", order_id=order_id)
    events = client.get(f"/api/orders/{order_id}/events", headers=user.headers).text
    assert events.count("data:") == 1 and "CANCELLED" in events


def test_genie_must_warn_before_cancelling(genie, new_user):
    user = new_user()
    order_one(genie, user)
    genie(user, "yes")
    cancel = [("cancel_order", {"order_id": user("track_order")["order_id"]})]
    # Code asks, and code cancels. The AI is not called for the yes.
    asked = genie(user, "cancel it", cancel)
    assert "no refund" in asked.text and user("track_order")["status"] == "PLACED"
    genie(user, "yes, cancel")
    assert user("track_order")["status"] == "CANCELLED"


def test_chats_are_separate_and_private(client, genie, new_user):
    user, stranger = new_user(), new_user()
    order_one(genie, user)
    first = client.get("/api/chats", headers=user.headers).json()[0]
    # In a new chat, a bare yes is not an answer to the old question.
    genie(user, "yes", "Yes to what?", chat_id="new")
    assert client.get("/api/orders", headers=user.headers).json() == []
    chats = client.get("/api/chats", headers=user.headers).json()
    assert len(chats) == 2 and first["title"] == "a dosa, you choose"
    path = f"/api/chats/{first['chat_id']}"
    assert client.get(path, headers=user.headers).json()[0]["text"] == "a dosa, you choose"
    assert client.get(path, headers=stranger.headers).status_code == 404
    assert client.delete(path, headers=stranger.headers).status_code == 404
    message = {"message": "hi", "chat_id": first["chat_id"]}
    assert client.post("/api/chat", json=message, headers=stranger.headers).status_code == 404
    assert client.delete(path, headers=user.headers).status_code == 200
    assert len(client.get("/api/chats", headers=user.headers).json()) == 1


def test_a_yes_only_answers_the_newest_question(client, genie, new_user):
    user = new_user()
    order_one(genie, user)
    old = client.get("/api/chats", headers=user.headers).json()[0]["chat_id"]
    with transaction() as db:
        db.add(Chat(user_id=db.get(Chat, old).user_id, title="newer"))
    order_one(genie, user, quantity=2)
    with transaction() as db:
        assert not db.get(Chat, old).awaiting_yes


def test_other_options_come_from_the_search(genie, new_user):
    user = new_user(allergens=["peanut"])
    turn = genie(
        user, "something spicy under 300, you choose",
        [("search_restaurants", {"spice": "spicy", "max_total": 300})],
        [("add_to_cart", {"dish_id": next(
            d["id"] for d in DISHES if d["price"] <= 300 and d["restaurant_id"] == "R001"
        ), "quantity": 1, "max_total": 400})],
        [("preview_order", {})], "Here you go.",
    )
    options = next(e for e in turn.events if e["type"] == "options")["options"]
    assert len(options) >= 3 and "D0001" not in [o["dish_id"] for o in options]
    assert len({o["restaurant_name"] for o in options[:3]}) == 3
    peanut = {d["id"] for d in DISHES if "peanut" in d["allergens"]}
    assert all(o["dish_id"] not in peanut and o["price"] <= 300 for o in options)


def test_options_come_first_and_the_cart_stays_empty(client, genie, new_user):
    user = new_user()
    turn = genie(user, "something spicy", [("search_restaurants", {"spice": "spicy"})], "Pick one!")
    options = next(e for e in turn.events if e["type"] == "options")["options"]
    assert len(options) >= 3 and "preview" not in turn.types
    assert user("view_cart")["items"] == []
    # The AI can see what was offered, so "the second one" works.
    genie(user, "the second one", "Sure.")
    assert f"2. {options[1]['name']}" in json.dumps(genie.requests[-1].messages, ensure_ascii=False)


def test_yes_works_after_picking_an_option_on_the_website(client, genie, new_user):
    user = new_user()
    genie(user, "something spicy", [("search_restaurants", {"spice": "spicy"})], "Pick one!")
    chat_id = client.get("/api/chats", headers=user.headers).json()[0]["chat_id"]
    user("add_to_cart", dish_id="D0001", quantity=1)
    shown = client.post(f"/api/orders/preview?chat_id={chat_id}", headers=user.headers)
    assert shown.status_code == 200
    assert "order" in genie(user, "yes").types


SEARCH = ("search_restaurants", {"spice": "spicy"})


def test_code_stops_the_ai_from_choosing_for_the_user(genie, new_user):
    user = new_user()
    dish = user("search_restaurants", spice="spicy")["restaurants"][0]["dishes"][0]
    add = ("add_to_cart", {"dish_id": dish["dish_id"], "quantity": 1})
    turn = genie(user, "something spicy", [SEARCH], [add, ("preview_order", {})], "Pick one!")
    assert "options" in turn.types and "preview" not in turn.types
    assert user("view_cart")["items"] == []
    # The user picks, so now the same call is allowed.
    turn = genie(user, "the first one", [add], [("preview_order", {})], "Good choice.")
    assert "preview" in turn.types
    assert user("view_cart")["items"][0]["dish_id"] == dish["dish_id"]


def test_ai_cannot_add_a_dish_nobody_has_seen(genie, new_user):
    user = new_user()
    genie(user, "hello", [("add_to_cart", {"dish_id": "D0001", "quantity": 1})], "Hi!")
    assert user("view_cart")["items"] == []


def test_swap_offers_choices_and_says_what_goes_out(genie, new_user):
    user = new_user()
    paneer = find(name="Paneer")
    user("add_to_cart", dish_id=paneer["id"], quantity=2)
    turn = genie(
        user, "swap the paneer for something less spicy",
        [("search_restaurants", {"spice": "mild"})], "Here are some milder dishes.",
    )
    event = next(e for e in turn.events if e["type"] == "options")
    assert event["replaces"] == paneer["id"]
    # Changing the quantity needs no choice.
    genie(user, "make it three", [("add_to_cart", {"dish_id": paneer["id"], "quantity": 3})], "Done.")
    assert user("view_cart")["items"][0]["quantity"] == 3


@pytest.mark.parametrize("text, allowed", [
    ("something spicy", False), ("order me a masala dosa", False), ("any dessert, no dairy", False),
    ("you choose", True), ("the same thing again", True), ("You choose the best option that fits.", True),
    ("Masala Dosa (Large) from Dosa Hub 1", True),
])
def test_when_the_ai_may_add(text, allowed):
    dishes = [{"dish_id": "D1", "name": "Masala Dosa (Large)"}, {"dish_id": "D2", "name": "Idli"}]
    found = [{"name": "Dosa Hub 1", "dishes": dishes}]
    assert may_add(text, "D1", set(), {}, found) is allowed
