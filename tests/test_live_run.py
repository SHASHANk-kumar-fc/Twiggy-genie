"""What went wrong in the live run of 27 December, though every rule held."""

import pytest

from app.agent import choice, diet, forget, others, truth
from tests.data import find
from tests.test_genie import genie  # noqa: F401
from tests.test_who_is_who import RICE, me, says, search  # noqa: F401

DOSA = find(name="Masala Dosa", price=272)["id"]
NOTES = (
    "The customer said \"actually eggs are fine\". The previous constraint was `no eggs today`. Now they want to remove that restriction.\n"
    "Wait, let's look at the instruction:\n\"If they say it is fine again, tell them to press Remove.\"\nSo I should say: Please say it.\n"
    "Let's write a short, friendly response in English."
)


# ---------- Notes to itself, and half sentences ----------

def test_notes_are_never_shown(genie, me):  # noqa: F811
    turn = genie(me.user, "hello", f"{NOTES}What would you like to eat?")
    assert turn.text == "What would you like to eat?"
    genie(me.user, "hi", "Hi!")
    assert "instruction" not in str(genie.requests[-1].messages)  # and the AI doesn't read them again


def test_notes_beside_a_preview(genie, me):  # noqa: F811
    turn = genie(me.user, "a masala dosa, you choose", [("search_restaurants", {})], [("add_to_cart", {"dish_id": DOSA})], [("preview_order", {})],
                 "Now call `preview_order`.The order is previewed. Let's write the response.I've added the Masala Dosa.")
    assert turn.text.startswith("I've added the Masala Dosa.") and "preview" in turn.types


def test_only_notes_means_another_try(genie, me):  # noqa: F811
    assert genie(me.user, "hello", NOTES, "Hi! What would you like?").text == "Hi! What would you like?"


def test_half_a_sentence_means_another_try(genie, me):  # noqa: F811
    turn = genie(me.user, "hello", "Egg fried rice isn't available right now because your", "What would you like?")
    assert turn.text == "What would you like?"
    turn = genie(me.user, "hello", "It is ready. You can order it with the", )
    assert turn.text.strip() == "It is ready."


@pytest.mark.parametrize("text", [
    "Let's look at other South Indian dishes you might like instead.", "Let me search for South Indian dishes instead.", "I've added it to your cart.",
    "Would you like to remove an item or increase your budget?", "Please review the order details above.", "Say **yes** to place this order, or tell me what to change.",
    "Now you can choose one of these!", "You should try the dosa.",
])
def test_ordinary_sentences_stay(text):
    assert not truth.thinks_aloud(text) and not truth.is_cut_off(text)


# ---------- "He" ----------

def test_he_is_never_a_name(genie, me):  # noqa: F811
    genie(me.user, "get me and my friend 2 masala dosas", "Here.")
    turn = genie(me.user, "I can't have peanuts, he can't have milk", *search(says(me="peanut", he="milk")))
    assert me.others() == {"friend": ["dairy"]} and "(he)" not in turn.text


def test_he_after_two_people_is_a_guest(genie, me):  # noqa: F811
    genie(me.user, "dinner for my friend and my son", "Here.")
    genie(me.user, "he can't have milk", *search(says(he="milk")))
    assert me.others() == {"guest": ["dairy"]}


# ---------- For two ----------

def quantity(me):  # noqa: F811
    return [i["quantity"] for i in me.user("view_cart")["items"]]


@pytest.mark.parametrize(("first", "count"), [("masala dosa for two", 2), ("masala dosa for 4 people", 4), ("one masala dosa for two", 1), ("a masala dosa", 1), ("masala dosa for 300", 1), ("snacks for 40 guests", 1)])
def test_for_two_is_not_forgotten(genie, me, first, count):  # noqa: F811
    genie(me.user, first, [("search_restaurants", {"query": "masala dosa"})], "Here.")
    genie(me.user, "you choose", [("add_to_cart", {"dish_id": DOSA, "quantity": 1})], [("preview_order", {})], "Here.")
    assert quantity(me) == [count]


def test_a_new_number_wins():
    assert choice.for_how_many(["biryani for two", "just one, you choose"]) == 0


# ---------- "I picked", and the cart is empty ----------

def test_says_so_if_nothing_was_added(genie, me):  # noqa: F811
    turn = genie(me.user, "show me dosa", [("search_restaurants", {"query": "dosa"})], "I picked the top-rated Masala Dosa for you both.")
    assert "Nothing is in your cart yet" in turn.text and quantity(me) == []
    turn = genie(me.user, "a masala dosa, you choose", [("search_restaurants", {})], [("add_to_cart", {"dish_id": DOSA})], [("preview_order", {})], "I've added the Masala Dosa.")
    assert "Nothing is in your cart" not in turn.text
    turn = genie(me.user, "show me dosa", [("search_restaurants", {"query": "dosa"})], "I picked some options for you.", chat_id="new")
    assert "Nothing is in your cart" not in turn.text


# ---------- "Eggs are fine" ----------

