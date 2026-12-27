"""Three open restaurants in Bengaluru are called Urban. Genie took all of them, and then one of its own choice."""

import pytest

from app.agent.choice import which_places
from tests.data import DISHES, RESTAURANTS
from tests.test_full_list import lines_of, options_in
from tests.test_genie import genie  # noqa: F401

NAMES = sorted(r["name"] for r in RESTAURANTS.values() if r["city"] == "Bengaluru" and r["is_open"])
URBAN = [n for n in NAMES if n.startswith("Urban")]
STREET = ["Urban Co 37", "Urban Junction 109"]
SAME = sorted({d["name"].split(" (")[0] for d in DISHES if RESTAURANTS[d["restaurant_id"]]["name"] == STREET[0]}
              & {d["name"].split(" (")[0] for d in DISHES if RESTAURANTS[d["restaurant_id"]]["name"] == STREET[1]})[0]


@pytest.mark.parametrize("text", ["order dishes from urban restaurant", "from urban", "something from the urban restaurant please", "urban ka menu", "2 pani puri from urban"])
def test_genie_asks_which_one(genie, new_user, text):  # noqa: F811
    turn = genie(new_user(city="Bengaluru"), text)  # there is no script: the AI isn't asked
    assert [line.split(",")[0].removeprefix("• ") for line in lines_of(turn)] == URBAN and "3 open restaurants" in turn.text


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


def ask_for_the_same(genie, user, text, **where):  # noqa: F811
    dish = next(d["id"] for d in DISHES if d["name"].startswith(SAME) and RESTAURANTS[d["restaurant_id"]]["name"] == STREET[1])
    return genie(user, text, [("search_restaurants", {"query": SAME, **where})], [("add_to_cart", {"dish_id": dish})], [("preview_order", {})], "Here it is.")


def test_a_dish_that_two_restaurants_have_is_not_chosen_for_them(genie, new_user):  # noqa: F811
    user = new_user(city="Bengaluru")
    genie(user, "show me street food", [("search_restaurants", {"query": SAME})], "Here!")
    turn = ask_for_the_same(genie, user, f"order {SAME.lower()}")
    assert user("view_cart")["items"] == [] and "preview" not in turn.types
    assert len({o["restaurant_name"] for o in options_in(turn)}) > 1


@pytest.mark.parametrize("text", [f"order {SAME.lower()} from urban junction", f"{SAME.lower()}, you choose"])
def test_they_said_which_or_left_it_to_us(genie, new_user, text):  # noqa: F811
    user = new_user(city="Bengaluru")
    genie(user, "show me street food", [("search_restaurants", {"query": SAME})], "Here!")
    ask_for_the_same(genie, user, text)
    assert len(user("view_cart")["items"]) == 1
