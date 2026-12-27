"""The small things that the customer met in the chat, the lists and Browse."""

import httpx
import openai
import pytest

from app.agent import arguments, llm, which
from tests.data import DISHES, RESTAURANTS
from tests.test_full_list import options_in
from tests.test_genie import genie  # noqa: F401

DISH = {d["id"]: d for d in DISHES}
SOY = {d["id"] for d in DISHES if "soy" in d["allergens"]}


@pytest.mark.parametrize(("text", "foods"), [
    ("remove peanuts", {"peanut"}), ("please remove the peanuts from it", {"peanut"}), ("hold the eggs", {"egg"}), ("remove egg biryani", set()), ("remove peanuts, I'm allergic", set()),
    ("remove the dosa", set()), ("remove my peanut allergy", set()),
])
def test_remove_peanuts_is_a_wish(text, foods):
    assert arguments.taken_out(text) == foods


def test_remove_peanuts_is_not_saved_as_an_allergy(genie, new_user):  # noqa: F811
    user = new_user(city="Bengaluru")
    turn = genie(user, "remove peanuts", [("search_restaurants", {"people": [{"who": "me", "allergies": ["peanut"]}]})], "Here!")
    assert not any("peanut" in DISH[o["dish_id"]]["allergens"] for o in options_in(turn))
    assert "Saved" not in turn.text
    genie.requests.clear()
    genie(user, "a dosa please", "Sure.", chat_id="new")
    assert "Allergies: none" in str(genie.requests[0].messages) or "peanut" not in str(genie.requests[0].messages)


@pytest.mark.parametrize(("reason", "words"), [("GenerateRequestsPerDayPerProjectPerModel-FreeTier", "until tomorrow"), ("GenerateRequestsPerMinutePerProject", "in a minute")])
def test_the_daily_limit_has_its_own_words(client, new_user, monkeypatch, reason, words):
    async def full(*args, **kwargs):
        raise openai.RateLimitError(reason, response=httpx.Response(429, request=httpx.Request("POST", "http://x")), body=reason)
        yield

    async def nothing(*args, **kwargs):
        return None

    monkeypatch.setattr(llm, "stream", full)
    monkeypatch.setattr(llm, "fill_in", nothing)
    assert words in client.post("/api/chat", json={"message": "biryani"}, headers=new_user().headers).text


def test_show_more_comes_in_pages(genie, new_user):  # noqa: F811
    user = new_user(city="Bengaluru")
    seen = options_in(genie(user, "north indian dishes", [("search_restaurants", {"cuisine": "North Indian"})], "Here!"))
    for left in (95, 70, 45, 20):
        turn = genie(user, "show more")
        assert len(options_in(turn)) == 25 and f"**{left}** more" in turn.text
        seen += options_in(turn)
    last = genie(user, "show more")
    seen += options_in(last)
    assert "everything else" in last.text and len(seen) == len({o["dish_id"] for o in seen}) == 125


def test_a_blocked_dish_is_said_when_the_old_cart_is_shown(genie, new_user):  # noqa: F811
    user = new_user(city="Bengaluru", allergens=["soy"])
    place = {d["restaurant_id"]: RESTAURANTS[d["restaurant_id"]] for d in DISHES}
    here = [d for d in DISHES if place[d["restaurant_id"]]["city"] == "Bengaluru" and place[d["restaurant_id"]]["is_open"]]
    bad, good = next((b, g) for b in here if b["id"] in SOY for g in here if "soy" not in g["allergens"])
    user("add_to_cart", dish_id=good["id"])
    genie(user, f"add {bad['name']}", [("get_menu", {"restaurant_id": bad["restaurant_id"]})], "It has soy, sorry.")
    turn = genie(user, "no worries lets order it", [("preview_order", {})], "Here is your order.")
    assert f"**{bad['name'].split(' (')[0]}** is not in this order" in turn.text and "soy" in turn.text


def test_two_dishes_in_one_message(genie, new_user):  # noqa: F811
    """One is asked about, and the other isn't forgotten."""
    user = new_user(city="Bengaluru")
    listed = options_in(genie(user, "show me masala dosa", [("search_restaurants", {"query": "masala dosa"})], "Here!"))
    first = next(o for o in listed if o["name"].startswith("Masala Dosa"))
    turn = genie(user, "order a masala dosa and a lemon rice", [("search_restaurants", {"query": "south indian"})], [("add_to_cart", {"dish_id": first["dish_id"]})])
    assert "Masala Dosa" in turn.text and all(o["name"].startswith("Masala Dosa") for o in options_in(turn))
    turn = genie(user, "number 1")
    assert "preview" in turn.types and "You also asked for **Lemon Rice**" in turn.text


def test_named_in():
    names = ["Masala Dosa (Large)", "Mysore Masala Dosa", "Lemon Rice"]
    assert which.named_in("a mysore masala dosa and 2 lemon rice", names) == ["lemon rice", "mysore masala dosa"]


def test_browse_can_show_every_dish(client, new_user):
    user = new_user(city="Bengaluru")
    def count(**extra):
        found = client.get("/api/restaurants", params={"limit": 20, **extra}, headers=user.headers).json()
        return sum(len(p["dishes"]) for p in found["restaurants"]), found["dishes_found"]
    some, total = count()
    assert some < total and count(every_dish=True) == (total, total)
