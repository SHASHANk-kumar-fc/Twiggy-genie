"""What is set in "Browse and filter" counts in the chat: the customer saw a 4.4 dish with the 4.5 filter on."""

import json

import pytest

from app.agent.choice import how_many_places, rating_said
from tests.data import DISHES, RESTAURANTS
from tests.test_full_list import options_in
from tests.test_genie import genie  # noqa: F401

GREEN = next(r for r in RESTAURANTS.values() if r["name"] == "Green Cafe 103")
MENU = [("get_menu", {"restaurant_id": GREEN["id"]})]
LOOK = [("search_restaurants", {})]


@pytest.fixture
def chat(client, genie, new_user):  # noqa: F811
    def talk(filters, text, *script, user=None):
        user = user or new_user(city="Bengaluru")
        real = client.post
        client.post = lambda url, **more: real(url, **(more | {"json": more["json"] | {"filters": filters}} if url.endswith("/chat") else more))
        try:
            return genie(user, text, *script), user
        finally:
            client.post = real
    return talk


@pytest.mark.parametrize("script", [(LOOK, "Here!"), (MENU, "Here!")])
@pytest.mark.parametrize(("filters", "fits"), [
    ({"min_rating": 4.5}, lambda o: o["rating"] >= 4.5), ({"max_price": 150}, lambda o: o["price"] <= 150),
    ({"min_rating": 4, "max_price": 200}, lambda o: o["rating"] >= 4 and o["price"] <= 200),
])
def test_a_filter_counts_in_the_chat(chat, script, filters, fits):
    turn, user = chat(filters, "show me 25 dishes from green cafe", *script)
    assert options_in(turn) and all(fits(o) for o in options_in(turn))


def test_restaurant_rating(chat):
    turn, _ = chat({"min_restaurant_rating": 4.5}, "show me 25 dishes", LOOK, "Here!")
    assert all(o["restaurant_rating"] >= 4.5 for o in options_in(turn))


@pytest.mark.parametrize("script", [(LOOK, "Here!"), (MENU, "Here!")])
@pytest.mark.parametrize(("order", "key"), [("price", "price"), ("eta", "eta_minutes"), ("rating", "rating")])
def test_the_order(chat, script, order, key):
    turn, _ = chat({"sort_by": order}, "show me 25 dishes from green cafe", *script)
    values = [o[key] for o in options_in(turn)]
    assert values == sorted(values, reverse=order == "rating")


@pytest.mark.parametrize("script", [(LOOK, "Here!"), (MENU, "Here!")])
def test_cheap_and_expensive(chat, script):
    cheap, _ = chat({"price_level": "cheap"}, "show me 25 dishes from green cafe", *script)
    dear, _ = chat({"price_level": "expensive"}, "show me 25 dishes from green cafe", *script)
    assert max(o["price"] for o in options_in(cheap)) <= min(o["price"] for o in options_in(dear))


def test_the_message_wins_over_the_order_and_the_level(chat):
    turn, _ = chat({"sort_by": "rating", "price_level": "expensive"}, "cheapest dishes, show 25", [("search_restaurants", {"sort_by": "price", "price_level": "cheap"})], "Here!")
    prices = [o["price"] for o in options_in(turn)]
    assert prices == sorted(prices) and prices[0] < 150


def test_all_dishes_and_show_more_are_filtered_too(chat):
    count = sum(d["rating"] >= 4.5 and RESTAURANTS[d["restaurant_id"]]["city"] == "Bengaluru" and RESTAURANTS[d["restaurant_id"]]["is_open"] for d in DISHES)
    turn, user = chat({"min_rating": 4.5}, "show me all dishes")
    assert f"There are {count} dishes" in turn.text
    everything, _ = chat({"min_rating": 4.5}, "yes", user=user)
    assert len(options_in(everything)) == count
    turn, user = chat({}, "show me dishes", LOOK, "Here!")
    more, _ = chat({"min_rating": 4.5}, "show more", user=user)
    assert all(o["rating"] >= 4.5 for o in options_in(more))


def test_the_ai_is_told_and_without_filters_nothing_changes(chat, genie):  # noqa: F811
    chat({"min_rating": 4.5}, "show me dishes", LOOK, "Here!")
    assert "min_rating" in genie.requests[0].messages[-1]["content"]
    plain, _ = chat({}, "show me 25 dishes", LOOK, "Here!")
    assert "Filters" not in genie.requests[-1].messages[-1]["content"] and len({o["restaurant_name"] for o in options_in(plain)}) > 10
    assert "filters" not in json.dumps(plain.events)


@pytest.mark.parametrize(("text", "said"), [
    ("show dishes from green cafe with rating 4.5", {"min_rating": 4.5}), ("4.5+ rated dishes", {"min_rating": 4.5}), ("4 star dishes", {"min_rating": 4}),
    ("restaurants rated 4 or more", {"min_restaurant_rating": 4}), ("dishes under 300", {}), ("rating below 4", {}), ("order 4 dosas", {}), ("good rating", {}),
    ("dosa for 4 people", {}), ("under 45 min", {}), ("a 5 star dinner", {}),
])
def test_a_rating_in_the_message(text, said):
    assert rating_said(text) == said


def test_a_rating_in_the_message_counts_in_a_menu(chat):
    turn, _ = chat({}, "show 25 dishes from green cafe with 4.5 rating", MENU, "Here!")
    assert all(o["rating"] >= 4.5 for o in options_in(turn))


@pytest.mark.parametrize(("text", "count"), [("show me 25 dishes from green cafe", None), ("all dishes from green cafe", None), ("find all 25 restaurant near me", 25), ("top 10 cafes", 10), ("all the open restaurants", 1000)])
def test_a_cafe_in_the_name_is_not_a_wish_for_cafes(text, count):
    assert how_many_places(text) == count
