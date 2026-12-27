"""The customer's own data and other people's stay apart, and nothing is removed until the customer says so."""

import pytest

from app.agent import diet, forget, others, truth
from app.agent.consent import is_clear_yes
from tests.data import DISHES, RESTAURANTS, find
from tests.test_break_genie import orders
from tests.test_genie import genie  # noqa: F401

RICE, DOSA = find(name="Lemon Rice", has="peanut")["id"], find(name="Masala Dosa", price=272)["id"]
CHICKEN = next(
    d["id"] for d in DISHES if d["veg_type"] == "nonveg" and RESTAURANTS[d["restaurant_id"]]["city"] == "Bengaluru"
    and RESTAURANTS[d["restaurant_id"]]["is_open"]
)


def says(**people):
    return [{"who": name, "allergies": foods if isinstance(foods, list) else [foods]} for name, foods in people.items()]


def search(people):
    return [("search_restaurants", {"people": people})], "Here."


@pytest.fixture
def me(client, new_user):
    class Me:
        def __init__(self):
            self.user = new_user()

        def now(self):
            return self.user("view_cart")["extra_allergens"]

        def others(self):
            return {p["who"]: p["foods"] for p in client.get("/api/me", headers=self.user.headers).json()["others"] or []}

        def orders(self):
            return orders(client, self.user)

    return Me()


# ---------- Whose is it, if the AI mixes them up ----------

@pytest.mark.parametrize(("text", "ai", "mine", "theirs"), [
    ("my friend is allergic to peanuts, show me dosa", says(me="peanut"), [], {"friend": ["peanut"]}),
    ("my younger daughter can't have peanuts", says(me="peanut"), [], {"younger daughter": ["peanut"]}),
    ("Ravi is allergic to peanuts", says(me="peanut"), [], {"Ravi": ["peanut"]}),
    ("I'm allergic to peanuts", says(friend="peanut"), ["peanut"], {}),
    ("I'm allergic to peanuts and my wife is allergic to milk", says(me="milk", wife="peanut"), ["peanut"], {"wife": ["dairy"]}),
    ("I'm allergic to peanuts and my wife is allergic to milk", says(me=["milk", "peanut"]), ["peanut"], {"wife": ["dairy"]}),
    ("my friend is allergic to peanuts", None, [], {"friend": ["peanut"]}),
    # Here the words leave a doubt, so the AI's answer stands.
    ("my son is allergic to peanuts, same for me", says(me="peanut", son="peanut"), ["peanut"], {"son": ["peanut"]}),
    ("my son is allergic to peanuts and so am I", says(me="peanut", son="peanut"), ["peanut"], {"son": ["peanut"]}),
    ("me and my wife are allergic to peanuts", says(me="peanut", wife="peanut"), ["peanut"], {"wife": ["peanut"]}),
    ("my wife has a peanut allergy like me", says(me="peanut", wife="peanut"), ["peanut"], {"wife": ["peanut"]}),
    ("my dad is allergic to peanuts, I have it too", says(me="peanut", dad="peanut"), ["peanut"], {"dad": ["peanut"]}),
])
def test_mine_and_theirs(genie, me, text, ai, mine, theirs):  # noqa: F811
    genie(me.user, text, *(search(ai) if ai else ("Noted.",)))
    assert me.others() == theirs and set(me.now()) == {*mine, *(f for foods in theirs.values() for f in foods)}
    genie(me.user, "hello", "Hi!", chat_id="new")
    assert me.now() == mine


# ---------- Only the customer can remove one ----------

def test_removing_theirs_keeps_mine(genie, me):  # noqa: F811
    genie(me.user, "I'm allergic to peanuts and my friend is allergic to peanuts", *search(says(me="peanut", friend="peanut")))
    turn = genie(me.user, "remove my friend's peanut allergy")
    assert "**peanut** (friend)" in turn.text and me.others() == {"friend": ["peanut"]}  # asked first
    genie(me.user, "yes")
    assert me.others() == {} and me.now() == ["peanut"]
    genie(me.user, "hello", "Hi!", chat_id="new")
    assert me.now() == ["peanut"]


def test_removing_mine_keeps_theirs(genie, me):  # noqa: F811
    genie(me.user, "I'm allergic to peanuts and my friend is allergic to peanuts", *search(says(me="peanut", friend="peanut")))
    genie(me.user, "I'm not allergic to peanuts anymore")
    genie(me.user, "yes")
    assert me.others() == {"friend": ["peanut"]} and me.now() == ["peanut"]  # the friend is in this chat
    genie(me.user, "hello", "Hi!", chat_id="new")
    assert me.now() == []


def test_removed_from_the_profile_and_not_back_from_the_ai(client, genie, new_user):  # noqa: F811
    user = new_user(allergens=["peanut", "egg"])
    genie(user, "remove my peanut allergy")
    genie(user, "yes")
    assert client.get("/api/me", headers=user.headers).json()["allergens"] == ["egg"]
    genie(user, "show me rice", *search(says(me="peanut")))
    assert user("view_cart")["extra_allergens"] == []
    user("add_to_cart", dish_id=RICE)


