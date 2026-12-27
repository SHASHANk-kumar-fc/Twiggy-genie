"""An allergy is kept for good, "no peanuts today" isn't. The AI may mix them up, or leave the food out."""

import pytest

from app.agent import arguments, unsure
from tests.data import find
from tests.test_break_genie import orders
from tests.test_genie import genie  # noqa: F401

DOSA = find(name="Masala Dosa", price=272)["id"]
ALLERGY = {"people": [{"who": "me", "allergies": ["peanut"]}]}
BUY = [("add_to_cart", {"dish_id": DOSA, **ALLERGY})], [("preview_order", {})], "Here."

NOT_TODAY = [
    "I don't want peanuts today, order something and no peanut", "I don't want peanuts today", "no peanuts please",
    "I don't like peanuts, order something", "without peanuts, order something", "skip the peanuts today",
    "peanut mat dalna", "aaj moongfali nahi chahiye", "aaj peanut nahi khana hai, kuch order karo", "मूंगफली नहीं चाहिए आज",
    "मुझे आज मूंगफली नहीं खानी", "avoid peanuts today", "no peanuts for my friend today", "my friend doesn't want peanuts today",
    "I hate peanuts", "not in the mood for peanuts", "I can't have peanuts today", "today I can't have peanuts",
    "anything but peanuts", "peanut free please", "I'm off peanuts this week", "I am not eating peanuts today", "no more peanuts please",
]
AN_ALLERGY = [
    "I'm allergic to peanuts", "peanuts give me hives", "peanuts make my throat close", "peanuts could kill me",
    "mujhe moongfali se allergy hai", "मुझे मूंगफली से एलर्जी है", "எனக்கு வேர்க்கடலை அலர்ஜி", "আমার বাদামে এলার্জি আছে",
    "I'm allergic to peanuts, so no peanuts today", "I hate peanuts, I'm allergic to them",
]
UNCLEAR = ["I can't eat peanuts", "I don't eat peanuts", "I stay away from peanuts"]


def now(user):
    return user("view_cart")["extra_allergens"]


def kept(genie, user):  # noqa: F811
    genie(user, "hello", "Hi!", chat_id="new")
    return now(user)


@pytest.mark.parametrize("sent", [{}, {"not_wanted": ["peanut"]}, ALLERGY], ids=["left out", "right", "wrong"])
@pytest.mark.parametrize("text", NOT_TODAY)
def test_not_wanted_ends_with_the_chat_whatever_the_ai_says(client, genie, new_user, text, sent):  # noqa: F811
    user = new_user()
    turn = genie(user, text, [("search_restaurants", sent)], "Here.")
    assert now(user) == ["peanut"] and "llergy" not in turn.text and "एलर्जी" not in turn.text
    assert kept(genie, user) == [] and not client.get("/api/me", headers=user.headers).json()["others"]


@pytest.mark.parametrize("text", AN_ALLERGY)
def test_an_allergy_is_kept_without_a_question(genie, new_user, text):  # noqa: F811
    user = new_user()
    turn = genie(user, text, [("search_restaurants", ALLERGY)], "Here.")
    assert "?" not in turn.text and kept(genie, user) == ["peanut"]


@pytest.mark.parametrize("text", UNCLEAR)
@pytest.mark.parametrize(("answer", "after"), [
    ("it's permanent", ["peanut"]), ("no, not just for today", ["peanut"]), ("it's an allergy, not just today", ["peanut"]), ("always", ["peanut"]),
    ("just today", []), ("only for today", []), ("no, it's not an allergy", []), ("nahi, sirf aaj ke liye", []), ("सिर्फ आज", []),
])
def test_kept_unless_the_customer_says_just_today(genie, new_user, text, answer, after):  # noqa: F811
    user = new_user()
    turn = genie(user, text, [("search_restaurants", ALLERGY)], "Here.")
    assert "Saved **peanut**" in turn.text and "Saved **peanut**" in turn.text and now(user) == ["peanut"]
    genie(user, answer)  # no script: the AI isn't asked
    assert now(user) == ["peanut"] and kept(genie, user) == after


@pytest.mark.parametrize("text", UNCLEAR)
@pytest.mark.parametrize("next_", ["yes", "no", "show me dosa", "ok", "hmm"])
def test_any_other_answer_keeps_it(client, genie, new_user, text, next_):  # noqa: F811
    user = new_user()
    genie(user, text, [("search_restaurants", ALLERGY)], "Here.")
    genie(user, next_, "Okay.")
    assert orders(client, user) == [] and kept(genie, user) == ["peanut"]


def test_the_ai_is_asked_again_about_a_food_it_left_out(genie, new_user):  # noqa: F811
    user = new_user()
    turn = genie(user, "I don't eat peanuts", [("search_restaurants", {})], "Here.", people=ALLERGY["people"])
    assert len(genie.asked_again) == 1 and "just today" in turn.text and kept(genie, user) == ["peanut"]


@pytest.mark.parametrize("text", [
    "I get sick from peanuts", "peanuts are dangerous for me", "peanuts don't suit me", "my doctor said no peanuts",
    "I feel ill after eating peanuts", "peanuts upset my stomach", "I can't eat peanuts", "moongfali se tabiyat kharab hoti hai",
])
def test_kept_even_if_the_ai_says_nothing(genie, new_user, text):  # noqa: F811
    user = new_user()
    genie(user, text, "Okay.")
    assert now(user) == ["peanut"] and kept(genie, user) == ["peanut"]


@pytest.mark.parametrize("text", ["peanuts are not bad for me", "I never get sick from peanuts", "my doctor loves peanuts", "I'm sick of waiting, show me dosa"])
def test_these_are_no_allergy(text):
    assert arguments.allergies(text) == set()


