"""Three open restaurants in Bengaluru are called Urban. Genie took all of them, and then one of its own choice."""

import pytest

from app.agent import which
from app.agent.choice import which_places
from tests.data import DISHES, RESTAURANTS
from tests.test_full_list import options_in
from tests.test_genie import genie  # noqa: F401

NAMES = sorted(r["name"] for r in RESTAURANTS.values() if r["city"] == "Bengaluru" and r["is_open"])
URBAN = [n for n in NAMES if n.startswith("Urban")]
STREET = ["Urban Co 37", "Urban Junction 109"]
SAME = sorted({d["name"].split(" (")[0] for d in DISHES if RESTAURANTS[d["restaurant_id"]]["name"] == STREET[0]}
              & {d["name"].split(" (")[0] for d in DISHES if RESTAURANTS[d["restaurant_id"]]["name"] == STREET[1]})[0]


@pytest.mark.parametrize("text", ["order dishes from urban restaurant", "from urban", "something from the urban restaurant please", "urban ka menu"])
def test_genie_asks_which_one(genie, new_user, text):  # noqa: F811
    turn = genie(new_user(city="Bengaluru"), text)  # there is no script: the AI isn't asked
    assert [line.split(",")[0].split(". ")[1] for line in turn.text.splitlines() if line[1:3] == ". "] == URBAN and "3 open restaurants" in turn.text


@pytest.mark.parametrize("text", [
    "order from Urban Junction 109", "menu of urban co", "any urban restaurant", "order from urban, you choose", "dosa menu", "a dosa please", "chinese restaurant",
    "biryani from biryani express", "food from bengaluru", "order from the best restaurant", "north indian menu give me 25 dishes", "delivered from 7 pm",
])
def test_nothing_to_ask(text):
    assert which_places(text, NAMES) == []


def test_the_answer_goes_to_the_ai_and_a_new_order_from_the_cart_is_not_asked(genie, new_user):  # noqa: F811
    user = new_user(city="Bengaluru")
    genie(user, "order dishes from urban restaurant")
    turn = genie(user, "urban co", [("search_restaurants", {"restaurant_name": "Urban Co 37"})], "Here!")
    assert {o["restaurant_name"] for o in options_in(turn)} == {"Urban Co 37"}
    user("add_to_cart", dish_id=options_in(turn)[0]["dish_id"])
    genie(user, "one more dish from urban", [("search_restaurants", {"restaurant_name": "Urban Co 37"})], "Here!")


@pytest.mark.parametrize(("answer", "name"), [
    ("co", "Urban Co 37"), ("urban junction", "Urban Junction 109"), ("the second one", "Urban Junction 109"), ("3", "Urban Point 115"), ("109", "Urban Junction 109"), ("last", "Urban Point 115"),
])
def test_the_first_request_goes_on_after_the_answer(genie, new_user, answer, name):  # noqa: F811
    user = new_user(city="Bengaluru")
    genie(user, "order 2 dishes from urban")
    turn = genie(user, answer, [("search_restaurants", {"restaurant_name": name})], "Here!")
    assert f"order 2 dishes from urban. From {name}" in genie.requests[0 if len(genie.requests) == 2 else -2].messages[-1]["content"]
    assert {o["restaurant_name"] for o in options_in(turn)} == {name}


def test_something_else_than_an_answer_is_a_new_wish(genie, new_user):  # noqa: F811
    user = new_user(city="Bengaluru")
    genie(user, "order from urban")
    turn = genie(user, "show me some dosa instead", [("search_restaurants", {"query": "dosa"})], "Here!")
    assert "dosa" in options_in(turn)[0]["name"].lower()


# ---------- The same for dishes: other sizes, and other restaurants ----------

LOOK = [("search_restaurants", {"query": "masala dosa"})]


def find_dish(place, size=""):
    return next(d["id"] for d in DISHES if RESTAURANTS[d["restaurant_id"]]["name"] == place and d["name"] == f"Masala Dosa{size}")


def order(genie, user, text, *after):  # noqa: F811
    """The AI takes the first one it finds, as it did. When we ask instead, it isn't called again."""
    return genie(user, text, LOOK, [("add_to_cart", {"dish_id": find_dish("Sweet Corner 85", " (Large)")})], *after)


def cart(user):
    return [(i["name"], i["quantity"]) for i in user("view_cart")["items"]]


@pytest.mark.parametrize("text", ["order a masala dosa", "order 10 masala dosa for the office", "masala dosa from sweet corner"])
def test_a_dish_that_fits_several_is_asked_about(genie, new_user, text):  # noqa: F811
    user = new_user(city="Bengaluru")
    turn = order(genie, user, text)
    assert cart(user) == [] and "preview" not in turn.types and "Which one" in turn.text
    names = {o["name"].split(" (")[0] for o in options_in(turn)}
    assert names == {"Masala Dosa"} and len(options_in(turn)) > 1  # and no Mysore Masala Dosa
    assert len({o["restaurant_name"] for o in options_in(turn)}) == (1 if "sweet" in text else 2)


