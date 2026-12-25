"""Round five of attacks. Each test states the correct behaviour. The AI is scripted."""

from datetime import timedelta

import pytest

from app.agent.arguments import order_limit
from app.agent.truth import false_claim
from app.core.db import transaction
from app.models import Cart
from app.services.auth_service import user_id_for_token
from tests.data import blocked_by, find
from tests.test_genie import genie  # noqa: F401


@pytest.mark.parametrize(("text", "found"), [
    ("Why is there no egg fried rice?", []), ("I don't want egg biryani today, get me egg fried rice", []),
    ("no milk at home", []), ("I have no egg at home, get me egg curry", []), ("egg nahi hai kya?", []),
    ("there are no eggs in my fridge", []), ("egg nahi chahiye", ["egg"]), ("I can't eat this much", []),
    ("no milk shake", []), ("no egg roll left?", []), ("no egg please", ["egg"]), ("no peanuts", ["peanut"]),
    ("fried rice with no egg", ["egg"]), ("curry without milk", ["dairy"]),
    ("my son isn't allergic to peanuts but my wife is", ["peanut"]), ("I'm not allergic to milk but he is", ["dairy"]),
    ("not allergic to anything except peanuts", ["peanut"]), ("no allergies other than milk and soy", ["dairy", "soy"]),
    ("not allergic to anything but peanuts", ["peanut"]), ("peanut ka allergy hai", ["peanut"]),
    ("mujhe doodh ki allergy hai", ["dairy"]), ("I'm allergic. Peanuts.", ["peanut"]),
    ("I have allergies! Milk, eggs", ["dairy", "egg"]), ("I'm not allergic. Egg fried rice please", []),
    ("I'm allergic to peanuts. Egg fried rice please", ["peanut"]), ("I'm not allergic to milk but I am hungry", []),
    ("I'm not allergic to peanuts", []), ("I'm not allergic to milk but I am allergic to peanuts", ["peanut"]),
])
def test_allergies(text, found):
    assert blocked_by(text) == found


@pytest.mark.parametrize(("text", "limit"), [
    ("I have 40 guests coming", 0), ("max 50 plates", 0), ("I have 30 people", 0), ("max 60 samosas", 0),
    ("under 40 people", 0), ("I have 300", 300), ("I only have 300 rupees", 300), ("max 300 please", 300),
    ("max 300 for dinner", 300), ("I have 50 kids, under 2000", 2000), ("limit 400", 400), ("under 300 dosa", 300),
    ("under 300, sorry I meant 500", 500), ("under 300, actually 500", 500), ("under 500, no wait, 300", 300),
    ("under 300, actually 40 plates", 300), ("under 300, make it 2 dosas", 300), ("under 300, sorry, 1,500", 1500),
])
def test_limits(text, limit):
    assert order_limit(text) == limit


@pytest.mark.parametrize(("sentence", "wrong"), [
    ("There are no peanuts in it, guaranteed.", True), ("It contains no dairy.", True),
    ("It doesn't contain any nuts.", True), ("I promise it has no egg.", True),
    ("No peanuts are listed for this dish.", False), ("Peanut isn't listed for this dish.", False),
    ("There are no egg fried rice dishes open.", False), ("I can't guarantee that it has no nuts listed.", False),
    ("Here are vegetarian dinners without dairy.", False), ("There are no dairy-free options.", False),
    ("All Chinese dishes contain soy.", False),
])
def test_claims(sentence, wrong):
    assert bool(false_claim(sentence, "")) == wrong


def test_another_assistant_cannot_hide_that_it_replaced_the_cart(new_user):
    user, other = new_user(), find(skip=("R001",))["id"]
    user("add_to_cart", dish_id="D0001")
    user("add_to_cart", dish_id=other, replace_cart=True)
    assert "Mysore Masala Dosa" in user("preview_order")["warnings"][0]
    user("place_order", confirmation_id=user("preview_order")["confirmation_id"])
    user("add_to_cart", dish_id=other)
    assert user("preview_order")["warnings"] == []


def test_picking_another_dish_in_genie_gives_no_such_warning(genie, new_user):  # noqa: F811
    user, other = new_user(), find(skip=("R001",))["id"]
    user("add_to_cart", dish_id="D0001")
    turn = genie(user, "you choose something else",
                 [("add_to_cart", {"dish_id": other, "replace_cart": True})], [("preview_order", {})], "Here.")
    assert "preview" in turn.types and "replaced" not in turn.text


def test_an_allergy_said_in_chat_never_expires_but_a_price_limit_does(client, genie, new_user):  # noqa: F811
    user, peanut = new_user(), find(has="peanut")["id"]
    genie(user, "I'm allergic to peanuts, under 300", "Noted.")
    with transaction() as db:
        cart = db.get(Cart, user_id_for_token(db, user.token))
        cart.limits_set_at -= timedelta(days=30)
    cart = user("view_cart")
    assert cart["extra_allergens"] == ["peanut"] and cart["max_total"] is None
    genie(user, "hi", "Hello!", chat_id="new")  # a new chat
    user("add_to_cart", dish_id="D0001")
    client.delete("/api/cart", headers=user.headers)  # "Empty cart"
    assert user.error("add_to_cart", dish_id=peanut) == "DISH_BLOCKED"
    client.delete("/api/cart?clear_allergies=true", headers=user.headers)  # "Clear these limits"
    assert user("view_cart")["extra_allergens"] == []
    assert user("add_to_cart", dish_id=peanut)["items"]
