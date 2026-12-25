"""Round ten: we ask for the allergies of others, so we must understand the answer."""

import pytest

from app.agent import phrases
from app.agent.arguments import of_guests, own_allergies
from app.agent.llm import to_chat
from app.agent.people import someone_else_eats
from tests.data import find
from tests.test_break_genie import orders
from tests.test_genie import genie  # noqa: F401

RICE = find(name="Lemon Rice")["id"]  # contains peanut
LINE = phrases.SAY["others"][0]


def two_rice(genie, user, quantity=2, text="lemon rice for two, you choose"):  # noqa: F811
    return genie(user, text, [("add_to_cart", {"dish_id": RICE, "quantity": quantity})], [("preview_order", {})], "Here.")


ANSWERS = [
    "peanuts", "my daughter, peanuts", "beti ko moongfali", "मूंगफली", "peanut", "yes, peanuts", "ok peanuts",
    "peanuts and milk", "my son: nuts", "she has a peanut allergy", "peanuts please", "haan, moongfali",
    "my daughter is allergic to peanuts", "beti ko moongfali se allergy hai", "it's peanuts", "peanuts for my kid",
    "penuts", "बेटी को मूंगफली", "fish, peanuts", "peanuts are bad for her", "only peanuts", "no peanuts",
]


@pytest.mark.parametrize("text", ANSWERS)
def test_a_natural_answer_blocks_the_food(client, genie, new_user, text):  # noqa: F811
    user = new_user()
    assert LINE in two_rice(genie, user).text
    genie(user, text, "Okay, noted!")  # the AI passes nothing on
    assert "peanut" in user("view_cart")["extra_allergens"]
    for word in ("confirm", "yes", "confirm my order"):
        genie(user, word, *([] if word != "yes" else ["?"]))
    assert orders(client, user) == []


def test_code_says_what_it_understood_and_does_not_ask_again(genie, new_user):  # noqa: F811
    user, dosa = new_user(), find(name="Masala Dosa", price=272)["id"]
    two_rice(genie, user)
    turn = genie(user, "peanuts", [("add_to_cart", {"dish_id": dosa, "quantity": 2, "replace_cart": True})],
                 "Noted.")
    assert "avoiding **peanut**" in turn.text
    turn = genie(user, "the dosa then, you choose", [("add_to_cart", {"dish_id": dosa, "quantity": 2, "replace_cart": True})],
                 [("preview_order", {})], "Here.")
    preview = next(e["preview"] for e in turn.events if e["type"] == "preview")
    assert preview["avoiding"] == ["peanut"] and LINE not in turn.text


@pytest.mark.parametrize("text", [
    "change one to paneer butter masala", "is there milk in it?", "add an egg roll", "does it have nuts?", "nobody",
    "just me", "no allergies", "she isn't allergic to milk", "one butter chicken instead", "make it 3", "add milk",
    "swap one for egg fried rice", "none", "what about eggs?", "egg fried rice too", "peanut chikki as well",
    "extra cheese", "less butter", "one with egg",
])
def test_these_are_no_answer(genie, new_user, text):  # noqa: F811
    user = new_user()
    two_rice(genie, user)
    turn = genie(user, text, "OK.")
    assert user("view_cart")["extra_allergens"] == [] and "avoiding" not in turn.text


def test_only_the_next_message_is_an_answer(genie, new_user):  # noqa: F811
    user = new_user()
    genie(user, "peanuts", "What about them?")  # nothing was asked yet
    two_rice(genie, user)
    genie(user, "how long does it take?", "30 minutes.")
    genie(user, "peanuts", "What about them?")
    assert user("view_cart")["extra_allergens"] == []


def test_yes_still_orders_exactly_once(client, genie, new_user):  # noqa: F811
    user = new_user()
    two_rice(genie, user)
    genie(user, "yes")
    assert len(orders(client, user)) == 1


@pytest.mark.parametrize(("quantity", "text"), [
    (1, "lemon rice, you choose"), (5, "five lemon rice, you choose"), (2, "my friend recommended lemon rice, you choose"),
])
def test_we_never_ask_when_nobody_else_was_mentioned(genie, new_user, quantity, text):  # noqa: F811
    user = new_user()
    assert LINE not in two_rice(genie, user, quantity, text).text
    genie(user, "peanuts", "What about them?")
    assert user("view_cart")["extra_allergens"] == []


def test_the_line_comes_once_in_a_chat(genie, new_user):  # noqa: F811
    user = new_user()
    assert LINE in two_rice(genie, user).text
    assert LINE not in two_rice(genie, user, quantity=3, text="make it 3 for all of us, you choose").text


@pytest.mark.parametrize("lang", range(3))
def test_nothing_before_the_yes_is_a_question(lang):
    """A "yes" to "is anyone else eating?" would place the order."""
    for key in ("others", "place", "latest"):
        assert "?" not in phrases.SAY[key][lang]
    assert all(len(names) == 3 for names in phrases.FOODS.values())