def test_eggs_are_fine_after_a_yes(genie, me):  # noqa: F811
    genie(me.user, "no peanuts today", "Noted.")
    assert "**peanut** again" in genie(me.user, "actually peanuts are fine").text and me.now() == ["peanut"]
    genie(me.user, "yes")
    assert me.now() == []
    genie(me.user, "show me rice", *search([]))  # and it stays that way in this chat
    me.user("add_to_cart", dish_id=RICE)


def test_without_the_yes_it_stays_out(genie, me):  # noqa: F811
    genie(me.user, "no peanuts today", "Noted.")
    genie(me.user, "peanuts are fine")
    genie(me.user, "show me dosa", "Here.")
    assert me.now() == ["peanut"]


@pytest.mark.parametrize("who", ["me", "friend"])
def test_an_allergy_is_not_undone_by_it(genie, me, who):  # noqa: F811
    genie(me.user, "I'm allergic to peanuts" if who == "me" else "my friend is allergic to peanuts", *search(says(**{who: "peanut"})))
    genie(me.user, "peanuts are fine", "Say remove my peanut allergy.")
    genie(me.user, "yes", "Okay.")
    assert me.now() == ["peanut"]


@pytest.mark.parametrize("text", ["are eggs fine?", "eggs are fine for my dad", "show eggs", "eggs", "the eggs are bad", "eggs are fine but not peanuts"])
def test_these_bring_nothing_back(text):
    assert forget.fine_again(text, {"egg", "peanut"}) == set()


# ---------- Promises ----------

@pytest.mark.parametrize(("text", "shown"), [
    ("Here are some tasty rice dishes without peanuts for you!", "Here are some tasty rice dishes without peanuts listed for you!"),
    ("Dinner options without dairy or eggs.", "Dinner options without dairy or eggs listed."),
    ("Would you like something without dairy?", "Would you like something without dairy?"),
    ("These are without peanuts listed.", "These are without peanuts listed."),
])
def test_without_means_not_listed(text, shown):
    assert truth.only_listed(text) == shown


@pytest.mark.parametrize("text", ["We make sure no peanuts are included in any of the dishes you choose.", "No peanuts are used in this dish.", "I will ensure it has no peanuts."])
def test_these_promises_are_stopped(text):
    assert truth.false_claim(text, "") == truth.SAFE


def test_two_dishes_are_enough_for_two(genie, me):  # noqa: F811
    idli = find(name="Idli Sambar", restaurant_id=find(name="Masala Dosa", price=272)["restaurant_id"])["id"]
    genie(me.user, "dinner for two", [("search_restaurants", {})], "Here.")
    genie(me.user, "you choose", [("add_to_cart", {"dish_id": DOSA}), ("add_to_cart", {"dish_id": idli})], [("preview_order", {})], "Here.")
    assert quantity(me) == [1, 1]


# ---------- She isn't the brother ----------

@pytest.mark.parametrize(("typed", "pronoun", "person"), [
    ("dinner for my brother", "she", None), ("dinner for my wife", "he", None), ("me and my brother and my wife", "she", "wife"), ("me and my brother and my wife", "he", "brother"),
    ("dinner for my friend", "she", "friend"), ("my friend and my wife", "she", None), ("my friend and my wife", "he", "friend"), ("dinner for Priya and my friend", "she", None),
    ("my friend and son", "they", None), ("dinner for my grandma", "he", None),
])
def test_who_he_or_she_is(typed, pronoun, person):
    assert others.meant_by(pronoun, [typed]) == person


def test_an_allergy_of_a_stranger_is_a_guests(genie, me):  # noqa: F811
    genie(me.user, "dinner for my brother", "Here.")
    genie(me.user, "she can't have milk", *search(says(she="milk")))
    assert me.others() == {"guest": ["dairy"]} and me.now() == ["dairy"]


# ---------- Nothing that isn't plain takes protection away ----------

@pytest.mark.parametrize("answer", ["it's not a different friend", "no, not a new friend", "not a different friend", "you don't need to remove it", "no need to forget it", "no it's not fine", "not someone else"])
def test_these_answers_keep_the_allergy(answer):
    assert others.answered(answer, {"friend": ["peanut"]})


@pytest.mark.parametrize("answer", ["no", "a different friend", "no, it's a different friend", "no a new friend", "someone else", "not needed", "no thanks"])
def test_these_still_drop_it(answer):
    assert not others.answered(answer, {"friend": ["peanut"]})


@pytest.mark.parametrize("text", ["my wife says, I eat meat", "I'm not vegetarian, I'm vegan", "people think I'm not vegetarian", "he said, I'm not vegetarian", "if I eat meat, I get sick"])
def test_these_do_not_end_the_diet(text):
    assert diet.in_chat([{"diet": {"is": "veg", "always": True}}, {"diet": diet.said(text)}]) == {"veg"}


@pytest.mark.parametrize("text", ["I'm not vegetarian", "I eat meat", "I'm not vegetarian, get me chicken"])
def test_a_plain_sentence_still_ends_it(text):
    assert diet.in_chat([{"diet": {"is": "veg", "always": True}}, {"diet": diet.said(text)}]) == set()
