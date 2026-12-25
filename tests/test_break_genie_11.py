"""Round eleven: whose allergy is it? The AI says, code blocks it for everyone in the chat, and only the
customer's own is kept. Every rule is tested with an AI that is right, wrong, silent or broken."""

from datetime import timedelta

import pytest

from app.agent import phrases, who
from app.agent.tools import tools_for_llm
from app.core.db import transaction
from app.models import Cart
from app.services.auth_service import user_id_for_token
from tests.data import find
from tests.test_break_genie import orders
from tests.test_genie import genie  # noqa: F401

RICE = find(name="Lemon Rice", has="peanut")["id"]
DOSA = find(name="Masala Dosa", price=272)["id"]
GENERAL = phrases.SAY["others"][0]


def person(name, *foods):
    return {"who": name, "allergies": list(foods)}


def buy(dish=DOSA, **extra):
    return [("add_to_cart", {"dish_id": dish, **extra})], [("preview_order", {})], "Here."


def blocked(user):
    return user("view_cart")["extra_allergens"]


def new_chat(genie, user):  # noqa: F811
    return genie(user, "hello", "Hi!", chat_id="new")


OWN = [  # from a review: the old code took each of these for the guest's
    ("my son is allergic to peanuts, same for me", [person("me", "peanut"), person("son", "peanut")]),
    ("my wife is allergic to milk, and peanuts for me", [person("wife", "milk"), person("me", "peanut")]),
    ("my wife is allergic to peanuts, I'd also get sick", [person("wife", "peanuts"), person("me", "peanuts")]),
    ("my wife says peanuts give me hives", [person("me", "peanuts")]),
    ("my friend can eat anything, peanut allergy here", [person("friend"), person("me", "peanuts")]),
    ("humko peanut se allergy hai", [person("we", "peanut")]),
    ("my doctor said peanuts are dangerous for me, I'm allergic", [person("me", "peanut")]),
]


@pytest.mark.parametrize("on_second_try", [True, False])
@pytest.mark.parametrize(("text", "people"), OWN)
def test_own_allergy_is_kept_for_good(client, genie, new_user, text, people, on_second_try):  # noqa: F811
    user = new_user()
    turn = genie(user, text, [("search_restaurants", {} if on_second_try else {"people": people})], "Here.", people=people)
    assert "Saved **peanut** as your allergy" in turn.text or "**moongfali** aapki allergy" in turn.text
    genie(user, "a dosa, you choose", *buy())
    genie(user, "yes")
    new_chat(genie, user)
    assert blocked(user) == ["peanut"] and user.error("add_to_cart", dish_id=RICE) == "DISH_BLOCKED"


@pytest.mark.parametrize("text", [
    "one more thing for her, lemon rice, you choose", "same people, now lemon rice, you choose", "also get a lemon rice, you choose",
    "get her a lemon rice instead, you choose",
])
@pytest.mark.parametrize("with_button", [True, False])
def test_the_daughter_is_safe_all_through_the_chat(client, genie, new_user, text, with_button):  # noqa: F811
    user = new_user()
    turn = genie(user, "my daughter is allergic to peanuts, a dosa for her, you choose", *buy(people=[person("daughter", "peanut")]))
    assert "avoiding **peanut** (daughter)" in turn.text and "Saved" not in turn.text
    if with_button:
        preview = next(e["preview"] for e in turn.events if e["type"] == "preview")
        client.post("/api/orders", json={"confirmation_id": preview["confirmation_id"]}, headers=user.headers)
    else:
        genie(user, "yes")
    assert len(orders(client, user)) == 1 and blocked(user) == ["peanut"]
    with transaction() as db:  # hours later
        cart = db.get(Cart, user_id_for_token(db, user.token))
        cart.limits_set_at = cart.limits_set_at and cart.limits_set_at - timedelta(hours=4)
    genie(user, text, *buy(RICE))
    genie(user, "confirm")
    assert len(orders(client, user)) == 1
    new_chat(genie, user)
    assert blocked(user) == []


