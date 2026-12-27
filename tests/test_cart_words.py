"""The cart only holds what the customer asked for: no other dish, no other amount, and nothing taken out."""

from pathlib import Path

import pytest

from app.agent import choice
from app.services import cart_service
from tests.data import DISHES, find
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


# ---------- The customer's own chat: 20 + 20, "add 10 more from another type", and the AI made 15 + 20 + 15 ----------

BIRYANI = [d for d in DISHES if d["restaurant_id"] == find(city="Mumbai", name="Veg Dum Biryani")["restaurant_id"] and "Biryani" in d["name"]]


@pytest.fixture
def fifty(genie, new_user):  # noqa: F811
    user = new_user(city="Mumbai", diet="veg")
    ids = [d["id"] for d in BIRYANI if d["veg_type"] == "veg"][:3]
    look = [("search_restaurants", {"query": "biryani"})]
    genie(user, "show me veg biryani", look, "Here.")
    genie(user, "order 20 from each type, you choose", look, *[[("add_to_cart", {"dish_id": i, "quantity": 20})] for i in ids[:2]], "Here.")
    return user, ids, look


def amounts(user):
    return [i["quantity"] for i in sorted(user("view_cart")["items"], key=lambda i: i["dish_id"])]


@pytest.mark.parametrize("text", ["no add 10 more quantities from another type of biryani", "add 10 more of another type, you choose", "no, I want 10 more from a different biryani, you choose"])
@pytest.mark.parametrize("first", [0, 1])
def test_ten_more_of_another_type_takes_nothing_from_the_others(genie, fifty, text, first):  # noqa: F811
    user, ids, look = fifty
    calls = [[("add_to_cart", {"dish_id": ids[0], "quantity": 15})], [("add_to_cart", {"dish_id": ids[2], "quantity": 15})]]
    genie(user, f"{text}, you choose", look, *(calls if first else calls[::-1]), "Here.")
    assert amounts(user) == [20, 20, 10]


def test_a_question_changes_no_amount(genie, fifty):  # noqa: F811
    user, ids, look = fifty
    genie(user, "there are 5 types of birayni why did you order only 2?", [("add_to_cart", {"dish_id": ids[0], "quantity": 10})], "Because 50 is the limit.")
    assert amounts(user) == [20, 20]


def test_a_full_cart_says_how_much_fits(fifty):  # noqa: F811
    user, ids, _ = fifty
    assert user.error("add_to_cart", dish_id=ids[2], quantity=20) == "CART_FULL"


@pytest.mark.parametrize(("text", "sent", "have", "count"), [
    ("add 10 more", 30, 20, 30), ("make it 15", 15, 20, 15), ("5 more please", 25, 20, 25), ("add 5 more", 5, 20, 20), ("remove 5", 15, 20, 15), ("only 5", 5, 20, 5),
    ("one more", 3, 2, 3), ("another one", 3, 2, 3), ("double it", 4, 2, 4), ("less please", 1, 2, 1), ("also a coke", 1, 2, 2), ("add raita", 5, 2, 2),
    ("under 300 please", 1, 2, 2), ("add 3 more", 9, 2, 5), ("too many, 2 is enough", 2, 5, 2), ("एक और", 3, 2, 3),
])
def test_what_an_amount_means(text, sent, have, count):
    assert choice.amount_they_mean(text, sent, have) == count


# ---------- Above the customer's own limit ----------

def by_hand(client, me, amount, chat):  # noqa: F811
    client.put("/api/cart/items", json={"dish_id": DOSA["id"], "quantity": amount}, headers=me.user.headers)
    return client.post(f"/api/orders/preview?chat_id={chat}", headers=me.user.headers).json()


def test_the_limit_stops_the_ai_but_only_asks_the_customer(client, genie, me):  # noqa: F811
    search = [("search_restaurants", {"query": "dosa", "max_total": 300})]
    chat = genie(me.user, "masala dosa, 300 ke andar, you choose", search, add(), [("preview_order", {})], "Yeh raha.").events[0]["chat_id"]
    genie(me.user, "make it 2", add(quantity=2), "Limit se zyada hai.")
    assert me.user.error("preview_order") == "OVER_LIMIT"  # the AI can't go above it
    shown = by_hand(client, me, 5, chat)
    assert shown["total"] == 1360 and "first limit was ₹300" in shown["needs_second_yes"][0]
    assert "pehli limit ₹300" in genie(me.user, "haan").text and orders(client, me.user) == []
    genie(me.user, "haan")
    assert [o["total"] for o in orders(client, me.user)] == [1360]


