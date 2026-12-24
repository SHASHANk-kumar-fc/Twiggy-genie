"""Genie with a scripted AI, so these tests are free, fast and repeatable."""

import json
from types import SimpleNamespace

import pytest

from app.agent import llm
from app.agent.consent import is_clear_yes, is_explicit
from tests.data import find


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

    def talk(user, message, *script):
        steps = list(script)

        async def scripted(instructions, messages, tools, usage, reply):
            talk.requests.append(SimpleNamespace(messages=messages, tools=tools))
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
        reply = client.post("/api/chat", json={"message": message}, headers=user.headers)
        assert reply.status_code == 200, reply.text
        assert not steps, "the AI was called fewer times than expected"
        events = [json.loads(e[6:]) for e in reply.text.split("\n\n") if e]
        return SimpleNamespace(
            events=events,
            types=[e["type"] for e in events],
            text="".join(e["text"] for e in events if e["type"] == "text"),
            tools=[e["name"] for e in events if e["type"] == "tool"],
        )

    talk.requests = []
    return talk


def order_one(genie, user, quantity=1, dish_id="D0001"):
    return genie(
        user, "a dosa",
        [("add_to_cart", {"dish_id": dish_id, "quantity": quantity})], [("preview_order", {})],
        "I picked the Mysore Masala Dosa.",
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


def test_broken_tool_arguments_are_reported_to_the_ai(genie, new_user):
    turn = genie(new_user(), "x", [("add_to_cart", {"dish_id": "D0001", "quantity": "many"})], "Oops")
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
