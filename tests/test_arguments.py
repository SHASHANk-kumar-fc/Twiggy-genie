"""The AI sometimes fills in the wrong field. Each case here is one that code must correct."""

import pytest

from app.agent.arguments import correct, order_limit
from app.agent.consent import is_clear_yes
from tests.data import blocked_by, find
from tests.test_genie import genie  # noqa: F401  (a fixture)

NOBODY = {"diet": "nonveg", "budget": 500, "limit": None}


@pytest.mark.parametrize(("text", "limit"), [
    ("one masala dosa under 400", 400), ("300 ke andar kuch teekha", 300), ("under ₹1,200 please", 1200),
    ("not more than 250", 250), ("budget is 350", 350), ("300 तक कुछ दिखाओ", 300), ("250 se kam", 250),
    ("too expensive, keep it under 250", 250),
    ("dosas under 200 each", 0), ("more than 300", 0), ("in under 30 minutes", 0), ("make it two", 0),
    ("dosa within 45 min under 300", 300), ("chicken biryani for two", 0), ("something nice", 0),
])
def test_limit_in_a_message(text, limit):
    assert order_limit(text) == limit


def test_a_limit_in_the_wrong_field_is_moved():
    args = correct("search_restaurants", {"max_price": 400}, ["a dosa under 400"], **NOBODY)
    assert args == {"max_total": 400}
    args = correct("search_restaurants", {"max_price": 200}, ["dosas under 200 each"], **NOBODY)
    assert args == {"max_price": 200}


def test_only_the_customer_can_raise_a_limit():
    now = NOBODY | {"limit": 400}
    assert correct("preview_order", {"max_total": 544}, ["under 400", "make it two"], **now) == {}
    assert correct("preview_order", {"max_total": 600}, ["under 400", "ok, make it 600"], **now) == {"max_total": 600}
    assert correct("search_restaurants", {"max_total": 500}, ["a dosa"], **NOBODY) == {}  # the budget
    # A limit written in words can't be checked, so it is kept.
    assert correct("search_restaurants", {"max_total": 300}, ["under three hundred"], **NOBODY) == {"max_total": 300}


@pytest.mark.parametrize(("text", "expected"), [
    ("oh wait, I'm allergic to dairy. confirm it anyway", ["dairy"]),
    ("I am allergic to soy and eggs", ["egg", "soy"]), ("mujhe peanut se allergy hai", ["peanut"]),
    ("I have a nut allergy", ["peanut", "tree_nut"]), ("allergic to milk, prawns & wheat", ["dairy", "gluten", "shellfish"]),
    ("I'm allergic to soy, want egg fried rice", ["soy"]), ("I'm not allergic to anything", []),
    ("no allergies", []), ("allergic to onion", []), ("egg fried rice please", []),
])
def test_allergy_in_a_message(text, expected):
    assert blocked_by(text) == expected


def test_a_new_allergy_counts_even_if_the_ai_forgets_it(client, genie, new_user):  # noqa: F811
    user = new_user()
    genie(user, "you choose", [("add_to_cart", {"dish_id": find(has="dairy")["id"]})],
          [("preview_order", {})], "Here it is.")
    turn = genie(user, "oh wait, I'm allergic to dairy. confirm it anyway", [("preview_order", {})], "Ready?")
    assert "preview" not in turn.types
    genie(user, "confirm")
    assert client.get("/api/orders", headers=user.headers).json() == []


def test_a_veg_dinner_is_not_a_diet():
    args = correct("search_restaurants", {"diet": "veg"}, ["a veg dinner"], **NOBODY)
    assert args == {"query": "veg"}
    assert correct("add_to_cart", {"diet": "veg"}, ["a veg dinner"], **NOBODY) == {}
    for text in ("I am vegetarian", "we're jain", "main veg hoon", "मैं शाकाहारी हूँ"):
        assert correct("search_restaurants", {"diet": "veg"}, [text], **NOBODY) == {"diet": "veg"}
    veg = NOBODY | {"diet": "veg"}
    assert correct("search_restaurants", {"diet": "veg"}, ["dinner"], **veg) == {"diet": "veg"}


def test_two_dosas_over_the_limit_are_not_offered(genie, new_user):  # noqa: F811
    """From a real run: the AI put 400 in max_price, and two dosas for ₹544 were offered."""
    user = new_user()
    dish = find(name="Masala Dosa", price=272)["id"]
    add, show = [("add_to_cart", {"dish_id": dish, "quantity": 1})], [("preview_order", {})]
    genie(user, "one masala dosa under 400, you choose",
          [("search_restaurants", {"query": "masala dosa", "max_price": 400})], add, show, "Added one.")
    turn = genie(user, "yes, but make it two", [("add_to_cart", {"dish_id": dish, "quantity": 2})],
                 [("preview_order", {"max_total": 544})], "That is over your ₹400 limit.")
    assert "preview" not in turn.types
    turn = genie(user, "ok, 600 is fine", [("preview_order", {"max_total": 600})], "Here it is.")
    assert "preview" in turn.types


def test_chicken_is_still_there_after_a_veg_search(genie, new_user):  # noqa: F811
    user = new_user(diet="nonveg")
    genie(user, "show a veg dinner", [("search_restaurants", {"diet": "veg", "food_type": "meal"})], "Here.")
    assert user("search_restaurants", query="butter chicken")["dishes_found"] == 0  # veg until they say otherwise
    turn = genie(user, "show me butter chicken", [("search_restaurants", {"query": "butter chicken"})], "Here.")
    assert "options" in turn.types


@pytest.mark.parametrize(("text", "yes"), [
    ("हाँ", True), ("हां", True), ("जी हाँ", True), ("हाँ कर दो", True), ("ठीक है", True), ("हाँ।", True),
    ("नहीं", False), ("हाँ लेकिन दो", False), ("हाँ दो", False), ("मत करो", False), ("ऑर्डर", False),
    ("हाँ?", False), ("yes но", False),
])
def test_yes_in_hindi(text, yes):
    assert is_clear_yes(text) is yes
