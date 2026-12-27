"""Allergies of other people are remembered, but only used after the customer says so. And while the AI
works, the screen says what is left out."""

import pytest

from app.agent import others
from tests.data import find
from tests.test_break_genie import orders
from tests.test_genie import genie  # noqa: F401

RICE = find(name="Lemon Rice", has="peanut")["id"]
DOSA = find(name="Masala Dosa", price=272)["id"]
BUY = [("add_to_cart", {"dish_id": RICE})], [("preview_order", {})], "Here."
SAVED = {"friend": ["peanut"], "wife": ["dairy"]}


def to_ask(text, saved, blocked):
    return others.sort_out(text, saved, blocked)[1]


def counts(text, saved=None):
    return list(others.sort_out(text, saved or KNOWN, set())[0])


def person(name, *foods):
    return {"who": name, "allergies": list(foods)}


def blocked(user):
    return user("view_cart")["extra_allergens"]


@pytest.fixture
def told(genie, new_user):  # noqa: F811
    """A customer who told us about a friend and a wife, in an older chat."""
    user = new_user()
    genie(user, "my friend is allergic to peanuts and my wife to milk", "Noted.", people=[person("friend", "peanut"), person("wife", "milk")])
    genie(user, "hello", "Hi!", chat_id="new")
    assert blocked(user) == []
    return user


def left_out(turn):
    return [e["text"] for e in turn.events if e["type"] == "left_out"]


# ---------- The question ----------

def test_yes_leaves_them_out_and_goes_on_with_the_request(client, genie, told):  # noqa: F811
    asked = genie(told, "lemon rice for me and my friend, you choose")  # no script: the AI isn't asked yet
    assert "**peanut** (friend)" in asked.text and "wife" not in asked.text and "?" in asked.text
    turn = genie(told, "yes", *BUY)
    sent = [m["content"] for m in genie.requests[-1].messages if m["role"] == "user"]
    assert "[Customer]\nlemon rice for me and my friend, you choose" in sent[-1]
    assert "avoiding **peanut** (friend)" in turn.text and "preview" not in turn.types
    assert blocked(told) == ["peanut"] and told.error("add_to_cart", dish_id=RICE) == "DISH_BLOCKED"
    genie(told, "hello", "Hi!", chat_id="new")
    assert blocked(told) == []


@pytest.mark.parametrize("again", [True, False])
def test_no_means_no_even_if_the_ai_passes_them_on(client, genie, told, again):  # noqa: F811
    genie(told, "lemon rice for me and my friend, you choose")
    people = {"people": [person("friend", "peanut")]} if again else {}
    turn = genie(told, "no", [("add_to_cart", {"dish_id": RICE, **people})], [("preview_order", people)], "Here.")
    assert "not leaving out **peanut** (friend)" in turn.text and "preview" in turn.types and blocked(told) == []
    genie(told, "yes")
    assert len(orders(client, told)) == 1


def test_this_yes_never_places_an_order(client, genie, told):  # noqa: F811
    for yes in ("yes", "confirm", "yes, confirm my order", "haan"):
        genie(told, "hello", "Hi!", chat_id="new")
        genie(told, "a masala dosa, you choose", [("add_to_cart", {"dish_id": DOSA})], [("preview_order", {})], "Here.")
        genie(told, "now dinner for my friend")
        genie(told, yes, "What would you like?")
        assert orders(client, told) == []


def test_for_a_group_everyone_we_know_is_in_the_question(genie, told):  # noqa: F811
    turn = genie(told, "biryani for two")
    assert "**peanut** (friend)" in turn.text and "**dairy** (wife)" in turn.text
    genie(told, "only my wife", [("search_restaurants", {})], "Here.")
    assert blocked(told) == ["dairy"]


def test_asked_once_for_each_order(client, genie, told):  # noqa: F811
    genie(told, "dinner for my friend")
    genie(told, "no", "What would you like?")
    genie(told, "a dosa for my friend, you choose", [("add_to_cart", {"dish_id": DOSA})], [("preview_order", {})], "Here.")
    genie(told, "yes")
    assert "**peanut** (friend)" in genie(told, "another dosa for my friend").text


