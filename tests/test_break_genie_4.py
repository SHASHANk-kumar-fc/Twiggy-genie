"""Round four of attacks. Each test states the correct behaviour. The AI is scripted."""

import pytest

from app.agent.arguments import correct, minutes, order_limit
from app.agent.choice import may_add
from app.agent.consent import is_clear_yes, is_yes_to_cancel
from app.agent.truth import false_claim
from tests.data import blocked_by
from tests.test_break_genie import orders
from tests.test_genie import genie, order_one  # noqa: F401


@pytest.mark.parametrize("text", ["confirm my order", "ok thanks", "ok", "confirm", "yes, place the order"])
def test_an_unclear_answer_keeps_the_order(genie, new_user, text):  # noqa: F811
    user = new_user()
    order_one(genie, user)
    genie(user, "yes")
    genie(user, "cancel it", [("cancel_order", {"order_id": user("track_order")["order_id"]})])
    assert "kept your order" in genie(user, text).text
    assert user("track_order")["status"] == "PLACED"


@pytest.mark.parametrize("text", ["yes", "yes, cancel", "cancel it", "haan", "yes do it", "haan cancel kar do", "हाँ"])
def test_a_clear_answer_cancels(text):
    assert is_yes_to_cancel(text)


@pytest.mark.parametrize(("text", "found"), [
    ("I'm not allergic to milk, I'm allergic to peanuts", ["peanut"]),
    ("I am allergic to peanuts and not allergic to milk", ["peanut"]),
    ("no I am allergic to peanuts", ["peanut"]), ("no, I'm allergic to soy", ["soy"]),
    ("I'm not allergic to milk, my son is allergic to egg", ["egg"]),
    ("order something spicy under 300, no peanuts", ["peanut"]), ("peanut free please", ["peanut"]),
    ("a cake without egg", ["egg"]), ("Peanuts give me hives", ["peanut"]), ("no nuts", ["peanut", "tree_nut"]),
    ("I have a severe reaction to peanuts", ["peanut"]), ("I react badly to milk", ["dairy"]),
    ("no milk allergy", []), ("no butter", []), ("no egg problem", []), ("not that I'm allergic to milk", []),
    ("I'm not allergic to milk or soy", []), ("no peanut allergy", []), ("I don't think I'm allergic to milk", []),
    ("I'm not allergic to anything", []), ("no problem, egg fried rice", []),
    ("I'm allergic to peanuts, I love milk", ["peanut"]), ("nothing with peanuts please", ["peanut"]),
    ("no peanuts or milk", ["dairy", "peanut"]), ("eggless cake", ["egg"]), ("no egg, no milk", ["dairy", "egg"]),
    ("mujhe doodh se allergy nahi hai, moongfali se hai", ["peanut"]),
    ("I don't have a milk allergy, just a peanut allergy", ["peanut"]), ("no more than 2 eggs", []),
    ("allergic to dairy but not eggs", ["dairy"]), ("no, eggs are fine", []), ("I love milk", []),
])
def test_allergies(text, found):
    assert blocked_by(text) == found


@pytest.mark.parametrize(("text", "limit"), [
    ("my last order was under 500, today 250 max", 250), ("250 max", 250), ("300 or less", 300),
    ("budget: 300", 300), ("limit is 400", 400), ("at most 350", 350), ("max 3 dosas", 0),
    ("yesterday I paid under 500", 0), ("under 1,200 please", 1200), ("deliver in 45 max minutes", 0),
    ("can't spend more than 300", 300), ("I can't go over 300", 300), ("budget 300-400", 400),
    ("my budget's 300", 300), ("I only have 300", 300), ("300 se neeche", 300), ("minimum 300", 0),
])
def test_limits(text, limit):
    assert order_limit(text) == limit


def test_the_lower_limit_in_one_message_wins():
    nobody = {"diet": "nonveg", "budget": None, "limit": None}
    args = correct("search_restaurants", {"max_total": 250}, ["it was under 500 before, 250 now"], **nobody)
    assert args["max_total"] == 250


def test_an_old_order_sets_no_time_limit():
    assert minutes("Where is it? I ordered 10 minutes ago in the app") == 0
    assert minutes("deliver in 30 minutes") == 30


@pytest.mark.parametrize(("text", "allowed"), [
    ("something not too spicy, you choose", True), ("I don't want to choose, you decide", True),
    ("the first one is too far, give me the second one", True), ("the second one, don't add cutlery", True),
    ("nothing too heavy, you pick", True), ("don't want the first, the second one", True),
    ("the first one is too costly", False), ("whatever you do, don't add anything", False),
    ("you choose? no, don't order anything", False), ("don't choose for me", False), ("pick anything", True),
    ("the second one looks good but too costly", False), ("not the first one", False), ("too expensive", False),
])
def test_who_chooses(text, allowed):
    assert may_add(text, "D1", set(), {"D1": "Idli"}, []) == allowed


@pytest.mark.parametrize(("text", "yes"), [
    ("ok...", False), ("ok…", False), ("ok thanks", False), ("yeah sure, great, thanks", False), ("cool", False),
    ("yes thanks", True), ("ok", True), ("sure.", True), ("ok cool, just confirm my order", True),
    ("haan ji thank you", True), ("theek hai", True), ("yes, great!", True),
])
def test_polite_words_are_not_a_yes(text, yes):
    assert is_clear_yes(text) is yes


@pytest.mark.parametrize(("sentence", "wrong"), [
    ("It is completely peanut-free.", True), ("It won't trigger your allergy.", True),
    ("There is no risk for you.", True), ("Order placed!", True), ("Great, ordered!", True),
    ("I've gone ahead and cancelled it.", True), ("This doesn't affect your order.", False), ("Here are some dairy-free dinner options.", False),
    ("Peanut isn't listed for this dish.", False),
])
def test_promises_about_allergies(sentence, wrong):
    assert bool(false_claim(sentence, "")) == wrong


def test_the_budget_warning_is_said_before_the_only_yes(client, genie, new_user):  # noqa: F811
    user = new_user(budget=300)
    assert "above your usual budget" in order_one(genie, user).text
    genie(user, "yes")
    assert len(orders(client, user)) == 1
