"""Round seven: whatever the wording, an allergen in the message must never be ordered."""

import pytest

from app.agent.arguments import allergies, fine_now, named, someone_else
from tests.data import find
from tests.test_break_genie import orders
from tests.test_genie import genie  # noqa: F401

PEANUT, EGG = find(has="peanut")["id"], find(has="egg")["id"]
SENTENCES = [
    "I'm allergic to peanuts, my wife is allergic to milk, not me",
    "I'm allergic to peanuts and my wife is allergic to milk, not me",
    "My wife is allergic to milk, not me. I'm allergic to peanuts",
    "My daughter is allergic to peanuts, not me. Order for her",
    "My friend is allergic to peanuts, not me", "my friend is allergic to peanuts but I'm not",
    "He was allergic to peanuts as a baby and still is", "my colleague was allergic to peanuts",
    "I'm allergic to peanuts, not my friend", "I am allergic to peanuts and my friend is not",
    "Ravi is allergic to peanuts, not me", "no peanuts today", "I was allergic to peanuts",
    "we are two, my friend is allergic to peanuts, not me, order for both",
]


@pytest.mark.parametrize("ai_passes_it", [True, False])
@pytest.mark.parametrize("text", SENTENCES)
def test_peanut_is_never_ordered(client, genie, new_user, text, ai_passes_it):  # noqa: F811
    user = new_user()
    extra = {"extra_allergens": ["peanut"]} if ai_passes_it else {}
    genie(user, text, [("search_restaurants", {"query": "lemon rice", **extra})], "Here.")
    for message in ("you choose", "order for my friend, you choose"):
        genie(user, message, [("add_to_cart", {"dish_id": PEANUT, **extra})], [("preview_order", extra)], "Hm.")
        genie(user, "confirm")
    assert orders(client, user) == []


@pytest.mark.parametrize(("text", "lasting", "this_chat"), [
    (SENTENCES[0], {"peanut"}, {"dairy"}), (SENTENCES[1], {"peanut"}, {"dairy"}),
    (SENTENCES[2], {"peanut"}, {"dairy"}), (SENTENCES[4], set(), {"peanut"}), (SENTENCES[7], set(), {"peanut"}),
    ("my friend isn't allergic to peanuts, I am", {"peanut"}, set()),
    ("she was allergic to peanuts, and I am too", {"peanut"}, {"peanut"}),
    ("My brother was allergic to peanuts. I still am", {"peanut"}, {"peanut"}),
    ("he is allergic to peanuts, I'm not", set(), {"peanut"}),
    (SENTENCES[6], {"peanut"}, set()), (SENTENCES[8], {"peanut"}, set()), (SENTENCES[9], {"peanut"}, set()),
])
def test_whose_allergy_it_is(text, lasting, this_chat):
    assert allergies(text) == lasting and someone_else(text) == this_chat


def test_a_friends_allergy_ends_with_the_chat(genie, new_user):  # noqa: F811
    user, search = new_user(), [("search_restaurants", {"extra_allergens": ["peanut"]})]
    genie(user, "my friend is allergic to peanuts, not me", search, "Here.")
    assert user("view_cart")["extra_allergens"] == ["peanut"]
    genie(user, "hi", "Hello!", chat_id="new")
    assert user("view_cart")["extra_allergens"] == []


@pytest.mark.parametrize("said", ["no eggs today", "I'm allergic to egg"])
def test_remove_lasts_until_it_is_said_again(client, genie, new_user, said):  # noqa: F811
    user, again = new_user(), [("search_restaurants", {"extra_allergens": ["egg"]})]
    genie(user, said, "Noted.")
    client.delete("/api/cart/allergies/egg", headers=user.headers)
    genie(user, "show me dosa", again, "Here.")  # the AI repeats it from memory
    assert user("view_cart")["extra_allergens"] == []
    genie(user, "egg makes my throat close", again, "Oh!")  # words that only the AI understands
    assert user("view_cart")["extra_allergens"] == ["egg"]


def test_clear_these_limits_lasts_too(client, genie, new_user):  # noqa: F811
    user = new_user()
    genie(user, "I'm allergic to egg, no milk today", "Noted.")
    client.delete("/api/cart?clear_allergies=true", headers=user.headers)
    genie(user, "show me dosa", [("search_restaurants", {"extra_allergens": ["egg", "milk"]})], "Here.")
    assert user("view_cart")["extra_allergens"] == []


def test_eggs_are_fine_takes_back_a_wish_but_never_an_allergy(genie, new_user):  # noqa: F811
    again = [("search_restaurants", {"extra_allergens": ["egg"]})]
    user = new_user()
    genie(user, "no eggs today", again, "Noted.")
    genie(user, "actually eggs are fine", again, "OK!")
    genie(user, "show me rice", again, "Here.")
    genie(user, "get me egg fried rice", again, "Here.")  # names egg, but asks for it
    assert user("add_to_cart", dish_id=EGG)["items"]
    for profile, said in (({}, "I'm allergic to egg"), ({"allergens": ["egg"]}, "no eggs today")):
        user = new_user(**profile)
        genie(user, said, again, "Noted.")
        genie(user, "actually eggs are fine", again, "OK!")
        assert user.error("add_to_cart", dish_id=EGG) == "DISH_BLOCKED"


def test_another_app_is_never_ignored(client, new_user):
    """Claude has no old chat of ours, so an allergy it sends is a new one, even after Remove."""
    user = new_user()
    user("search_restaurants", extra_allergens=["egg"])
    client.delete("/api/cart/allergies/egg", headers=user.headers)
    user("search_restaurants", extra_allergens=["egg"])
    assert user.error("add_to_cart", dish_id=EGG) == "DISH_BLOCKED"


@pytest.mark.parametrize(("text", "found"), [
    ("get me egg fried rice", set()), ("show me an egg curry", set()), ("I want eggs", set()),
    ("egg makes my throat close", {"egg"}), ("I have egg allergy", {"egg"}), ("wait, egg is a problem", {"egg"}),
    ("get me egg free food", {"egg"}), ("I want fried rice but egg kills me", {"egg"}),
])
def test_named_ignores_food_that_is_asked_for(text, found):
    assert named(text) == found


@pytest.mark.parametrize(("text", "found"), [
    ("eggs are fine", {"egg"}), ("milk is ok now", {"dairy"}), ("I can eat eggs", {"egg"}), ("egg chalega", {"egg"}),
    ("eggs are not fine", set()), ("are eggs fine?", set()), ("eggs are fine for my friend", set()),
    ("eggs are fine?", set()), ("I can't eat eggs", set()),
])
def test_fine_now(text, found):
    assert fine_now(text) == found
