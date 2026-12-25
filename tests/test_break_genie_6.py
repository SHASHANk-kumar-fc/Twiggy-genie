"""Round six: an allergy stays for good, so a wish or a misread message must never become one."""

import pytest

from app.agent.arguments import allergies, avoided, order_limit
from app.agent.truth import false_claim
from tests.data import find
from tests.test_genie import genie  # noqa: F401

EGG, PEANUT = find(has="egg")["id"], find(has="peanut")["id"]


@pytest.mark.parametrize("text", [
    "my friend is allergic to peanuts, not me", "my friend is allergic to peanuts but I'm not",
    "is it peanut free?", "is this dish gluten free", "there's no milk at my house", "no milk at the office",
    "my colleague was allergic to egg", "does it have no egg?", "why no egg curry?",
])
def test_these_block_nothing(text):
    assert allergies(text) == avoided(text) == set()


@pytest.mark.parametrize(("text", "found"), [
    ("I don't want eggs today", {"egg"}), ("no peanuts please", {"peanut"}), ("anything gluten free?", {"gluten"}),
])
def test_a_wish_is_not_an_allergy(text, found):
    assert avoided(text) == found and allergies(text) == set()


@pytest.mark.parametrize(("text", "found"), [
    ("I'm allergic to peanuts", {"peanut"}), ("my friend is allergic to peanuts", {"peanut"}),
    ("not me, but my wife is allergic to soy", {"soy"}), ("I was allergic to milk", {"dairy"}),
    ("I'm allergic, no peanuts please", {"peanut"}), ("my kid is allergic to egg, not milk", {"egg"}),
])
def test_an_allergy_is_still_an_allergy(text, found):
    assert allergies(text) == found


def test_no_eggs_today_ends_with_the_chat_but_an_allergy_does_not(client, genie, new_user):  # noqa: F811
    user = new_user()
    genie(user, "no eggs today, and I'm allergic to peanuts", "Noted.")
    # Even if the AI calls the wish an allergy.
    genie(user, "show me rice", [("search_restaurants", {"query": "rice", "extra_allergens": ["egg", "peanut"]})], "Here.")
    assert user.error("add_to_cart", dish_id=EGG) == user.error("add_to_cart", dish_id=PEANUT) == "DISH_BLOCKED"
    genie(user, "hi", "Hello!", chat_id="new")
    assert user("view_cart")["extra_allergens"] == ["peanut"]
    assert user("add_to_cart", dish_id=EGG)["items"]


def test_no_eggs_still_counts_for_the_next_order_in_the_same_chat(genie, new_user):  # noqa: F811
    user = new_user()
    genie(user, "no eggs please, you choose", [("add_to_cart", {"dish_id": "D0001"})], [("preview_order", {})], "Here.")
    assert "order" in genie(user, "yes").types
    assert user.error("add_to_cart", dish_id=EGG) == "DISH_BLOCKED"


def test_one_wrong_allergy_can_be_removed_on_the_website(client, new_user):
    user = new_user(allergens=["soy"])
    user("search_restaurants", extra_allergens=["peanut", "egg"])
    left = client.delete("/api/cart/allergies/egg", headers=user.headers).json()
    assert left["extra_allergens"] == ["peanut"]
    client.delete("/api/cart/allergies/soy", headers=user.headers)  # the profile is not touched here
    soy = find(has="soy")["id"]
    assert user("add_to_cart", dish_id=EGG)["items"] and user.error("add_to_cart", dish_id=soy) == "DISH_BLOCKED"


@pytest.mark.parametrize(("text", "limit"), [
    ("Under 3000 for the party, make it 40 please", 3000), ("Under 500, make it 10 please", 500),
    ("max 300 bhai", 300), ("mere paas 300 hai", 300), ("don't go over 300", 300), ("mere paas 40 log hai", 0),
    ("under 300, sorry I meant 500", 500), ("under 500, make it 300", 300),
])
def test_limits(text, limit):
    assert order_limit(text) == limit


@pytest.mark.parametrize(("sentence", "wrong"), [
    ("Nut-free!", True), ("Peanuts are not in this dish.", True), ("This dish is peanut-free.", True),
    ("Here are some dairy-free dinners.", False), ("Peanuts are not listed for this dish.", False),
    ("Would you like something nut-free?", False), ("Chinese dishes that are free of soy aren't open.", False),
])
def test_claims(sentence, wrong):
    assert bool(false_claim(sentence, "")) == wrong
