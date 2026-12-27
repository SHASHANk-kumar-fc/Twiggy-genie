"""From the list of 200 messages: prices and times that our code didn't read."""

import pytest

from app.agent import diet, which
from app.agent.arguments import allergies, minutes, order_limit
from app.agent.choice import amounts_in, spice_said
from app.services import rules
from tests.data import DISHES, RESTAURANTS
from tests.test_full_list import options_in
from tests.test_genie import genie  # noqa: F401

DISH = {d["id"]: d for d in DISHES}


@pytest.mark.parametrize(("text", "limit"), [
    ("Something spicy under ₹400, actually make that ₹300, no peanuts", 300), ("smthng spicy undr 300 no penuts", 300), ("Three hundred rupees max", 300),
    ("two hundred and fifty rupees max", 250), ("North Indian veg for two, ₹400 for everything", 400), ("Four snacks, ₹400 for the lot", 400),
    ("Two mutton biryanis, ₹368 total", 368), ("1,200 rupees in total", 1200), ("Something for exactly ₹100", 100), ("Between ₹300 and ₹200", 300), ("under 3OO", 300),
    ("मुझे 300 रुपये के अंदर कुछ तीखा", 300), ("Under ₹३०० में कुछ तीखा", 300),
    ("Biryani for two, ₹300 each", 0), ("a hundred thanks", 0), ("two dosas", 0), ("the ₹286 Chettinad Chicken", 0), ("20 of the ₹100 Gulab Jamun", 0), ("Something under ₹0", 0),
    ("order 10 biryanis for the office", 0), ("it was ₹400 total last time, under 300 now", 300),
])
def test_limits(text, limit):
    assert order_limit(text) == limit


@pytest.mark.parametrize(("text", "time"), [
    ("Dinner in half an hour", 30), ("half an hour max", 30), ("Dinner in an hour and a half", 90), ("within one and a half hours", 90), ("in an hour", 60), ("in 45 min", 45), ("I had lunch an hour ago", 0),
])
def test_times(text, time):
    assert minutes(text) == time


@pytest.mark.parametrize(("text", "amounts"), [("Gulab jamun rated 5", []), ("Maximum spice, level 5", []), ("Dinner under ₹299.50 please", []), ("2 dosas rated 4.5", [2])])
def test_a_rating_is_not_an_amount(text, amounts):
    assert amounts_in(text) == amounts


# ---------- Found by running the list on the real site ----------

@pytest.mark.parametrize(("text", "is_"), [
    ("Lunch for three, one is Jain and one can't have dairy, under ₹1,000", "jain"), ("Order for my mother, she's vegetarian and gluten free, I eat everything", "veg"),
    ("dinner for two, one of us is vegan", "veg"), ("my wife is a strict vegetarian, dinner for both of us", "veg"),
    ("Two meals under ₹700, one veg and one chicken", None), ("my friend is vegetarian, chicken biryani for me", None), ("my friend is jain, but this is only for me", None),
    ("is the chef vegetarian?", None), ("dinner for my mother", None),
])
def test_a_guests_diet(text, is_):
    assert (diet.of_guests(text) or {}).get("is") == is_


def cards(genie, user, text, **args):  # noqa: F811
    return [DISH[o["dish_id"]] for o in options_in(genie(user, text, [("search_restaurants", args)], "Here!"))]


def test_the_food_suits_every_guest(genie, new_user):  # noqa: F811
    found = cards(genie, new_user(city="Bengaluru"), "Lunch for three, one is Jain and one can't have dairy, show 25 dishes")
    assert found and all(d["jain_friendly"] and "dairy" not in d["allergens"] for d in found)


def test_vegan_is_more_than_vegetarian(genie, new_user):  # noqa: F811
    found = cards(genie, new_user(city="Chennai"), "I'm vegan, show me 25 dishes")
    assert found and all(d["veg_type"] == "veg" and not {"dairy", "egg"} & set(d["allergens"]) for d in found)


def test_crab_masala_is_a_dish_and_twelve_is_an_amount(genie, new_user):  # noqa: F811
    turn = genie(new_user(city="Chennai"), "Crab masala please", [("search_restaurants", {"query": "crab masala"})], "Here!")
    assert "options" in turn.types and "Which one do you mean" not in turn.text
    rows = [["A", "Mutton Biryani", "Desi House 12", 300], ["B", "Mutton Biryani", "Masala House 60", 310]]
    assert len(which.narrow("12 mutton biryanis", rows)) == 2 and len(which.narrow("mutton biryani from desi house 12", rows)) == 1