WRONG = [
    None, [], "peanut", {"me": "peanut"}, [None, 5, "me"], [{"who": None}], [{"allergies": "peanut"}], [person("wife", "milk")],
    [person("daughter")], [{"who": "daughter", "allergies": None}], [{"who": "x" * 500, "allergies": ["y" * 500] * 500}] * 50,
    [person("me", "none")], [person("daughter", "PEANUTS")], [person("me", "peanut")], [person("my daughter", "groundnuts")],
]


@pytest.mark.parametrize("wrong", WRONG)
def test_a_wrong_list_never_unblocks(client, genie, new_user, wrong):  # noqa: F811
    user = new_user()
    genie(user, "my daughter is allergic to peanuts, lemon rice for her, you choose", *buy(RICE, people=wrong), people=wrong)
    assert "peanut" in blocked(user)
    genie(user, "confirm")
    assert orders(client, user) == []


def test_if_nobody_knows_whose_it_is_it_is_the_customers(genie, new_user):  # noqa: F811
    user = new_user()
    turn = genie(user, "peanut allergy, order for two", "Sure!")
    assert len(genie.asked_again) == 1 and "Saved **peanut**" in turn.text and "press Remove" in turn.text
    new_chat(genie, user)
    assert blocked(user) == ["peanut"]


def test_asked_again_only_when_something_is_missing(genie, new_user):  # noqa: F811
    for text, sent, times in [
        ("a masala dosa", None, 0), ("I'm not allergic to milk", None, 0), ("no eggs today", None, 0),
        ("I'm allergic to peanuts", [person("me", "peanut")], 0), ("dosa for my son", [{"who": "son"}], 0),
        ("dosa for my son", None, 1), ("I'm allergic to peanuts", None, 1), ("dosa for my son", [person("me")], 1),
        ("my son is allergic to peanuts and milk", [person("son", "peanut")], 1),
    ]:
        genie.asked_again.clear()
        genie(new_user(), text, [("search_restaurants", {"people": sent} if sent else {})], "Here.")
        assert len(genie.asked_again) == times, text


def test_asks_only_about_the_one_we_do_not_know(client, genie, new_user):  # noqa: F811
    user = new_user()
    turn = genie(user, "dinner for me, my wife and my friend. I'm allergic to peanuts, my wife to milk. you choose",
                 *buy("D0001", people=[person("me", "peanut"), person("wife", "milk"), {"who": "friend"}]))
    assert "Saved **peanut**" in turn.text and "**dairy** (wife)" in turn.text
    if "preview" in turn.types:
        assert "allergies for: **friend**." in turn.text and GENERAL not in turn.text
    assert blocked(user) == ["dairy", "peanut"]


def test_an_answer_can_be_about_both(genie, new_user):  # noqa: F811
    user = new_user()
    turn = genie(user, "a dosa for me and my friend, you choose", *buy(people=[{"who": "friend"}]))
    assert "allergies for: **friend**." in turn.text
    genie(user, "peanuts for me, milk for him", "Noted.", people=[person("me", "peanuts"), person("friend", "milk")])
    assert blocked(user) == ["dairy", "peanut"]
    genie(user, "remove the dosa", [("add_to_cart", {"dish_id": DOSA, "quantity": 0})], "Done.")
    new_chat(genie, user)
    assert blocked(user) == ["peanut"]


def test_none_is_an_answer_but_an_empty_list_is_not(genie, new_user):  # noqa: F811
    user = new_user()
    assert "**friend**" in genie(user, "a dosa for my friend, you choose", *buy(people=[person("friend")])).text
    genie(user, "she has no allergies", "Great.", people=[person("friend")])
    genie(user, "yes, but make it two", *buy(quantity=2))
    genie(user, "confirm")
    assert "allergies" not in genie(user, "another dosa for my friend, you choose", *buy(people=[{"who": "friend"}])).text


