"""A guess may add protection, but never take it away. What the AI missed is asked once more, and then we play safe."""

import pytest

from app.agent import arguments, forget
from app.agent.consent import is_sure_yes
from tests.test_genie import genie  # noqa: F401
from tests.test_who_is_who import CHICKEN, RICE, add_chicken, me, says, search  # noqa: F401

SAVED = {"friend": ["peanut"], "wife": ["dairy"]}


# ---------- Deleting ----------

@pytest.mark.parametrize("text", [
    "remove peanuts from my order, I'm allergic", "remove the lemon rice, I have a peanut allergy", "did you forget my allergy", "you forgot my allergy",
    "remove everything with peanuts, allergy", "clear my cart, I have a peanut allergy", "drop the peanut one I'm allergic", "delete that dish because of my allergy",
    "I do not want to remove my allergy", "don't delete my peanut allergy", "my peanut allergy is not gone", "will you remove my allergy?", "can you remove the peanuts? I have an allergy",
    "remove dishes for my peanut allergy", "please remember my peanut allergy", "never remove my allergies", "allergy mat hatao", "take out anything I'm allergic to",
    "remove peanut because my friend has an allergy", "forget the rice, I'm allergic to peanuts", "I'm not allergic to milk but I am allergic to peanuts",
])
def test_these_never_offer_to_delete_an_allergy(text):
    assert forget.asked_to(text, {"peanut", "egg"}, SAVED)[0] == {}


@pytest.mark.parametrize(("text", "gone"), [
    ("remove my peanut allergy", {"me": ["peanut"]}), ("please delete my peanut allergy", {"me": ["peanut"]}), ("can you remove my friend's allergy?", {"friend": ["peanut"]}),
    ("remove my wife's milk allergy", {"wife": ["dairy"]}), ("I'm not allergic to peanuts anymore", {"me": ["peanut"]}), ("I dont have a peanut allergy", {"me": ["peanut"]}),
    ("remove peanut from my allergies", {"me": ["peanut"]}), ("meri moongfali ki allergy hata do", {"me": ["peanut"]}), ("remove all my allergies", {"me": ["egg", "peanut"]}),
])
def test_a_plain_request_works(text, gone):
    assert forget.asked_to(text, {"peanut", "egg"}, SAVED) == (gone, True)


@pytest.mark.parametrize("answer", ["ok", "sure", "yeah", "fine", "confirm", "place the order", "yes but keep mine", "ok thanks"])
def test_only_a_clear_yes_deletes_it(genie, me, answer):  # noqa: F811
    assert not is_sure_yes(answer)
    genie(me.user, "I'm allergic to peanuts", *search(says(me="peanut")))
    genie(me.user, "remove my peanut allergy")
    try:
        genie(me.user, answer, "Okay.")
    except AssertionError as e:
        assert "fewer times" in str(e)  # code answered
    assert me.now() == ["peanut"]


@pytest.mark.parametrize("answer", ["yes", "haan", "हाँ", "yes, remove it", "yes please"])
def test_these_delete_it(genie, me, answer):  # noqa: F811
    genie(me.user, "I'm allergic to peanuts", *search(says(me="peanut")))
    genie(me.user, "remove my peanut allergy")
    genie(me.user, answer)
    assert me.now() == []


# ---------- "I'm vegetarian" ----------

@pytest.mark.parametrize("text", [
    "chicken is fine for my dad", "I eat everything except meat", "I'm not vegetarian by birth but I am now", "my friend is not vegetarian", "my dad eats chicken",
    "is there chicken?", "my wife said I'm not vegetarian enough", "chicken biryani for my friend",
])
def test_this_does_not_end_it(genie, me, text):  # noqa: F811
    genie(me.user, "I'm vegetarian", "What would you like?")
    genie(me.user, text, "Okay.")
    genie(me.user, "get me lunch, you choose", *add_chicken())
    assert me.user("view_cart")["items"] == []