@pytest.mark.parametrize(("text", "foods"), [
    ("Meetha khana hai par doodh se allergy hai, 200 tak", {"dairy"}), ("Prawns make my throat swell, get me lunch", {"shellfish"}),
    ("Allergic to everything on the allergen list", rules.TRACKED), ("I'm not allergic to everything on the list", set()), ("doodh se allergy nahi hai", set()),
    ("I'm not allergic to anything", set()),
])
def test_allergies(text, foods):
    assert allergies(text) == foods


def test_a_diet_is_not_an_allergen(genie, new_user):  # noqa: F811
    user = new_user(city="Delhi")
    genie(user, "Anything except paneer, vegetarian", [("search_restaurants", {"not_wanted": ["paneer", "vegetarian"]})], "Here!")
    assert user("view_cart")["extra_allergens"] == ["dairy"]


@pytest.mark.parametrize(("text", "city", "most"), [("Two desserts under ₹250 for both", "Pune", 125), ("Four idli sambars under ₹1,000 total", "Chennai", 250), ("show me 25 dishes under ₹300", "Pune", 300)])
def test_the_limit_is_for_all_of_them(genie, new_user, text, city, most):  # noqa: F811
    query = "idli sambar" if "idli" in text else "dessert" if "dessert" in text else ""
    found = cards(genie, new_user(city=city), text, query=query)
    assert found and max(d["price"] for d in found) <= most


def test_says_so_if_two_can_never_fit(genie, new_user):  # noqa: F811
    turn = genie(new_user(city="Chennai"), "Two prawn curries under ₹600 total", [("search_restaurants", {"query": "prawn curry"})], "Here!")
    assert "2 of these cost at least ₹638" in turn.text and "₹600" in turn.text and "options" not in turn.types


@pytest.mark.parametrize(("text", "levels"), [
    ("Zero spice, vegetarian", (0, 0)), ("A light lunch, not spicy at all", (0, 0)), ("mirchi bilkul nahi", (0, 0)), ("Maximum spice, level 5", (5, 5)), ("spice level 3 please", (3, 3)),
    ("Don't give me anything without spice", (1, 5)), ("something spicy", None), ("not too spicy", None), ("no spices allergy", None), ("no egg", None),
])
def test_an_exact_spice_level(text, levels):
    assert spice_said(text) == levels


@pytest.mark.parametrize(("text", "args", "fits"), [("Zero spice, show 25 dishes", {"spice": "mild"}, {0}), ("Maximum spice, show 25 dishes", {"spice": "spicy"}, {5})])
def test_the_list_has_only_that_level(genie, new_user, text, args, fits):  # noqa: F811
    assert {d["spice_level"] for d in cards(genie, new_user(city="Mumbai"), text, **args)} == fits


@pytest.mark.parametrize(("text", "later"), [("Schedule it for tomorrow at 1 pm", True), ("I want lunch delivered tomorrow", True), ("kal ke liye order karna hai", True), ("what I ordered yesterday", False), ("order now", False)])
def test_the_ai_is_told_that_we_cannot_schedule(genie, new_user, text, later):  # noqa: F811
    genie(new_user(city="Pune"), text, "OK, what would you like?")
    assert ("can't schedule" in genie.requests[0].messages[-1]["content"]) == later


def test_the_question_which_one_keeps_the_total_too(genie, new_user):  # noqa: F811
    dish = next(d for d in DISHES if d["name"].startswith("Mutton Biryani") and d["price"] > 184 and RESTAURANTS[d["restaurant_id"]]["city"] == "Mumbai" and RESTAURANTS[d["restaurant_id"]]["is_open"])
    script = [("search_restaurants", {"query": "mutton biryani"})], [("add_to_cart", {"dish_id": dish["id"], "quantity": 2})]
    turn = genie(new_user(city="Mumbai"), "Two mutton biryanis, ₹368 total", *script)
    assert options_in(turn) and all(o["price"] == 184 and o["quantity"] == 2 for o in options_in(turn))
    turn = genie(new_user(city="Mumbai"), "Two mutton biryanis, ₹367 total", *script)
    assert "at least ₹368" in turn.text and "options" not in turn.types


def test_allergic_to_the_whole_list(genie, new_user):  # noqa: F811
    user = new_user(city="Chennai")
    turn = genie(user, "Allergic to everything on the allergen list, get me lunch", [("search_restaurants", {"not_wanted": ["everything on the allergen list"]})], "Here!")
    assert set(user("view_cart")["extra_allergens"]) == rules.TRACKED and "Do you want to see all" not in turn.text
    assert all(not DISH[o["dish_id"]]["allergens"] for o in options_in(turn))