def test_the_button_asks_twice_too(client, genie, me):  # noqa: F811
    chat = genie(me.user, "show me dosa under 300", [("search_restaurants", {"query": "dosa"})], "Here.").events[0]["chat_id"]
    shown = by_hand(client, me, 3, chat)
    body = {"confirmation_id": shown["confirmation_id"], "second_yes": False}
    assert client.post("/api/orders", json=body, headers=me.user.headers).json()["result"] == "needs_second_yes"
    assert client.post("/api/orders", json=body | {"second_yes": True}, headers=me.user.headers).json()["result"] == "placed"


def test_no_code_words_in_what_the_customer_reads(genie, me):  # noqa: F811
    genie(me.user, "show me dosa under 200", [("search_restaurants", {"query": "dosa"})], "Here.")
    me.user("add_to_cart", dish_id=DOSA["id"])
    text = genie(me.user, "confirm my order").text
    assert "limit" in text and not any(word in text for word in ("max_total", "quantity 0", "_"))


@pytest.mark.parametrize(("city", "cuisine", "says"), [("Mumbai", "Desserts", "Nobody in Mumbai sells it"), ("Chennai", "North Indian", "only closed now")])
def test_not_sold_here_or_only_closed(new_user, city, cuisine, says):
    assert says in new_user(city=city)("search_restaurants", cuisine=cuisine)["note"]


# ---------- Fifty of one dish. With the old limit of 20, a "43" in a restaurant's name could do less harm ----------

def add_with(genie, new_user, text, sent, look=None):  # noqa: F811
    user = new_user(city="Mumbai", diet="veg")
    dish = next(d["id"] for d in BIRYANI if d["veg_type"] == "veg")
    look = look or [("search_restaurants", {"query": "biryani"})]
    genie(user, "show me veg biryani", look, "Here.")
    genie(user, text, look, [("add_to_cart", {"dish_id": dish, "quantity": sent})], "Here.")
    return amounts(user)


@pytest.mark.parametrize(("text", "sent", "count"), [
    ("order 50 veg dum biryani for a party, you choose", 50, [50]), ("30 plates of veg dum biryani, you choose", 30, [30]),
    ("order 50 veg dum biryani, you choose", 20, [50]), ("pachas veg dum biryani, you choose", 50, [50]), ("bees veg dum biryani, you choose", 20, [20]),
    ("veg dum biryani from Grill Co 43, you choose", 2, [1]), ("veg dum biryani from Grill Co 43, you choose", 43, [1]),
    ("veg dum biryani, flat 42, you choose", 42, [1]), ("veg dum biryani under 45 minutes, you choose", 45, [1]),
    ("2 veg dum biryani from Grill Co 43, you choose", 43, [2]), ("51 veg dum biryani, you choose", 51, []),
])
def test_only_an_amount_of_food_counts(genie, new_user, text, sent, count):  # noqa: F811
    assert add_with(genie, new_user, text, sent) == count


def test_the_order_never_holds_more_than_fifty(fifty):  # noqa: F811
    user, ids, _ = fifty
    assert user.error("add_to_cart", dish_id=ids[0], quantity=31) == "CART_FULL"
    user("add_to_cart", dish_id=ids[1], quantity=0)
    assert user("add_to_cart", dish_id=ids[0], quantity=50)["items"][0]["quantity"] == 50
    assert user.error("add_to_cart", dish_id=ids[1], quantity=1) == "CART_FULL"
    assert user.error("add_to_cart", dish_id=ids[0], quantity=51) == "BAD_QUANTITY"
    assert amounts(user) == [50]


def test_the_website_knows_the_same_limit():
    page = (Path(__file__).parent.parent / "app/static/app.js").read_text()
    assert f"MOST_IN_ORDER = {cart_service.MAX_IN_CART};" in page