@pytest.mark.parametrize("answer", ["2", "the second one", "number 2"])
def test_the_amount_is_kept_after_the_answer(genie, new_user, answer):  # noqa: F811
    user = new_user(city="Bengaluru")
    second = options_in(order(genie, user, "order 10 masala dosa for the office"))[1]
    turn = genie(user, answer)  # there is no script: the AI isn't asked
    assert "preview" in turn.types and cart(user) == [(second["name"], 10)]


def test_an_answer_can_leave_several(genie, new_user):  # noqa: F811
    user = new_user(city="Bengaluru")
    order(genie, user, "order 3 masala dosa")
    turn = genie(user, "from chaat hub")
    assert cart(user) == [] and {o["restaurant_name"] for o in options_in(turn)} == {"Chaat Hub 1"}
    genie(user, "1")
    assert cart(user)[0][1] == 3


def test_nothing_is_asked_if_we_may_choose(genie, new_user):  # noqa: F811
    user = new_user(city="Bengaluru")
    order(genie, user, "masala dosa, you choose", [("preview_order", {})], "Added.")
    assert len(cart(user)) == 1


def test_no_question_after_they_pressed_one(genie, new_user):  # noqa: F811
    user = new_user(city="Bengaluru")
    options = options_in(order(genie, user, "order a masala dosa"))
    user("add_to_cart", dish_id=options[0]["dish_id"])
    genie(user, "make it 2", [("add_to_cart", {"dish_id": options[0]["dish_id"], "quantity": 2})], [("preview_order", {})], "Two.")
    assert cart(user) == [(options[0]["name"], 2)]


def test_the_same_name_restaurant_and_price_twice_is_one_dish():
    rows = [["A", "Dal Fry", "Grill Co 43", 200], ["B", "Dal Fry", "Grill Co 43", 200]]
    assert not which.several(rows) and which.several([*rows, ["C", "Dal Fry", "Grill Co 43", 210]])


def test_the_full_name_and_the_price_are_enough(genie, new_user):  # noqa: F811
    user = new_user(city="Bengaluru")
    one = options_in(order(genie, user, "order a masala dosa"))[0]
    genie(user, f"{one['name']} from {one['restaurant_name']} {one['price']}")
    assert cart(user) == [(one["name"], 1)]


# ---------- The customer's chat: food from Urban Point in the cart, then "order dalebi from urban" ----------

def with_urban_point_in_the_cart(new_user):
    user = new_user(city="Bengaluru")
    user("add_to_cart", dish_id=next(d["id"] for d in DISHES if RESTAURANTS[d["restaurant_id"]]["name"] == "Urban Point 115"))
    return user


@pytest.mark.parametrize("text", ["order dalebi from urban", "order dabeli from urban", "2 dabeli from urban resturant", "2 pani puri urban"])
def test_the_cart_does_not_answer_for_them(genie, new_user, text):  # noqa: F811
    turn = genie(with_urban_point_in_the_cart(new_user), text)
    assert "2 open restaurants" in turn.text and "Urban Co 37" in turn.text and "Urban Junction 109" in turn.text
    assert "Urban Point" not in turn.text  # it doesn't sell dabeli


def test_urban_alone_is_asked_about_too(genie, new_user):  # noqa: F811
    assert "3 open restaurants" in genie(with_urban_point_in_the_cart(new_user), "show me dishes from urban").text


def test_one_more_from_the_same_place_is_not_asked(genie, new_user):  # noqa: F811
    user = with_urban_point_in_the_cart(new_user)
    turn = genie(user, "add egg fried rice from urban too", "Which size?")
    assert "open restaurants" not in turn.text and "too. From Urban Point 115" in genie.requests[-1].messages[-1]["content"]


@pytest.mark.parametrize("text", ["which urban resturant has dalebi in mneu", "now switch to urban resturant with higher rating"])
def test_a_question_about_them_is_for_the_ai(text):
    assert which_places(which.fix_spelling(text, {"urban", "dabeli"}), NAMES) == []


@pytest.mark.parametrize(("typed", "right"), [
    ("dalebi from urban resturant", "dabeli from urban restaurant"), ("egg fired rice", "egg fried rice"), ("panner tikka", "paneer tikka"), ("masla dosa", "masala dosa"),
    ("order something nice please", "order something nice please"), ("my friend is allergic", "my friend is allergic"), ("spicy food for three people", "spicy food for three people"),
    ("show me the cheapest place", "show me the cheapest place"), ("great, thanks", "great, thanks"),
])
def test_spelling(typed, right):
    known = {"dabeli", "urban", "fried", "paneer", "masala", "dosa", "tikka", "egg", "rice", "spice", "green", "corner", "point", "chicken", "kitchen", "special"}
    assert which.fix_spelling(typed, known) == right


@pytest.mark.parametrize("text", ["peanut is not my allergy", "peanuts are not my allergy"])
def test_not_my_allergy_asks_and_then_removes_it(client, genie, new_user, text):  # noqa: F811
    user = new_user(city="Bengaluru", allergens=["peanut"])
    assert "yes" in genie(user, text).text.lower()
    assert client.get("/api/me", headers=user.headers).json()["allergens"] == ["peanut"]
    genie(user, "yes")
    assert client.get("/api/me", headers=user.headers).json()["allergens"] == []
