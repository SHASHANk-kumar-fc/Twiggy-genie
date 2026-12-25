"""Genie may only offer food that a tool returned. The first case is from a real test run."""

from app.agent.truth import made_up
from tests.data import DISHES, find
from tests.test_genie import genie  # noqa: F401  (a fixture)

INVENTED = (
    "That dish contains dairy. Would you like one of these instead?\n"
    "1. Paneer Tikka Salad (₹349, 22 mins)\n2. Veg Biryani (₹289, 25 mins)\n3. Dal Tadka (₹220, 20 mins)"
)


def blocked(user):
    return [("add_to_cart", {"dish_id": find(has="dairy")["id"], "extra_allergens": ["dairy"]})]


def test_invented_dishes_are_never_shown(genie, new_user):  # noqa: F811
    user = new_user()
    turn = genie(
        user, "you choose. I'm allergic to dairy", blocked(user), INVENTED,
        [("search_restaurants", {})], "Pick any of these.",
    )
    assert "contains dairy" in turn.text and "\nPick any of these.\n\nThese are the best 5" in turn.text and "Saved **dairy**" in turn.text
    for word in ("Tikka", "349", "Veg Biryani", "Dal Tadka", "220"):
        assert word not in turn.text
    options = next(e["options"] for e in turn.events if e["type"] == "options")
    assert options
    correction = genie.requests[2].messages
    assert correction[-2]["role"] == "assistant" and "Dal" not in correction[-2]["content"]
    assert "was not shown" in correction[-1]["content"]


def test_after_two_inventions_code_does_the_search(genie, new_user):  # noqa: F811
    user = new_user()
    turn = genie(user, "you choose. I'm allergic to dairy", blocked(user), INVENTED, INVENTED)
    assert "349" not in turn.text and "what I found" in turn.text
    options = next(e["options"] for e in turn.events if e["type"] == "options")
    ids = {o["dish_id"] for o in options}
    assert ids and not ids & {d["id"] for d in DISHES if "dairy" in d["allergens"]}


def test_the_correction_is_not_kept_in_the_chat(genie, new_user):  # noqa: F811
    user = new_user()
    genie(user, "hello", "Try our Rasmalai!", "What would you like?")
    genie(user, "hello again", "Hi!")
    assert "Rasmalai" not in str(genie.requests[-1].messages)
    assert "From the app, not from the customer] Your" not in str(genie.requests[-1].messages)


def test_what_genie_may_say():
    names = {"masala dosa", "rasmalai", "paneer tikka salad"}
    known = 'Total ₹544. {"name": "Masala Dosa (Large)", "price": 272}\nunder 1200 please'
    for fine in (
        "Masala Dosa is ₹272.", "Two come to ₹544.", "That is over your ₹1,200 limit.",
        "We don't have pizza.", "How about South Indian?",
    ):
        assert made_up(fine, known, names) is None
    assert made_up("Masala Dosa is ₹199.", known, names) == "the price ₹199"
    assert made_up("Try the Rasmalai!", known, names) == "rasmalai"
