"""Round ten: we never ask about the allergies of other people. We only use what the customer tells us."""

import pytest

from app.agent import phrases
from app.agent.llm import to_chat
from tests.data import find
from tests.test_break_genie import orders
from tests.test_genie import genie  # noqa: F401

RICE = find(name="Lemon Rice")["id"]  # contains peanut


def two_rice(genie, user, text):  # noqa: F811
    return genie(user, text, [("add_to_cart", {"dish_id": RICE, "quantity": 2})], [("preview_order", {})], "Here.")


FOR_OTHERS = [
    "chicken biryani for two", "order 10 paneer biryanis for the office", "something nice for my daughter", "dinner for my family",
    "I want something different for a friend", "my friends are coming over", "me and my wife are hungry", "lunch for 4 people",
    "we are 3", "beti ke liye kuch", "do log hain", "mere dost aa rahe hain", "मेरी बेटी के लिए", "चार लोगों के लिए", "snacks for guests",
    "biryani for my little brother", "for my mom", "ordering for everyone", "my son wants a dosa", "with my family", "for us", "hum teen hain", "I have guests",
    "dinner with a friend", "party of 6", "everyone is hungry",
]


@pytest.mark.parametrize("text", FOR_OTHERS)
def test_a_group_order_asks_nothing_and_costs_no_extra_call(client, genie, new_user, text):  # noqa: F811
    user = new_user()
    turn = two_rice(genie, user, f"{text}, you choose")
    assert "llerg" not in turn.text and "एलर्जी" not in turn.text and genie.asked_again == []
    assert "?" not in turn.text and turn.types.count("preview") == 1
    genie(user, "yes")
    assert len(orders(client, user)) == 1


def test_told_after_the_preview_still_counts(client, genie, new_user):  # noqa: F811
    user = new_user()
    two_rice(genie, user, "lemon rice for me and my daughter, you choose")
    turn = genie(user, "my daughter is allergic to peanuts", "Noted.", people=[{"who": "daughter", "allergies": ["peanut"]}])
    assert "avoiding **peanut** (daughter)" in turn.text
    genie(user, "confirm")
    assert orders(client, user) == []


def test_the_checkout_button_asks_nothing(client, genie, new_user):  # noqa: F811
    user = new_user()
    genie(user, "I want lunch for my family", "Sure!")
    user("add_to_cart", dish_id=RICE, quantity=2)
    shown = client.post("/api/orders/preview?chat_id=new", headers=user.headers).json()
    assert shown["chat_id"] and "ask_about_others" not in shown


@pytest.mark.parametrize("lang", range(3))
def test_nothing_before_the_yes_is_a_question(lang):
    """A "yes" to "is anyone else eating?" would place the order."""
    for key in ("place", "latest"):
        assert "?" not in phrases.SAY[key][lang]
    assert all(len(names) == 3 for names in phrases.FOODS.values())


@pytest.mark.parametrize("lang", range(3))
def test_we_understand_our_own_food_names(lang):
    from app.services.rules import clean_allergens
    for food, names in phrases.FOODS.items():
        assert food in clean_allergens([names[lang]]), names[lang]


def test_our_notes_are_not_sent_to_the_ai():
    ours = {"ordered": True, "people": {}, "wishes": [], "asked": [], "list": [], "on_screen": 5}
    assert to_chat([{"role": "assistant", "content": "Done!"} | ours]) == [{"role": "assistant", "content": "Done!"}]


def test_a_chat_saved_by_the_last_version_still_works(genie, new_user):  # noqa: F811
    from app.core.db import transaction
    from app.models import Chat

    user = new_user()
    chat_id = genie(user, "hello", "Hi!").events[0]["chat_id"]
    with transaction() as db:
        chat = db.get(Chat, chat_id)
        old = {"people": {"friend": None, "wife": ["peanut"]}, "asked": ["friend"], "ordered": True}
        chat.messages = [chat.messages[0] | old, *chat.messages[1:]]
        chat.shown_preview = {"id": "x", "asked": False, "others": True}
    genie(user, "show me dosa", "Sure.")
    assert user("view_cart")["extra_allergens"] == ["peanut"]