@pytest.mark.parametrize("text", ["I'm not vegetarian", "I'm no longer vegetarian", "actually I'm non-veg", "I eat meat"])
def test_a_plain_sentence_ends_it(genie, me, text):  # noqa: F811
    genie(me.user, "I'm vegetarian", "What would you like?")
    genie(me.user, text, "Okay.")
    genie(me.user, "get me lunch, you choose", *add_chicken())
    assert me.user("view_cart")["items"]


@pytest.mark.parametrize("answer", [None, {"people": [], "not_wanted": [], "wanted": [], "diet": "veg"}])
@pytest.mark.parametrize("text", ["no chicken or mutton for me", "I gave up meat", "Vegetarian here", "I eat everything except meat", "I'm off meat this week"])
def test_a_missed_diet_is_asked_again(genie, me, text, answer):  # noqa: F811
    genie.second_look = answer
    genie(me.user, f"{text}, get me lunch, you choose", *add_chicken())
    assert me.user("view_cart")["items"] == [] and len(genie.asked_again) == 1 and "the customer's diet" in genie.asked_again[0][-1]["content"]


def test_no_fish_is_not_a_diet_unless_the_ai_says_so(genie, me):  # noqa: F811
    genie.second_look = {"people": [], "not_wanted": [], "wanted": [], "diet": "none"}
    genie(me.user, "no fish, get me lunch, you choose", *add_chicken())
    assert me.user("view_cart")["items"]


# ---------- A missed allergy ----------

MISSED = [
    "my throat closes with peanuts", "I need an epipen for peanuts", "one peanut and I'm dead", "peanuts and I don't get along", "keep peanuts away from me",
    "I can't have peanuts either", "peanuts are a no go for me", "my body can't handle peanuts",
]


@pytest.mark.parametrize("text", MISSED)
def test_the_ai_is_asked_about_exactly_that(genie, me, text):  # noqa: F811
    genie.second_look = {"people": says(me="peanut"), "not_wanted": [], "wanted": [], "diet": "none"}
    genie(me.user, f"{text}, show me dosa", [("search_restaurants", {"query": "dosa"})], "Here.")
    assert len(genie.asked_again) == 1 and "say about: peanut" in genie.asked_again[0][-1]["content"]
    assert me.now() == ["peanut"]
    genie(me.user, "hello", "Hi!", chat_id="new")
    assert me.now() == ["peanut"]


@pytest.mark.parametrize("text", MISSED)
def test_missed_twice_is_left_out_to_be_safe(genie, me, text):  # noqa: F811
    turn = genie(me.user, f"{text}, show me dosa", [("search_restaurants", {"query": "dosa"})], "Here.")
    assert me.now() == ["peanut"] and "To be safe" in turn.text and me.user.error("add_to_cart", dish_id=RICE) == "DISH_BLOCKED"


def test_food_that_they_want_is_not_left_out(genie, me):  # noqa: F811
    genie.second_look = {"people": [], "not_wanted": [], "wanted": ["peanuts"], "diet": "none"}
    turn = genie(me.user, "peanuts for my kid", "Sure.")
    assert me.now() == [] and "To be safe" not in turn.text


@pytest.mark.parametrize("text", [
    "show me egg curry", "I want eggs", "get me an egg roll", "I love peanuts", "2 egg biryani for me", "egg fried rice please", "is there peanut in it?",
    "I can eat peanuts", "peanut chikki", "my usual egg roll", "do you have eggs?", "I ordered egg curry yesterday",
])
def test_ordinary_orders_cost_no_extra_call(text):
    assert arguments.may_avoid(text) == set()


def test_so_am_i(genie, me):  # noqa: F811
    genie(me.user, "my wife is allergic to peanuts, so am I", *search(says(wife="peanut")))
    genie(me.user, "hello", "Hi!", chat_id="new")
    assert me.now() == ["peanut"] and me.others() == {"wife": ["peanut"]}


def test_not_me_stays_not_me(genie, me):  # noqa: F811
    genie(me.user, "my wife is allergic to peanuts, not me", *search(says(wife="peanut")))
    genie(me.user, "hello", "Hi!", chat_id="new")
    assert me.now() == [] and genie.asked_again == []