@pytest.mark.parametrize("lang", range(3))
def test_we_understand_our_own_food_names(lang):
    from app.services.rules import clean_allergens
    for food, names in phrases.FOODS.items():
        assert food in clean_allergens([names[lang]]), names[lang]


@pytest.mark.parametrize(("hello", "line", "told"), [
    ("beti ke liye lemon rice chahiye, aap chuno", 1, "moongfali"), ("बेटी के लिए लेमन राइस चाहिए, you choose", 2, "मूंगफली"),
])
def test_in_their_language(genie, new_user, hello, line, told):  # noqa: F811
    user = new_user()
    assert phrases.SAY["others"][line] in two_rice(genie, user, text=hello).text
    assert f"**{told}**" in genie(user, told, "OK.").text


def test_the_checkout_button(client, genie, new_user):  # noqa: F811
    user = new_user()
    user("add_to_cart", dish_id=RICE, quantity=2)
    shown = client.post("/api/orders/preview?chat_id=new", headers=user.headers).json()
    assert shown["ask_about_others"] is False and shown["chat_id"]
    genie(user, "I want lunch for my family", "Sure!", chat_id=shown["chat_id"])
    shown = client.post(f"/api/orders/preview?chat_id={shown['chat_id']}", headers=user.headers).json()
    assert shown["ask_about_others"] is True
    genie(user, "peanuts", "Okay, noted!")
    genie(user, "confirm")
    assert user("view_cart")["extra_allergens"] == ["peanut"] and orders(client, user) == []


def test_other_apps_do_not_get_the_line(new_user):
    """Claude could turn it into a question again."""
    user = new_user()
    user("add_to_cart", dish_id=RICE, quantity=2)
    assert "else" not in str(user("preview_order"))


def test_a_misread_answer_is_one_click_away(client, genie, new_user):  # noqa: F811
    user = new_user()
    two_rice(genie, user)
    genie(user, "peanuts", "OK.")
    client.delete("/api/cart/allergies/peanut", headers=user.headers)
    genie(user, "show me the cart", [("search_restaurants", {"extra_allergens": ["peanut"]})], "Here.")
    assert user("view_cart")["extra_allergens"] == []


FOR_OTHERS = [
    "chicken biryani for two", "order 10 paneer biryanis for the office", "something nice for my daughter", "dinner for my family",
    "I want something different for a friend", "my friends are coming over", "me and my wife are hungry", "lunch for 4 people",
    "we are 3", "beti ke liye kuch", "do log hain", "mere dost aa rahe hain", "मेरी बेटी के लिए", "चार लोगों के लिए", "snacks for guests",
    "biryani for my little brother", "for my mom", "ordering for everyone", "my son wants a dosa", "with my family", "for us", "hum teen hain", "I have guests",
    "dinner with a friend", "party of 6", "everyone is hungry",
]
FOR_ME = [
    "a masala dosa", "2 dosas", "order 5 idlis", "my friend recommended this place", "max 300 bhai", "deliver to my office", "for 200 rupees",
    "in 30 minutes", "for dinner", "for lunch please", "something for today", "baby corn manchurian", "just for me", "not for my friend",
    "a family restaurant", "make it two", "for the first time", "open for 30 minutes?", "one for me", "ek dosa do", "for me under 300", "2 plates",
    "the best one", "best dish for a cold", "party", "it's my birthday", "bhai jaldi", "dosa for 100", "my office is under 100 metres away",
]


@pytest.mark.parametrize("text", FOR_OTHERS)
def test_someone_else_is_mentioned(text):
    assert someone_else_eats(text)


@pytest.mark.parametrize("text", FOR_ME)
def test_nobody_else_is_mentioned(text):
    assert not someone_else_eats(text)


def test_told_already_so_we_do_not_ask(genie, new_user):  # noqa: F811
    user, dosa = new_user(), find(name="Masala Dosa", price=272)["id"]
    turn = genie(user, "my daughter is allergic to peanuts, a dosa for her, you choose", [("add_to_cart", {"dish_id": dosa})],
                 [("preview_order", {})], "Here.")
    assert "preview" in turn.types and LINE not in turn.text


def test_a_new_order_or_chat_asks_again(client, genie, new_user):  # noqa: F811
    user, dosa = new_user(), find(name="Masala Dosa", price=272)["id"]
    buy = [("add_to_cart", {"dish_id": dosa})], [("preview_order", {})], "Here."
    two_rice(genie, user)
    genie(user, "peanuts", [("add_to_cart", {"dish_id": RICE, "quantity": 0})], "OK.")
    for number, chat_id in ((1, None), (2, None), (3, "new")):
        turn = genie(user, "a dosa for my friend, you choose", *buy, chat_id=chat_id)
        assert (LINE in turn.text) == (number > 1) and "already avoiding" not in turn.text
        genie(user, "yes")
        assert len(orders(client, user)) == number and user("view_cart")["extra_allergens"] == []


