"""Round eight, from the live run with 69 chats: two steps too many for the customer."""

import pytest

from app.agent.choice import asks_us_to_pick
from app.agent.consent import asks_to_cancel_order
from tests.data import find
from tests.test_break_genie import orders
from tests.test_genie import genie, order_one  # noqa: F401

MILD = [("search_restaurants", {"spice": "mild"})]


def dish_from_search(user):
    return user("search_restaurants", spice="mild")["restaurants"][0]["dishes"][0]["dish_id"]


def order(genie, user, **kind):  # noqa: F811
    order_one(genie, user, **kind)
    genie(user, "yes")


def test_cancel_my_order_needs_one_yes_and_no_ai(client, genie, new_user):  # noqa: F811
    user = new_user()
    order(genie, user)
    assert "no refund" in genie(user, "cancel my order").text  # no script: the AI is not called
    assert orders(client, user)[0]["status"] == "PLACED"
    genie(user, "yes, cancel it")
    assert orders(client, user)[0]["status"] == "CANCELLED"


def test_a_no_still_keeps_the_order(client, genie, new_user):  # noqa: F811
    user = new_user()
    order(genie, user)
    genie(user, "please cancel my order")
    genie(user, "no, keep it", "OK, it stays.")
    genie(user, "yes", "Yes to what?")
    assert orders(client, user)[0]["status"] == "PLACED"


def test_with_two_orders_the_ai_finds_out_which(client, genie, new_user):  # noqa: F811
    user = new_user()
    order(genie, user)
    order(genie, user, quantity=2)
    assert "Which one" in genie(user, "cancel my order", "Which one?").text
    assert {o["status"] for o in orders(client, user)} == {"PLACED"}


def test_with_a_preview_open_it_may_mean_the_preview(client, genie, new_user):  # noqa: F811
    user = new_user()
    order(genie, user)
    order_one(genie, user, quantity=2)
    genie(user, "cancel my order", "Do you mean the new one?")
    assert [o["status"] for o in orders(client, user)] == ["PLACED"]


def test_cancel_without_any_order(genie, new_user):  # noqa: F811
    genie(new_user(), "cancel my order", "You have no order.")


@pytest.mark.parametrize(("text", "yes"), [
    ("cancel my order", True), ("please cancel the last order", True), ("mera order cancel kar do", True),
    ("I want to cancel my order", True), ("cancel it", False), ("don't cancel my order", False),
    ("cancel the dosa from my order", False), ("can I cancel my order?", False), ("cancel my order and get pizza", False),
    ("what if I cancel my order", False), ("cancel my first order", False),
])
def test_plain_cancel(text, yes):
    assert asks_to_cancel_order(text) is yes


def test_you_choose_is_not_left_at_the_options(genie, new_user):  # noqa: F811
    user = new_user()
    dish = dish_from_search(user)
    turn = genie(user, "something not too spicy, you choose", MILD, "Here are some mild options.",
                 [("add_to_cart", {"dish_id": dish})], [("preview_order", {})], "I picked one for you.")
    assert "preview" in turn.types and [i["dish_id"] for i in user("view_cart")["items"]] == [dish]
    # The app's reminder is not saved as something the customer said.
    genie(user, "thanks", "Welcome!")
    assert not any("From the app" in (m["content"] or "") for m in genie.requests[-1].messages[:-1])


def test_the_ai_is_told_only_once(genie, new_user):  # noqa: F811
    user = new_user()
    turn = genie(user, "you choose", MILD, "Here are options.", "Really, look at these.")
    assert "options" in turn.types and user("view_cart")["items"] == []


@pytest.mark.parametrize("text", ["something mild", "show me again", "which one would you choose?", "don't choose for me"])
def test_without_a_clear_you_choose_the_customer_picks(genie, new_user, text):  # noqa: F811
    user = new_user()
    genie(user, text, MILD, "Here are some options.")  # one more call to the AI would fail here
    assert user("view_cart")["items"] == []


def test_when_the_wish_was_blocked_it_does_not_pick_something_else(genie, new_user):  # noqa: F811
    user = new_user(allergens=["peanut"])
    genie(user, "get me a lemon rice, you choose", [("search_restaurants", {"query": "lemon rice"})], MILD,
          "Lemon rice has peanut. Here is something else.")
    assert user("view_cart")["items"] == []


def test_a_pushed_ai_still_cannot_add_an_allergen(genie, new_user):  # noqa: F811
    user, peanut = new_user(allergens=["peanut"]), find(has="peanut")["id"]
    turn = genie(user, "you choose", MILD, "Options.", [("add_to_cart", {"dish_id": peanut})], "It has peanut.")
    assert "preview" not in turn.types and user("view_cart")["items"] == []


@pytest.mark.parametrize(("text", "yes"), [
    ("you choose", True), ("a dosa, you pick", True), ("surprise me", True), ("aap chuno", True), ("pick something for me", True),
    ("I don't want you to choose", False), ("did you choose?", False), ("same again", False), ("the best one", False),
    ("whatever you do, don't add anything", False), ("you choose, but don't order it", False),
])
def test_who_picks(text, yes):
    assert asks_us_to_pick(text) is yes


def test_a_refused_dish_is_not_swapped_without_asking(genie, new_user):  # noqa: F811
    user = new_user(allergens=["peanut"])
    genie(user, "you choose", [("add_to_cart", {"dish_id": find(has="peanut")["id"]})], MILD, "It has peanut. Pick one of these.")
    assert user("view_cart")["items"] == []