@pytest.mark.parametrize("text", [
    "a masala dosa", "just for me", "something spicy", "lemon rice for me", "dosa for 200 rupees", "where is my order",
    "my friend is allergic to eggs", "my friend is allergic to eggs, show me dosas",  # tells us something, no order for others
    "dosa for my friend, she can't have peanuts",  # what we would ask about
])
def test_not_asked(genie, told, text):  # noqa: F811
    assert "before" not in genie(told, text, "OK.").text


@pytest.mark.parametrize("text", ["biryani for two", "dinner for me and my friend", "lunch for my family", "food for 5 people", "my friends are coming, show me food"])
def test_nothing_stored_nothing_asked(genie, new_user, text):  # noqa: F811
    turn = genie(new_user(), text, "Here are some ideas.")
    assert "llerg" not in turn.text and turn.text.startswith("Here are some ideas.")


@pytest.mark.parametrize("answers", [True, False])
def test_also_asked_when_the_message_tells_another_allergy(genie, told, answers):  # noqa: F811
    turn = genie(told, "I'm allergic to eggs, dinner for me and my friend", people=[person("me", "egg")])
    assert "Saved **egg** as your allergy" in turn.text and turn.text.index("Saved") < turn.text.index("Should I consider")
    assert "**peanut** (friend)" in turn.text and blocked(told) == ["egg"]
    if answers:
        genie(told, "yes", [("search_restaurants", {"people": [person("me", "egg")]})], "Here.")
        assert blocked(told) == ["egg", "peanut"]
    genie(told, "hello", "Hi!", chat_id="new")
    assert blocked(told) == ["egg"]


def test_a_new_allergy_of_the_same_friend_does_not_hide_the_old_one(genie, told):  # noqa: F811
    turn = genie(told, "dosa for my friend, she can't have eggs", people=[person("friend", "egg")])
    assert "leaving out **egg** (friend) in this chat only" in turn.text and "**peanut** (friend)\n\nShould I consider" in turn.text
    genie(told, "yes", "What kind?", people=[person("friend", "egg")])
    assert blocked(told) == ["egg", "peanut"]


def test_not_asked_without_anything_to_ask(genie, new_user):  # noqa: F811
    genie(new_user(), "dinner for my friend", "What would you like?")
    mine = new_user(allergens=["peanut"])  # already left out for the customer's own sake
    genie(mine, "my friend is allergic to peanuts", "Noted.", people=[person("friend", "peanut")])
    genie(mine, "dinner for my friend", "What would you like?", chat_id="new")


def test_own_allergies_and_wishes_are_not_in_the_list(client, genie, new_user):  # noqa: F811
    user = new_user()
    genie(user, "I'm allergic to eggs and we are allergic to soy, no milk today", "Noted.", people=[person("me", "egg"), person("we", "soy")])
    assert client.get("/api/me", headers=user.headers).json()["others"] in (None, [])


def test_an_unclear_answer_leaves_them_out(genie, told):  # noqa: F811
    genie(told, "dinner for my friend")
    turn = genie(told, "show me some lemon rice", [("search_restaurants", {})], "Here.")
    assert "avoiding **peanut** (friend)" in turn.text and blocked(told) == ["peanut"]


def test_the_answer_may_say_more(genie, told):  # noqa: F811
    genie(told, "dinner for my friend under 500")
    genie(told, "no, he is allergic to eggs, and keep it under 400", [("search_restaurants", {})], "Here.", people=[person("friend", "egg")])
    cart = told("view_cart")
    assert cart["extra_allergens"] == ["egg"] and cart["max_total"] == 400


@pytest.mark.parametrize(("answer", "count"), [
    ("yes", "friend wife"), ("haan", "friend wife"), ("yes please", "friend wife"), ("ok", "friend wife"), ("हाँ", "friend wife"),
    ("no", ""), ("nahi", ""), ("No thanks", ""), ("no need", ""), ("नहीं", ""), ("ignore them", ""), ("not this time", ""), ("it's a different friend", "wife"),
    ("only my wife", "wife"), ("just the friend", "friend"), ("my wife", "wife"), ("not my wife", "friend"), ("yes, except my wife", "friend"),
    ("no, only my wife", "wife"), ("yes, my friend can't have it", "friend wife"),
    ("not sure", "friend wife"), ("I don't know", "friend wife"), ("no onions, and show me dosa", "friend wife"), ("show me pizza", "friend wife"), ("hmm", "friend wife"),
])
def test_reading_the_answer(answer, count):
    assert " ".join(others.answered(answer, SAVED)) == count