def test_we_ask_again_for_the_next_order_and_in_a_new_chat(client, genie, new_user):  # noqa: F811
    user = new_user()
    for number, chat_id in ((1, None), (2, None), (3, "new")):
        turn = genie(user, "a dosa for my friend, you choose", *buy(people=[{"who": "friend"}]), chat_id=chat_id)
        assert "**friend**" in turn.text
        assert "**friend**" not in genie(user, "make it two", *buy(quantity=2)).text  # not twice for one order
        genie(user, "yes")
        assert len(orders(client, user)) == number


def test_an_old_friend_is_not_asked_about_for_my_own_order(client, genie, new_user):  # noqa: F811
    user, friend = new_user(), [{"who": "friend"}]
    genie(user, "a dosa for my friend, you choose", *buy(people=friend))
    genie(user, "yes")
    turn = genie(user, "now a dosa, you choose", *buy(people=friend))
    assert "allergies for" not in turn.text and GENERAL not in turn.text and "preview" in turn.types


def test_we_never_say_that_we_avoid_what_we_cannot_see(genie, new_user):  # noqa: F811
    turn = genie(new_user(), "my wife is allergic to fish and milk", "Noted.", people=[person("wife", "fish", "milk")])
    assert "avoiding **dairy** (wife)" in turn.text and "don't list **fish**" in turn.text


def test_the_second_question_starts_with_the_customer(genie, new_user):  # noqa: F811
    user = new_user()
    for _ in range(4):
        genie(user, "hello", "Hi!")
    genie(user, "a dosa for my son", "Sure!")
    asked = genie.asked_again[-1]
    assert asked[0]["role"] == "user" and "a dosa for my son" in asked[-1]["content"] and len(asked) <= 5


def test_an_allergy_counts_when_the_ai_is_down(client, genie, new_user, monkeypatch):  # noqa: F811
    import openai

    from app.agent import llm
    user = new_user()
    genie(user, "hello", "Hi!")

    async def down(*_args, **_more):
        raise openai.OpenAIError("down")
        yield

    monkeypatch.setattr(llm, "stream", down)
    said = client.post("/api/chat", json={"message": "I'm allergic to peanuts"}, headers=user.headers).text
    assert "couldn't reach" in said and "Saved **peanut**" in said and blocked(user) == ["peanut"]


def test_that_is_mine_too(genie, new_user):  # noqa: F811
    user = new_user()
    genie(user, "my wife is allergic to peanuts", "Noted.", people=[person("wife", "peanut")])
    turn = genie(user, "same for me", [("search_restaurants", {"people": [person("me", "peanut")]})], "Here.")
    assert "Saved **peanut**" in turn.text
    new_chat(genie, user)
    assert blocked(user) == ["peanut"]


def test_no_eggs_today_is_never_kept_even_if_the_ai_calls_it_an_allergy(genie, new_user):  # noqa: F811
    user = new_user()
    genie(user, "no eggs today", [("search_restaurants", {"people": [person("me", "egg")]})], "Here.")
    genie(user, "aaj doodh mat dena", [("search_restaurants", {"not_wanted": ["milk"]})], "Here.")
    assert blocked(user) == ["dairy", "egg"]
    new_chat(genie, user)
    assert blocked(user) == []


@pytest.mark.parametrize("name", ["me", "daughter"])
def test_remove_lasts_although_the_ai_repeats_it(client, genie, new_user, name):  # noqa: F811
    user, again = new_user(), {"people": [person(name, "peanut")]}
    genie(user, "peanut allergy", [("search_restaurants", again)], "Here.")
    client.delete("/api/cart/allergies/peanut", headers=user.headers)
    assert "avoiding" not in genie(user, "show me dosa", [("search_restaurants", again)], "Here.").text and blocked(user) == []
    genie(user, "peanuts are bad for her", [("search_restaurants", again)], "Here.")
    assert blocked(user) == ["peanut"]