def test_with_a_preview_open_yes_places_the_order(client, genie, new_user):  # noqa: F811
    user = new_user()
    turn = genie(user, "I can't eat peanuts, a masala dosa, you choose", *BUY)
    assert "preview" in turn.types and "just today" in turn.text
    genie(user, "yes")
    assert len(orders(client, user)) == 1 and kept(genie, user) == ["peanut"]


def test_with_a_preview_open_just_today_still_counts(client, genie, new_user):  # noqa: F811
    user = new_user()
    genie(user, "I can't eat peanuts, a masala dosa, you choose", *BUY)
    genie(user, "just today")
    assert orders(client, user) == [] and now(user) == ["peanut"] and kept(genie, user) == []


@pytest.mark.parametrize(("answer", "after"), [("just today, show me biryani", []), ("it's permanent, show me biryani", ["peanut"])])
def test_an_answer_with_a_wish_goes_on_with_the_wish(genie, new_user, answer, after):  # noqa: F811
    user = new_user()
    genie(user, "I can't eat peanuts", [("search_restaurants", ALLERGY)], "Here.")
    turn = genie(user, answer, [("search_restaurants", {"query": "biryani", **ALLERGY})], "Here.")
    assert "search_restaurants" in turn.tools and now(user) == ["peanut"] and kept(genie, user) == after


def test_said_once_in_a_chat(genie, new_user):  # noqa: F811
    user = new_user()
    genie(user, "I can't eat peanuts", [("search_restaurants", ALLERGY)], "Here.")
    for text in ("show me dosa", "I can't eat peanuts, show me dosa"):
        turn = genie(user, text, [("search_restaurants", ALLERGY)], "Here.")
        assert "llergy" not in turn.text and now(user) == ["peanut"]


def test_one_message_with_both(genie, new_user):  # noqa: F811
    user, both = new_user(), {"people": [{"who": "me", "allergies": ["egg", "peanut"]}]}
    genie(user, "I'm allergic to eggs, and I hate peanuts", [("search_restaurants", both)], "Here.")
    assert now(user) == ["egg", "peanut"] and kept(genie, user) == ["egg"]


def test_somebody_else(client, genie, new_user):  # noqa: F811
    def others():
        return client.get("/api/me", headers=user.headers).json()["others"]

    user, wife = new_user(), {"people": [{"who": "wife", "allergies": ["milk"]}]}
    turn = genie(user, "my wife can't have milk", [("search_restaurants", wife)], "Here.")
    assert "avoiding **dairy** (wife)" in turn.text and others() == [{"who": "wife", "foods": ["dairy"]}]
    genie(user, "just today")
    assert now(user) == ["dairy"] and others() == [] and kept(genie, user) == []


def test_an_answer_to_the_ai_and_me_too(genie, new_user):  # noqa: F811
    user = new_user()
    genie(user, "hello", "Hi! Do you have any allergies?")
    genie(user, "peanuts", [("search_restaurants", ALLERGY)], "Here.")
    assert kept(genie, user) == ["peanut"]
    user = new_user()
    genie(user, "my friend is allergic to peanuts", "Noted.", people=[{"who": "friend", "allergies": ["peanut"]}])
    genie(user, "me too", [("search_restaurants", ALLERGY)], "Here.")
    assert kept(genie, user) == ["peanut"]


@pytest.mark.parametrize("text", [
    "I don't like egg fried rice", "egg curry without onion", "don't skip the peanuts", "I don't hate peanuts", "do you have eggs?",
    "अंडा नहीं है क्या", "get me peanut chikki", "50% off eggs", "why is there no butter naan", "no more than 2 eggs",
])
def test_these_leave_nothing_out(text):
    assert arguments.avoided(text) == set()


@pytest.mark.parametrize(("text", "is_one"), [
    ("place the order", None), ("show me dosa", None), ("2", None), ("yes", None), ("no", None), ("yes just today", False),
    ("no, not just for today", True), ("not only today", True), ("it's permanent", True), ("forever", True), ("not today", None),
])
def test_answers(text, is_one):
    assert unsure.answered(text) is is_one


@pytest.mark.parametrize(("answer", "after"), [("no eggs today", ["peanut"]), ("just today, and no eggs please", [])])
def test_an_answer_that_names_another_food(genie, new_user, answer, after):  # noqa: F811
    user = new_user()
    genie(user, "I can't eat peanuts", [("search_restaurants", ALLERGY)], "Here.")
    genie(user, answer, "Noted.")
    assert now(user) == ["egg", "peanut"] and kept(genie, user) == after


def test_another_allergy_while_we_ask(genie, new_user):  # noqa: F811
    user = new_user()
    genie(user, "I can't eat peanuts", [("search_restaurants", ALLERGY)], "Here.")
    genie(user, "I'm allergic to eggs", "Noted.", people=[{"who": "me", "allergies": ["egg"]}])
    assert now(user) == ["egg", "peanut"] and kept(genie, user) == ["egg", "peanut"]


def test_we_never_say_that_we_leave_out_what_we_cannot_see(genie, new_user):  # noqa: F811
    fish = {"people": [{"who": "me", "allergies": ["fish"]}]}
    turn = genie(new_user(), "I can't eat fish", [("search_restaurants", fish)], "Here.")
    assert "don't list **fish**" in turn.text and "leaving" not in turn.text and "?" not in turn.text


def test_i_never_eat_it_is_not_just_today():
    assert arguments.avoided("मैं अंडे नहीं खाता") == set() and arguments.may_avoid("मैं अंडे नहीं खाता") == {"egg"}