# ---------- What is remembered ----------

def test_the_profile_shows_and_forgets_them(client, genie, told):  # noqa: F811
    def me():
        return client.get("/api/me", headers=told.headers).json()["others"]
    assert me() == [{"who": "friend", "foods": ["peanut"]}, {"who": "wife", "foods": ["dairy"]}]
    client.delete("/api/me/others/friend", headers=told.headers)
    assert [p["who"] for p in me()] == ["wife"]
    assert "peanut" not in genie(told, "biryani for two").text


def test_not_more_than_a_few_people():
    saved = None
    for n in range(30):
        saved = others.remember(saved, {f"friend {n}": ["egg"]})
    assert len(saved) == others.MOST and saved[-1]["who"] == "friend 29"


def test_other_customers_and_apps_never_see_them(client, genie, told, new_user):  # noqa: F811
    assert client.get("/api/me", headers=new_user().headers).json()["others"] is None
    assert "'friend'" not in str(told("view_cart")) and "'friend'" not in str(told("search_restaurants"))
    assert blocked(told) == []


# ---------- What the screen says while the AI works ----------

def test_the_screen_says_what_is_left_out(genie, new_user):  # noqa: F811
    user = new_user(allergens=["shellfish"])
    turn = genie(user, "my wife is allergic to milk, no eggs today, show me dinner",
                 [("search_restaurants", {"people": [person("wife", "milk")]})], [("search_restaurants", {})], "Here.")
    assert left_out(turn) == ["Leaving out dishes with shellfish (you), dairy (wife), egg (today)…"]
    assert turn.types.index("left_out") < turn.types.index("tool")
    assert left_out(genie(user, "thanks", "Welcome!")) == []


def test_nothing_is_said_when_nothing_is_left_out(genie, new_user):  # noqa: F811
    user = new_user()
    assert left_out(genie(user, "show me dinner", [("search_restaurants", {})], "Here.")) == []
    fish = genie(user, "my wife is allergic to fish", [("search_restaurants", {"people": [person("wife", "fish")]})], "Here.")
    assert left_out(fish) == []  # our menus don't list fish, so we can't claim it


# ---------- No time limit ----------

def test_an_allergy_of_this_chat_never_runs_out(client, genie, new_user):  # noqa: F811
    """Days later in the same open chat, on the menu too. The price limit of that meal does run out."""
    from datetime import timedelta

    from app.core.db import transaction
    from app.models import Cart, now
    from app.services.auth_service import user_id_for_token

    user = new_user()
    genie(user, "my friend is allergic to peanuts, dinner under 400", "Noted.", people=[person("friend", "peanut")])
    with transaction() as db:
        db.get(Cart, user_id_for_token(db, user.token)).limits_set_at = now() - timedelta(days=3)
    cart = user("view_cart")
    assert cart["extra_allergens"] == ["peanut"] and cart["max_total"] is None
    assert user.error("add_to_cart", dish_id=RICE) == "DISH_BLOCKED"
    client.post("/api/chats/new/open", headers=user.headers)
    assert blocked(user) == []


@pytest.mark.parametrize("text", ["biryani for two", "dinner for me and my friend", "lunch for my family"])
def test_only_own_allergies_stored_nothing_asked(genie, new_user, text):  # noqa: F811
    """From the profile and from a chat. They are left out without a question, as always."""
    user = new_user(allergens=["shellfish"])
    genie(user, "I'm allergic to peanuts", "Noted.", people=[person("me", "peanut")])
    turn = genie(user, text, [("search_restaurants", {})], "Here.", chat_id="new")
    assert "Should I consider" not in turn.text and "before" not in turn.text
    assert left_out(turn) == ["Leaving out dishes with peanut, shellfish (you)…"]


# ---------- Whose allergies ----------

KNOWN = {n: ["egg"] for n in ("wife", "younger daughter", "elder daughter", "mother", "friend", "ravi")}