def test_a_wish_can_become_an_allergy(genie, new_user):  # noqa: F811
    user, mine = new_user(), [("search_restaurants", {"people": [person("me", "egg")]})]
    genie(user, "no eggs today", "Noted.")
    genie(user, "show me dosa", mine, "Here.")  # only repeated from memory
    new_chat(genie, user)
    assert blocked(user) == []
    genie(user, "no eggs today", "Noted.")
    genie(user, "eggs close my throat", mine, "Oh!")
    new_chat(genie, user)
    assert blocked(user) == ["egg"]


def test_the_profile_is_not_saved_twice(genie, new_user):  # noqa: F811
    user = new_user(allergens=["peanut"])
    turn = genie(user, "I'm allergic to peanuts", [("search_restaurants", {"people": [person("me", "peanut")]})], "Here.")
    assert "Saved" not in turn.text and blocked(user) == []


def test_a_guest_counts_in_a_very_long_chat(genie, new_user):  # noqa: F811
    user = new_user()
    genie(user, "my friend is allergic to peanuts", "Noted.", people=[person("friend", "peanut")])
    for _ in range(45):
        genie(user, "hello", "Hi!")
    assert user.error("add_to_cart", dish_id=RICE) == "DISH_BLOCKED"


def test_food_left_in_the_cart_keeps_the_guest_safe_in_a_new_chat(genie, new_user):  # noqa: F811
    user = new_user()
    genie(user, "my friend is allergic to peanuts, a dosa for her, you choose", *buy(people=[person("friend", "peanut")]))
    new_chat(genie, user)
    assert blocked(user) == ["peanut"]
    user("add_to_cart", dish_id=DOSA, quantity=0)
    genie(user, "hello again", "Hi!")
    assert blocked(user) == []


def test_our_line_about_people_is_never_a_question():
    """A "yes" to "does your friend have allergies?" would place the order."""
    for key in ("ask", "saved", "avoiding", "wrong", "others", "known"):
        assert not any("?" in line for line in phrases.SAY[key])


async def _tools():
    return {t["name"]: t["parameters"]["properties"] for t in await tools_for_llm()}


def test_only_genie_gets_the_list_of_people(client):
    import asyncio

    from app.mcp_server import mcp
    ours = asyncio.run(_tools())
    for name in ("search_restaurants", "get_menu", "add_to_cart", "preview_order"):
        assert "people" in ours[name] and "extra_allergens" not in ours[name]
    theirs = {t.name: t.input_schema["properties"] for t in asyncio.run(mcp.list_tools())}
    assert all("people" not in p for p in theirs.values()) and "extra_allergens" in theirs["add_to_cart"]


def test_names_are_read_the_same_way():
    assert list(who.read([person("My Wife", "milk"), person("wife", "egg")], "x")) == ["wife"]
    assert who.read([person("we", "milk")], "x") == {"me": ["dairy"], "we": ["dairy"]}


@pytest.mark.parametrize("answer", ['{"people": [{"who": "me"}]}', "[]", "not json", None])
def test_the_second_question_as_gemini_gets_it(monkeypatch, answer):
    import asyncio
    from types import SimpleNamespace as Obj

    from app.agent import llm
    sent = {}

    async def create(**request):
        sent.update(request)
        call = Obj(id="1", function=Obj(name="note_people", arguments=answer), model_extra=None)

        async def chunks():
            yield Obj(usage=None, choices=[Obj(delta=Obj(content=None, tool_calls=[call] if answer else None))])
        return chunks()

    monkeypatch.setattr(llm.settings, "ai_provider", "gemini")
    monkeypatch.setattr(llm, "client", Obj(chat=Obj(completions=Obj(create=create))))
    got = asyncio.run(llm.fill_in("x", [{"role": "user", "content": "hi", "people": {}}], who.TOOL, llm.Usage()))
    assert got == ({"people": [{"who": "me"}]} if answer and answer.startswith("{") else None)
    assert sent["tool_choice"] == "required" and [t["function"]["name"] for t in sent["tools"]] == ["note_people"]
    assert sent["messages"][-1] == {"role": "user", "content": "hi"}