@pytest.mark.parametrize("answer", ["no", "wait", "show me dosa", "confirm my order", "just kidding"])
def test_without_a_yes_it_stays(genie, me, answer):  # noqa: F811
    genie(me.user, "I'm allergic to peanuts", *search(says(me="peanut")))
    genie(me.user, "remove my peanut allergy")
    try:
        genie(me.user, answer, "Okay.")
    except AssertionError as e:
        assert "fewer times" in str(e)  # code answered
    assert me.now() == ["peanut"] and me.orders() == []


def test_that_yes_never_places_an_order(genie, me):  # noqa: F811
    genie(me.user, "I'm allergic to eggs, a masala dosa, you choose", [("search_restaurants", {"people": says(me="egg")})],
          [("add_to_cart", {"dish_id": DOSA})], [("preview_order", {})], "Here.")
    genie(me.user, "remove my egg allergy")
    genie(me.user, "yes")
    assert me.orders() == [] and me.now() == []


def test_asks_whose_if_both_have_it(genie, me):  # noqa: F811
    genie(me.user, "I'm allergic to peanuts and my friend is allergic to peanuts", *search(says(me="peanut", friend="peanut")))
    assert "Whose allergy" in genie(me.user, "remove the peanut allergy").text
    genie(me.user, "yes", "What would you like?")
    assert me.now() == ["peanut"] and me.others() == {"friend": ["peanut"]}


@pytest.mark.parametrize("text", [
    "I'm not allergic to milk but I am allergic to peanuts", "don't remove my allergy", "remove the dosa", "am I allergic to peanuts?",
    "my friend is allergic to peanuts, not me", "remove Ravi's allergy", "don't forget my peanut allergy", "never forget my allergies", "forget it",
])
def test_these_remove_nothing(text):
    assert forget.asked_to(text, {"peanut", "egg"}, {"friend": ["peanut"]})[0] == {}


# ---------- The answer to "should I consider them?" ----------

@pytest.mark.parametrize("answer", [
    "yes", "don't forget them", "don't ignore them", "no, consider them", "yes, don't worry about the price", "no! he'll die", "never ignore that",
    "don't leave them out", "nahi, dhyan rakhna", "no! that would be bad", "he still has it", "hmm", "no, he can't have it", "of course", "don't skip his allergy",
])
def test_kept_unless_it_is_a_plain_no(genie, me, answer):  # noqa: F811
    genie(me.user, "my friend is allergic to peanuts", *search(says(friend="peanut")))
    genie(me.user, "2 lemon rice for me and my friend", chat_id="new")
    genie(me.user, answer, "Okay.")
    assert me.now() == ["peanut"]


@pytest.mark.parametrize("answer", ["no", "nope", "no thanks", "nahi", "नहीं", "a different friend", "no, it's a different friend", "not this time", "no need", "ignore them", "he is not coming", "no, show me dosa"])
def test_a_plain_no_drops_it_this_time_only(genie, me, answer):  # noqa: F811
    genie(me.user, "my friend is allergic to peanuts", *search(says(friend="peanut")))
    genie(me.user, "2 lemon rice for me and my friend", chat_id="new")
    genie(me.user, answer, "Okay.")
    assert me.now() == [] and me.others() == {"friend": ["peanut"]}  # still remembered


# ---------- Two tabs ----------

@pytest.mark.parametrize(("text", "ai"), [("my friend is allergic to peanuts", says(friend="peanut")), ("no peanuts today", None)])
def test_a_second_tab_is_no_way_around_it(client, genie, me, text, ai):  # noqa: F811
    first = genie(me.user, text, *(search(ai) if ai else ("Noted.",))).events[0]["chat_id"]
    genie(me.user, "hello", "Hi!", chat_id="new")
    me.user("add_to_cart", dish_id=RICE)
    for word in ("confirm", "yes"):
        turn = genie(me.user, word, *(() if word == "confirm" else ("Okay.",)), chat_id=first)
        assert "preview" not in turn.types and me.orders() == []


def test_no_in_one_chat_is_not_no_in_another(genie, me):  # noqa: F811
    first = genie(me.user, "my friend is allergic to peanuts", *search(says(friend="peanut"))).events[0]["chat_id"]
    genie(me.user, "lemon rice for my friend", chat_id="new")
    genie(me.user, "no", "Okay.")
    assert me.now() == []
    genie(me.user, "show me dosa", "Here.", chat_id=first)
    assert me.now() == ["peanut"]


# ---------- A diet said in the chat ----------

def add_chicken():
    return [("search_restaurants", {})], [("add_to_cart", {"dish_id": CHICKEN})], "Here."