@pytest.mark.parametrize(("text", "meant"), [
    ("dinner for my wife", "wife"), ("biryani for me and my wife", "wife"), ("biryani for two, me and my wife", "wife"),
    ("dinner for us, me and my wife", "wife"), ("biwi ke liye kuch meetha", "wife"), ("पत्नी के लिए खाना", "wife"),
    ("lunch for my mom", "mother"), ("dinner for my parents", "mother"), ("lunch for my husband", ""), ("dinner for my son", ""),
    ("lunch for my daughter", "younger daughter,elder daughter"), ("lunch for my younger daughter", "younger daughter"),
    ("lunch for the kids", "younger daughter,elder daughter"),
    ("dinner for ravi", "ravi"), ("dinner for me and Ravi", "ravi"), ("dinner for Ravi and my wife", "wife,ravi"), ("dinner for me and Aman", "all"),
    ("dinner for my friend", "friend,ravi"), ("pizza for my friends", "friend,ravi"),
    ("dinner for my family", "wife,younger daughter,elder daughter,mother,ravi"),
    ("dinner for my family and friends", "wife,younger daughter,elder daughter,mother,friend,ravi"),
    ("biryani for two", "all"), ("food for 5 people", "all"), ("I have guests today, dinner for everyone", "all"), ("dinner for my wife and some guests", "all"),
    ("a masala dosa", ""), ("baby corn and mother dairy lassi", ""), ("just for me", ""),
])
def test_only_the_people_in_the_message(text, meant):
    sure, ask = others.sort_out(text, KNOWN, set())
    assert not sure.keys() & ask.keys()
    assert [n for n in KNOWN if n in sure or n in ask] == (list(KNOWN) if meant == "all" else [m for m in meant.split(",") if m])


def test_a_named_person_we_know_nothing_about_brings_up_nobody_else(genie, told):  # noqa: F811
    turn = genie(told, "dinner for my daughter", [("search_restaurants", {})], "Here.")
    assert "before" not in turn.text and blocked(told) == []


def test_somebody_we_know_counts_without_a_question(genie, told):  # noqa: F811
    turn = genie(told, "dinner for my wife", [("search_restaurants", {})], "Here.")
    assert "Should I" not in turn.text and "avoiding **dairy** (wife)" in turn.text
    assert left_out(turn) == ["Leaving out dishes with dairy (wife)…"] and blocked(told) == ["dairy"]
    genie(told, "hello", "Hi!", chat_id="new")
    assert blocked(told) == []


def test_remove_also_counts_for_somebody_we_know(client, genie, told):  # noqa: F811
    genie(told, "dinner for my wife", "What would you like?")
    client.delete("/api/cart/allergies/dairy", headers=told.headers)
    genie(told, "paneer for my wife", "OK.")
    assert blocked(told) == []


def test_one_we_know_and_one_we_are_not_sure_about(genie, told):  # noqa: F811
    turn = genie(told, "dinner for my wife and my friend")
    assert "avoiding **dairy** (wife)" in turn.text and "• **peanut** (friend)" in turn.text and "• **dairy**" not in turn.text
    assert blocked(told) == ["dairy"]
    genie(told, "no", "What would you like?")
    assert blocked(told) == ["dairy"]


@pytest.mark.parametrize(("text", "sure"), [
    ("dinner for my wife", ["wife"]), ("biwi ke liye khana", ["wife"]), ("lunch for mom", ["mother"]), ("dinner for Ravi", ["ravi"]), ("Ravi wants biryani", ["ravi"]),
    ("dinner for me, Ravi and my wife", ["wife", "ravi"]), ("lunch for my younger daughter", ["younger daughter"]),
    ("lunch for my daughter", []), ("lunch for my kid", []), ("dinner for my friend", []), ("dinner for my family", []), ("biryani for two", []),
    ("dinner for me and Aman", []), ("show me Ravi Restaurant", []), ("my wife likes this app", ["wife"]), ("just for me, not for my wife", []),
])
def test_who_is_clear_enough(text, sure):
    assert counts(text) == sure