@pytest.mark.parametrize("with_button", [True, False])
@pytest.mark.parametrize("ai_repeats_it", [True, False])
def test_an_allergy_of_a_guest_ends_with_their_order(client, genie, new_user, with_button, ai_repeats_it):  # noqa: F811
    user, dosa = new_user(), find(name="Masala Dosa", price=272)["id"]
    turn = genie(user, "I'm allergic to soy and my daughter is allergic to peanuts, no eggs today, a dosa for her, you choose",
                 [("add_to_cart", {"dish_id": dosa, "extra_allergens": ["peanut", "soy"]})], [("preview_order", {})], "Here.")
    assert user("view_cart")["extra_allergens"] == ["egg", "peanut", "soy"]
    if with_button:
        preview = next(e["preview"] for e in turn.events if e["type"] == "preview")
        client.post("/api/orders", json={"confirmation_id": preview["confirmation_id"]}, headers=user.headers)
    else:
        genie(user, "yes")
    assert len(orders(client, user)) == 1 and user("view_cart")["extra_allergens"] == ["egg", "soy"]
    extra = {"extra_allergens": ["peanut", "soy"]} if ai_repeats_it else {}
    genie(user, "now a lemon rice just for me, you choose", [("add_to_cart", {"dish_id": RICE, **extra})], [("preview_order", extra)], "Here.")
    genie(user, "yes")
    assert len(orders(client, user)) == 2
    genie(user, "hello", "Hi!", chat_id="new")
    assert user("view_cart")["extra_allergens"] == ["soy"]


def test_my_own_allergy_is_not_an_answer_for_the_others(genie, new_user):  # noqa: F811
    assert LINE in two_rice(genie, new_user(), text="I'm allergic to soy. lemon rice for me and my friend, you choose").text


def test_a_guest_counts_in_a_very_long_chat(genie, new_user):  # noqa: F811
    user = new_user()
    genie(user, "my friend is allergic to peanuts", "Noted.")
    for _ in range(45):
        genie(user, "hello", "Hi!")
    assert user.error("add_to_cart", dish_id=RICE) == "DISH_BLOCKED"


def test_food_left_in_the_cart_keeps_the_guest_safe_in_a_new_chat(genie, new_user):  # noqa: F811
    user, dosa = new_user(), find(name="Masala Dosa", price=272)["id"]
    genie(user, "my friend is allergic to peanuts, a dosa for her, you choose", [("add_to_cart", {"dish_id": dosa})], "Added.")
    genie(user, "hello", "Hi!", chat_id="new")
    assert user("view_cart")["extra_allergens"] == ["peanut"]
    user("add_to_cart", dish_id=dosa, quantity=0)
    genie(user, "hello again", "Hi!")
    assert user("view_cart")["extra_allergens"] == []


OWN = [
    "me and my wife are allergic to peanuts", "my wife and I are allergic to peanuts", "both of us are allergic to peanuts",
    "peanut allergy", "biryani for two, peanut allergy", "she was allergic to peanuts, and I am too",
    "my friend isn't allergic to peanuts, I am", "I'm allergic to peanuts, order for my daughter",
    "order for my daughter, I'm allergic to peanuts", "मुझे मूंगफली से एलर्जी है, दोस्त को नहीं", "everyone here is allergic to peanuts",
    "I can't eat peanuts", "mujhe peanut se allergy hai, friend ko nahi",
]
GUEST = [
    "my wife is allergic to peanuts", "she has a peanut allergy", "order for my daughter, allergic to peanuts",
    "I want lunch for my daughter who is allergic to peanuts", "I'm not allergic to peanuts but my wife is",
    "friend ko peanut se allergy hai, mujhe nahi", "बेटी को मूंगफली से एलर्जी है", "my mom can't eat peanuts",
]


@pytest.mark.parametrize("text", OWN)
def test_unclear_means_it_is_their_own(text):
    assert own_allergies(text) == {"peanut"}


@pytest.mark.parametrize("text", GUEST)
def test_clearly_about_someone_else(text):
    assert of_guests(text) == {"peanut"}


def test_the_mark_of_an_order_is_not_sent_to_the_ai():
    assert to_chat([{"role": "assistant", "content": "Done!", "ordered": True}]) == [{"role": "assistant", "content": "Done!"}]


def test_ordering_with_the_button_ends_the_order_too(client, genie, new_user):  # noqa: F811
    user, dosa = new_user(), find(name="Masala Dosa", price=272)["id"]
    buy = [("add_to_cart", {"dish_id": dosa})], [("preview_order", {})], "Here."
    turn = genie(user, "a dosa for my friend, you choose", *buy)
    preview = next(e["preview"] for e in turn.events if e["type"] == "preview")
    done = client.post("/api/orders", json={"confirmation_id": preview["confirmation_id"]}, headers=user.headers).json()
    assert done["result"] == "placed"
    genie(user, "yes", "Yes to what?")  # the old question is closed
    assert LINE in genie(user, "one for my sister, you choose", *buy).text and len(orders(client, user)) == 1
