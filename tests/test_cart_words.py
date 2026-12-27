"""The cart only holds what the customer asked for: no other dish, no other amount, and nothing taken out."""

import pytest

from tests.data import find
from tests.test_break_genie import orders
from tests.test_genie import genie  # noqa: F401
from tests.test_who_is_who import me  # noqa: F401

DOSA = find(name="Masala Dosa", price=272)

RICE = find(name="Lemon Rice", has="peanut", skip=(DOSA["restaurant_id"],))
NOTHING = [("search_restaurants", {"query": "paneer biryani"})]
OTHERS = [("search_restaurants", {"query": "dosa"})]


def add(dish=DOSA, **more):
    return [("add_to_cart", {"dish_id": dish["id"], **more})]


def cart(me):  # noqa: F811
    return {i["dish_id"]: i["quantity"] for i in me.user("view_cart")["items"]}


def with_a_dosa(genie, me, amount=1):  # noqa: F811
    genie(me.user, f"{amount} masala dosa, you choose", OTHERS, add(quantity=amount), "Here.")
    assert cart(me) == {DOSA["id"]: amount}


@pytest.mark.parametrize("text", ["order a paneer biryani", "order paneer biryani, you choose", "get me paneer biryani, whatever is good"])
def test_no_other_dish_if_we_do_not_have_it(genie, me, text):  # noqa: F811
    turn = genie(me.user, text, NOTHING, OTHERS, add(), "We don't have it. Pick one of these.")
    assert cart(me) == {} and "options" in turn.types and "preview" not in turn.types


def test_but_what_they_named_too_is_added(genie, me):  # noqa: F811
    genie(me.user, "paneer biryani and a masala dosa, you choose", NOTHING, OTHERS, add(), "Here.")
    assert cart(me) == {DOSA["id"]: 1}


def test_and_the_next_message_may_choose(genie, me):  # noqa: F811
    genie(me.user, "order a paneer biryani", NOTHING, "We don't have it.")
    genie(me.user, "you choose the best option", NOTHING, OTHERS, add(), "Here.")
    assert cart(me) == {DOSA["id"]: 1}


@pytest.mark.parametrize(("text", "sent", "count"), [
    ("a masala dosa, you choose", 2, 1), ("masala dosa, you choose", 5, 1), ("3 masala dosas, you choose", 3, 3), ("three dosas, you choose", 3, 3),
    ("dosa for me and my wife, you choose", 2, 2), ("a couple of dosas, you choose", 2, 2), ("छह डोसा, you choose", 6, 6), ("dosas for everyone, 4 people, you choose", 4, 4),
])
def test_the_amount_is_what_they_said(genie, me, text, sent, count):  # noqa: F811
    genie(me.user, text, OTHERS, add(quantity=sent), "Here.")
    assert cart(me) == {DOSA["id"]: count}


@pytest.mark.parametrize("text", ["also add an idli, you choose", "show me something sweet, you choose", "my daughter is allergic to peanuts", "how long will it take?", "hello"])
def test_what_is_there_stays_as_it_is(genie, me, text):  # noqa: F811
    with_a_dosa(genie, me, 2)
    genie(me.user, text, add(quantity=5), add(quantity=0), "Here.")
    assert cart(me) == {DOSA["id"]: 2}


@pytest.mark.parametrize(("text", "sent"), [("make it 3", 3), ("one more please", 3), ("only one", 1), ("remove the dosa", 0), ("I don't want the dosa", 0), ("dosa hata do", 0), ("डोसा हटा दो", 0)])
def test_what_they_ask_for_is_changed(genie, me, text, sent):  # noqa: F811
    with_a_dosa(genie, me, 2)
    genie(me.user, text, add(quantity=sent), "Done.")
    assert cart(me) == ({DOSA["id"]: sent} if sent else {})


def test_another_restaurant_never_empties_the_cart_unasked(genie, me):  # noqa: F811
    with_a_dosa(genie, me)
    search = [("search_restaurants", {"query": "lemon rice"})]
    genie(me.user, "lemon rice, you choose", search, add(RICE, replace_cart=True), "Replace your cart?")
    assert cart(me) == {DOSA["id"]: 1}
    genie(me.user, "yes", add(RICE, replace_cart=True), "Done.")
    assert cart(me) == {RICE["id"]: 1}


# ---------- + and - on the website ----------

def renew(client, me, chat):  # noqa: F811
    return client.post(f"/api/orders/preview?chat_id={chat}&renewed=true", headers=me.user.headers).json()


def test_the_order_is_what_the_cart_shows(client, genie, me):  # noqa: F811
    chat = genie(me.user, "a masala dosa, you choose", OTHERS, add(), [("preview_order", {})], "Here.").events[0]["chat_id"]
    client.put("/api/cart/items", json={"dish_id": DOSA["id"], "quantity": 4}, headers=me.user.headers)
    assert renew(client, me, chat)["total"] == 4 * DOSA["price"]
    genie(me.user, "yes")
    placed = orders(client, me.user)
    assert len(placed) == 1 and placed[0]["total"] == 4 * DOSA["price"]


def test_a_renewed_preview_does_not_catch_a_yes_to_something_else(client, genie, me):  # noqa: F811
    chat = genie(me.user, "a masala dosa, you choose", OTHERS, add(), [("preview_order", {})], "Here.").events[0]["chat_id"]
    genie(me.user, "what desserts are there?", "Shall I look for kheer?")
    client.put("/api/cart/items", json={"dish_id": DOSA["id"], "quantity": 2}, headers=me.user.headers)
    renew(client, me, chat)
    genie(me.user, "yes", "Here is some kheer.")
    assert orders(client, me.user) == []