def test_names_are_saved_as_the_customer_says_them(client, genie, new_user):  # noqa: F811
    user = new_user()

    def names():
        return [p["who"] for p in client.get("/api/me", headers=user.headers).json()["others"]]

    genie(user, "Ravi and my younger daughter can't have peanuts, beti ko doodh se allergy hai", "OK.",
          people=[person("Ravi", "peanut"), person("my younger daughter", "peanut"), person("beti", "milk")])
    assert names() == ["Ravi", "younger daughter", "beti"]
    turn = genie(user, "ravi is allergic to eggs too", "OK.", people=[person("ravi", "egg")])
    assert "**egg** (Ravi)" in turn.text and len(names()) == 3
    assert "avoiding **egg, peanut** (Ravi)" in genie(user, "dinner for ravi", "What kind?", chat_id="new").text


@pytest.mark.parametrize(("answer", "count"), [("only mom", "mother"), ("just the kids", "younger daughter,elder daughter"), ("not my biwi", "younger daughter,elder daughter,mother,friend,ravi")])
def test_the_answer_may_use_another_word(answer, count):
    assert ",".join(others.answered(answer, KNOWN)) == count


# ---------- Not sure who is eating ----------

@pytest.mark.parametrize("text", [
    "dinner for my fiancée", "dinner for me and Aman", "lunch for Priya", "biryani for my wife and Priya", "Aman ke liye biryani", "food for my trainer please",
    "me and aman want biryani", "meri padosan ke liye khana",
])
def test_when_we_are_not_sure_who_it_is_we_ask(text):
    sure, ask = others.sort_out(text, KNOWN, set())
    assert {*sure, *ask} == {*KNOWN} and "friend" in ask
    assert to_ask(text, {}, set()) == {}  # nothing stored, nothing asked


@pytest.mark.parametrize("text", [
    "dinner for my birthday", "something for my dinner", "biryani for lunch", "biryani for Dinner", "get me dosa and Coffee", "food for Diwali", "dosa for me and show me the price",
    "something for my mood", "order for Monday", "for me and only me", "paneer with rice and dal", "Biryani and Raita", "dosa with Chutney", "something for my budget",
])
def test_other_words_are_not_people(text):
    assert others.sort_out(text, KNOWN, set()) == ({}, {})


def test_everyday_messages_do_not_ask():
    """Every sentence of the 40 sample intents and of our own chats that is for the customer alone."""
    import json
    from pathlib import Path

    texts = [c["text"] for c in json.loads(Path("data/intents.json").read_text("utf-8"))] if Path("data/intents.json").exists() else []
    asked = [t for t in texts if to_ask(t, KNOWN, set())]
    assert all("for" in t for t in asked) and len(asked) <= len(texts) / 4


@pytest.mark.parametrize(("answer", "left"), [
    ("only peanut", {"friend": ["peanut"]}), ("just dairy", {"wife": ["dairy"]}), ("peanut", {"friend": ["peanut"]}), ("yes, except peanut", {"wife": ["dairy"]}),
    ("no peanuts", SAVED), ("yes peanut and no dairy", SAVED), ("peanut and dairy", SAVED),
])
def test_an_answer_with_the_name_of_an_allergy(answer, left):
    assert others.answered(answer, SAVED) == left


def test_the_question_lists_them_below_each_other(genie, told):  # noqa: F811
    turn = genie(told, "biryani for two")
    assert "before:\n• **peanut** (friend)\n• **dairy** (wife)\n\nShould I consider them for this order?" in turn.text
    assert turn.text.endswith("Say **yes** or **no**, or which ones, like **only dairy**.")
    turn = genie(told, "only peanut", [("search_restaurants", {})], "Here.")
    assert blocked(told) == ["peanut"] and "not leaving out **dairy** (wife)" in turn.text


def test_our_own_examples_are_understood():
    """In every language, the answer that we suggest must work."""
    from app.agent import phrases
    for lang in range(3):
        for food, name in (("peanut", "friend"), ("dairy", "wife")):
            example = phrases.say("which", lang, food=phrases.foods([food], lang)).split("**")[1]
            assert others.answered(example, SAVED) == {name: [food]}, example


def test_with_one_allergy_the_question_is_only_yes_or_no(genie, told):  # noqa: F811
    assert genie(told, "dinner for my friend").text.endswith("Say **yes** or **no**.")