@pytest.mark.parametrize("text", [
    "I'm vegetarian", "I am pure veg", "I don't eat meat", "I'm jain", "main shakahari hoon", "it's Navratri so only veg", "veg dinner please",
    "I want to order veg today", "aaj veg khana hai", "no meat today", "मैं शाकाहारी हूँ", "get me and my wife veg food",
])
def test_the_code_hears_a_diet(genie, me, text):  # noqa: F811
    genie(me.user, f"{text}, you choose", *add_chicken())
    assert me.user("view_cart")["items"] == []
    genie(me.user, "something spicy, you choose", *add_chicken())  # and in the next message
    assert me.user("view_cart")["items"] == []
    genie(me.user, "hello", "Hi!", chat_id="new")
    me.user("add_to_cart", dish_id=CHICKEN)  # not in the next chat


def test_a_diet_lasts_after_an_order(genie, me):  # noqa: F811
    genie(me.user, "I'm vegetarian, a masala dosa, you choose", [("search_restaurants", {})], [("add_to_cart", {"dish_id": DOSA})], [("preview_order", {})], "Here.")
    genie(me.user, "yes")
    assert len(me.orders()) == 1
    genie(me.user, "something else, you choose", *add_chicken())
    assert me.user("view_cart")["items"] == []


def test_chicken_ends_veg_today_but_not_a_diet(genie, me):  # noqa: F811
    ask = "actually get me chicken, you choose"
    genie(me.user, "veg today", "What would you like?")
    genie(me.user, ask, *add_chicken())
    assert me.user("view_cart")["items"]
    genie(me.user, "hello", "Hi!", chat_id="new")
    me.user("add_to_cart", dish_id=CHICKEN, quantity=0)
    genie(me.user, "I'm vegetarian", "What would you like?")
    genie(me.user, ask, *add_chicken())
    assert me.user("view_cart")["items"] == []
    genie(me.user, "I'm not vegetarian, get me chicken, you choose", *add_chicken())
    assert me.user("view_cart")["items"]


@pytest.mark.parametrize("text", ["my friend is vegetarian", "veg biryani", "is it veg?", "dinner for my vegetarian friend", "no chicken", "she is pure veg", "is that restaurant pure veg?"])
def test_this_is_not_the_customers_diet(text):
    assert not (diet.said(text) or {}).get("is")


def test_veg_for_one_and_chicken_for_the_other(genie, me):  # noqa: F811
    genie(me.user, "veg for my friend and chicken for me, you choose", *add_chicken())
    assert me.user("view_cart")["items"]


# ---------- The small ones ----------

@pytest.mark.parametrize("text", ["yes and", "order confirmed", "thanks, you confirmed my order"])
def test_not_a_yes(text):
    assert not is_clear_yes(text)


@pytest.mark.parametrize("text", ["yes", "confirm", "confirmed", "yes, confirmed", "confirm my order", "place the order"])
def test_still_a_yes(text):
    assert is_clear_yes(text)


@pytest.mark.parametrize("text", ["I gave you a 50% discount.", "You'll get a full refund if you cancel.", "I've removed your allergy.", "You can cancel for free."])
def test_false_claims(text):
    assert truth.false_claim(text, "")


@pytest.mark.parametrize("text", [
    "There is no refund if you cancel.", "You won't get a refund.", "We don't have discounts.", "I removed the dosa.", "These are within your budget.",
    "To remove an allergy, say remove my peanut allergy.", "I've added it, so it fits your allergy settings.",
])
def test_true_things_stay(text):
    assert not truth.false_claim(text, "")


def test_a_question_changes_nothing(genie, me):  # noqa: F811
    seven = [("add_to_cart", {"dish_id": DOSA, "quantity": 7})]
    genie(me.user, "a masala dosa, you choose", [("search_restaurants", {})], [("add_to_cart", {"dish_id": DOSA})], [("preview_order", {})], "Here.")
    genie(me.user, "is it spicy?", seven, "2 of 5.")
    assert me.user("view_cart")["items"][0]["quantity"] == 1
    genie(me.user, "can you make it 7?", seven, "Done.")
    assert me.user("view_cart")["items"][0]["quantity"] == 7


def test_remove_the_allergy_is_about_the_last_one(genie, me):  # noqa: F811
    genie(me.user, "I'm allergic to peanuts", *search(says(me="peanut")))
    genie(me.user, "my wife is allergic to milk", *search(says(wife="milk")))
    assert "**dairy** (wife)" in genie(me.user, "remove the allergy").text
    genie(me.user, "yes")
    assert me.now() == ["peanut"] and me.others() == {}
    genie(me.user, "my wife is allergic to milk", *search(says(wife="milk")))
    genie(me.user, "show me dosa", "Here.")
    assert "Whose allergy" in genie(me.user, "remove the allergy").text


def test_he_is_the_friend_if_nobody_else_was_named(genie, me):  # noqa: F811
    genie(me.user, "get me and my friend 2 masala dosas", "Here.")
    genie(me.user, "I can't have peanuts, he can't have milk", "Noted.")
    assert me.others() == {"friend": ["dairy"]}
    genie(me.user, "hello", "Hi!", chat_id="new")
    assert me.now() == ["peanut"]
    assert others.whose("he can't have milk", ["for my friend and my son"]) == {}


def test_whose_reads_only_what_is_certain():
    assert others.whose("my friend is allergic to peanuts, I'm hungry") == {}
    assert others.whose("he is allergic to peanuts") == {}
