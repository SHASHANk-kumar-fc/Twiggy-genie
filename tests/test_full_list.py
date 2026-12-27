"""The best five come first. "Show more" brings everything else that fits, and typing is enough to pick one."""

import json
from collections import Counter

import pytest

from app.agent.choice import asks_for_more, by_number
from app.agent import which
from app.agent.llm import to_chat
from tests.data import DISHES, RESTAURANTS, find
from tests.test_genie import genie  # noqa: F401

OPEN = {r["id"]: r["name"] for r in RESTAURANTS.values() if r["city"] == "Bengaluru" and r["is_open"]}


def options_in(turn):
    return next(e["options"] for e in turn.events if e["type"] == "options")


def all_the_rest(genie, user, words="show more"):  # noqa: F811
    """They come in pages of 25."""
    found = []
    while True:
        turn = genie(user, words)
        found += options_in(turn)
        if "**show more**" not in turn.text:
            return found


def should_fit(test):
    return {d["id"] for d in DISHES if d["restaurant_id"] in OPEN and test(d)}


@pytest.mark.parametrize(("text", "args", "test"), [
    ("something spicy", {"spice": "spicy"}, lambda d: d["spice_level"] >= 4),
    ("veg food under 200 each", {"veg_only": True, "max_price": 200}, lambda d: d["veg_type"] == "veg" and d["price"] <= 200),
    ("show me food", {}, lambda d: True),
    ("I'm allergic to dairy, show me food", {}, lambda d: "dairy" not in d["allergens"]),
])
def test_everything_that_fits_is_shown_and_nothing_else(genie, new_user, text, args, test):  # noqa: F811
    user = new_user(city="Bengaluru")
    turn = genie(user, text, [("search_restaurants", args)], "Here you go!")
    best = [o["dish_id"] for o in options_in(turn)]
    assert len(best) == 5 and "show more" in turn.text
    shown = best + [o["dish_id"] for o in all_the_rest(genie, user)]  # there is no script: the AI isn't asked
    assert f"of {len(shown)} that fit" in turn.text
    assert "everything that fits" in genie(user, "more please").text
    assert set(shown) == should_fit(test) and len(shown) == len(set(shown)) > 15


def test_the_ai_and_other_apps_get_a_short_list(genie, new_user):  # noqa: F811
    user = new_user(city="Bengaluru")
    genie(user, "show me food", [("search_restaurants", {})], "Here you go!")
    result = json.loads(genie.requests[-1].messages[-1]["content"])
    assert len(result["restaurants"]) == 5 and all(len(r["dishes"]) <= 3 for r in result["restaurants"])
    assert result == user("search_restaurants")
    genie(user, "hello", "Hi!")
    sent = json.dumps(to_chat(genie.requests[-1].messages))
    assert len(sent) < 15_000 and "that fit. Say **show more**" in sent


def test_when_we_choose_five_are_recommended(genie, new_user):  # noqa: F811
    turn = genie(new_user(city="Bengaluru"), "something spicy, you choose", [("search_restaurants", {"spice": "spicy"})],
                 [("add_to_cart", {"dish_id": find(name="Mysore Masala Dosa")["id"]})], [("preview_order", {})], "I picked one.")
    assert "preview" in turn.types and len(options_in(turn)) == 4


@pytest.mark.parametrize("words", ["number {}", "{}", "the {}th please", "#{}"])
def test_any_dish_can_be_picked_by_typing_its_number(genie, new_user, words):  # noqa: F811
    user = new_user(city="Bengaluru")
    genie(user, "show me everything", [("search_restaurants", {})], "Here!")
    dish = all_the_rest(genie, user)[57 - 6]
    genie(user, "are they open", "Yes.")  # the list is still on the screen
    turn = genie(user, words.format(57), [("add_to_cart", {"dish_id": dish["dish_id"]})], [("preview_order", {})], "Added.")
    assert "preview" in turn.types and user("view_cart")["items"][0]["dish_id"] == dish["dish_id"]
    assert f"Number 57 on the customer's screen is {dish['name']}" in genie.requests[-1].messages[-5]["content"] + str(genie.requests[-1].messages)


def test_a_number_allows_only_that_dish(genie, new_user):  # noqa: F811
    user = new_user(city="Bengaluru")
    genie(user, "show me everything", [("search_restaurants", {})], "Here!")
    genie(user, "number 57", "Which one?")  # not on the screen yet
    assert "Number 57" not in str(genie.requests[-1].messages)
    shown = [None] * 5 + all_the_rest(genie, user, "aur dikhao")
    genie(user, "number 57", [("add_to_cart", {"dish_id": shown[90]["dish_id"]})], "Hm.")
    genie(user, "don't add it, but what is number 57", [("add_to_cart", {"dish_id": shown[56]["dish_id"]})], "Hm.")
    genie(user, "number 57 is too costly", [("add_to_cart", {"dish_id": shown[56]["dish_id"]})], "Hm.")
    assert user("view_cart")["items"] == []


@pytest.mark.parametrize("text", ["under 300", "in 45 minutes", "2 dosas", "for 4 people", "make it 2", "300 rupees", "dosa for 2", "number 999"])
def test_other_numbers_pick_nothing(text):
    assert by_number(text, [["D1", "x", "y", 1]] * 200) == {}


def test_a_new_list_replaces_the_old_one(genie, new_user):  # noqa: F811
    user = new_user(city="Bengaluru")
    genie(user, "show me everything", [("search_restaurants", {})], "Here!")
    genie(user, "show more")
    second = options_in(genie(user, "spicy ones", [("search_restaurants", {"spice": "spicy"})], "Here!"))
    genie(user, "number 30", "Which one?")
    assert "Number 30 on" not in str(genie.requests[-1].messages)
    genie(user, "number 3", "Sure.")
    assert f"Number 3 on the customer's screen is {second[2]['name']} ({second[2]['dish_id']})" in str(genie.requests[-1].messages)


@pytest.mark.parametrize("text", ["show more", "more", "Show me more options please", "show me the rest", "show all", "what else?", "anything else?",
                                  "other options", "aur dikhao", "aur options dikhao", "baaki dikhao", "और दिखाओ", "yes, show more", "show me everything",
                                  "can you show me more?", "any more?", "kuch aur dikhao", "more dishes", "sab dikhao", "do you have more?"])
def test_asks_for_more(text):
    assert asks_for_more(text)


@pytest.mark.parametrize("text", ["show me more spicy ones", "one more", "2 more", "add one more", "make it more spicy", "show me all dosas", "more cheese", "yes",
                                  "all good", "no more", "nothing else", "anything under 200", "something else spicy", "more than 300", "aur ek dosa", "show me dosa",
                                  "is that all", "all of them are too costly", "cancel all", "everything is fine", "remove all", "the other one"])
def test_does_not_ask_for_more(text):
    assert not asks_for_more(text)


def test_an_allergy_said_in_between_counts_for_the_rest(genie, new_user):  # noqa: F811
    user = new_user(city="Bengaluru")
    genie(user, "show me everything", [("search_restaurants", {})], "Here!")
    genie(user, "I'm allergic to dairy", "Noted.")
    rest = {o["dish_id"] for o in options_in(genie(user, "show more"))}
    assert rest and not rest & {d["id"] for d in DISHES if "dairy" in d["allergens"]}


def test_more_after_we_chose(genie, new_user):  # noqa: F811
    user = new_user(city="Bengaluru")
    first = genie(user, "something spicy, you choose", [("search_restaurants", {"spice": "spicy"})],
                  [("add_to_cart", {"dish_id": find(name="Mysore Masala Dosa")["id"]})], [("preview_order", {})], "I picked one.")
    more = options_in(genie(user, "show more"))
    assert not {o["dish_id"] for o in options_in(first)} & {o["dish_id"] for o in more} and len(more) > 20


def test_show_more_without_a_list_goes_to_the_ai(genie, new_user):  # noqa: F811
    assert "More of what" in genie(new_user(), "show more", "More of what?").text


# ---------- "North indian menu, give me 25 dishes" showed five ----------

def ask(genie, new_user, text, reply="Here you go!", **args):  # noqa: F811
    return genie(new_user(city="Bengaluru"), text, [("search_restaurants", args)], reply)


@pytest.mark.parametrize(("text", "count"), [
    ("north indian menu give me 25 dishes", 25), ("show me 12 dishes", 12), ("top 10 dishes", 10), ("give me 3 options", 3), ("fifteen options please", 15),
    ("show me dishes", 5), ("show me food for 25 people", 5), ("dishes under 25 minutes", 5), ("show me dishes from Grill Co 43", 5), ("4 star dishes", 5),
])
def test_the_list_is_as_long_as_they_asked(genie, new_user, text, count):  # noqa: F811
    turn = ask(genie, new_user, text)
    assert len(options_in(turn)) == count and f"the best {count} of" in turn.text


def test_the_rest_and_the_numbers_go_on_after_a_longer_list(genie, new_user):  # noqa: F811
    user = new_user(city="Bengaluru")
    seen = options_in(genie(user, "give me 25 dishes", [("search_restaurants", {})], "Here you go!"))
    genie(user, "number 24", [("add_to_cart", {"dish_id": seen[23]["dish_id"]})], "Added.")
    assert [i["dish_id"] for i in user("view_cart")["items"]] == [seen[23]["dish_id"]]
    user = new_user(city="Bengaluru")
    genie(user, "give me 25 dishes", [("search_restaurants", {})], "Here you go!")
    assert next(e for e in genie(user, "show more").events if e["type"] == "options")["first"] == 26


def test_fewer_than_they_asked_for_is_said(genie, new_user):  # noqa: F811
    turn = ask(genie, new_user, "give me 99 dosa dishes", query="masala dosa")
    assert f"Only {len(options_in(turn))} fit" in turn.text and "show more" not in turn.text


def test_the_ai_does_not_number_the_dishes_itself(genie, new_user):  # noqa: F811
    first = [o for o in options_in(ask(genie, new_user, "show me dishes"))]
    wrong = "\n".join(f"{n}. {o['name']}, {o['restaurant_name']}, ₹{o['price']}" for n, o in enumerate(reversed(first), 1))
    turn = ask(genie, new_user, "show me dishes", f"Here are some options:\n\n{wrong}\n\nWhich one would you like?")
    assert "1. " not in turn.text and "Here are some options:" in turn.text and "Which one would you like?" in turn.text
    assert len(options_in(ask(genie, new_user, "show me dishes", wrong))) == 5  # nothing but a list


# ---------- Typing a dish's name did nothing: the AI only searched again ----------

SCREEN = [["A", "Jeera Rice (Large)", "Tadka Cafe 73", 341], ["B", "Rogan Josh", "Tadka Cafe 73", 272], ["C", "Aloo Paratha (Combo)", "Dosa Co 25", 341],
          ["D", "Aloo Paratha", "Tadka Cafe 73", 272], ["E", "Dal Fry", "Grill Co 43", 200], ["F", "Dal Fry (Large)", "Dosa Co 25", 210]]


@pytest.mark.parametrize(("text", "place", "dishes"), [
    ("Jeera Rice", "Tadka Cafe 73", "A"), ("jeera rice (large)", None, "A"), ("add the jeera rice too please", None, "A"), ("and rogan josh also", None, "B"),
    ("rogan josh to my cart", None, "B"), ("Aloo Paratha", "Tadka Cafe 73", "D"), ("ek jeera rice", None, "A"), ("2 jeera rice", None, "A"), ("order 10 rogan josh", None, "B"),
    # More than one fits: they are asked.
    ("aloo paratha", None, "CD"), ("aloo paratha combo", None, "C"), ("aloo paratha from dosa co", None, "C"), ("dal fry", None, "EF"), ("dal fry 210", None, "F"), ("large dal fry", None, "F"),
    # Not only a dish: the AI reads it.
    ("no rogan josh", None, ""), ("is jeera rice spicy?", None, ""), ("rice", None, ""), ("remove rogan josh", None, ""), ("rogan josh without onion", None, ""),
    ("jeera rice and rogan josh", None, ""), ("allergic to rogan josh", None, ""), ("show me jeera rice", None, ""),
])
def test_a_message_that_is_only_a_dish_on_the_screen(text, place, dishes):
    same = which.same_dish(text, SCREEN)
    fits = which.narrow(text, same, place) if same and which.only_names_a_dish(text, same) else []
    assert "".join(d[0] for d in fits) == dishes


def test_a_typed_name_is_added_next_to_the_first_dish(genie, new_user):  # noqa: F811
    user = new_user(city="Bengaluru")
    seen = options_in(genie(user, "give me 90 dishes", [("search_restaurants", {})], "Here you go!"))
    place = next(o["restaurant_name"] for o in seen if sum(o["restaurant_name"] == x["restaurant_name"] for x in seen) > 2)
    one, two = [o for o in seen if o["restaurant_name"] == place][:2]
    for dish in (one, two):  # there is no script: the AI isn't asked
        turn = genie(user, f"{dish['name']} from {place}")
        assert "preview" in turn.types and f"Added {dish['name']} from {place}." in turn.text
    assert {(i["dish_id"], i["quantity"]) for i in user("view_cart")["items"]} == {(one["dish_id"], 1), (two["dish_id"], 1)}
    other = next(o for o in seen if o["restaurant_name"] != place)
    genie(user, f"{other['name']} from {other['restaurant_name']}", [("add_to_cart", {"dish_id": other["dish_id"], "replace_cart": True})], "Shall I replace your cart?")
    assert len(user("view_cart")["items"]) == 2  # another restaurant is still asked about first


def test_a_typed_name_never_gets_past_an_allergy(genie, new_user):  # noqa: F811
    user = new_user(city="Bengaluru")
    seen = options_in(genie(user, "give me 90 dishes", [("search_restaurants", {})], "Here you go!"))
    dish = next(o for o in seen if "dairy" in next(d for d in DISHES if d["id"] == o["dish_id"])["allergens"])
    genie(user, "I'm allergic to dairy", "OK.")
    genie(user, f"{dish['name']} from {dish['restaurant_name']}", "That one has dairy.")
    assert user("view_cart")["items"] == []


# ---------- "North indian menu give me 25 dishes" with food from Tadka Cafe 73 in the cart: all 25 were from there ----------

TADKA = next(r for r in RESTAURANTS.values() if r["name"] == "Tadka Cafe 73")
NORTH = [("search_restaurants", {"cuisine": "North Indian"})]
MENU = [("get_menu", {"restaurant_id": TADKA["id"]})]


def places(turn):
    return Counter(o["restaurant_name"] for o in options_in(turn))


@pytest.mark.parametrize("calls", [
    [NORTH, MENU], [MENU, NORTH], [NORTH], [[("search_restaurants", {"cuisine": "North Indian", "restaurant_name": "Tadka Cafe 73"})]],
])
def test_a_kind_of_food_is_from_every_restaurant(genie, new_user, calls):  # noqa: F811
    user = new_user(city="Bengaluru")
    user("add_to_cart", dish_id=next(d["id"] for d in DISHES if d["restaurant_id"] == TADKA["id"] and not d["allergens"]))
    turn = genie(user, "north indian menu give me 25 dishes", *calls, "Here you go!")
    assert len(places(turn)) == 5 and set(places(turn).values()) == {5}


@pytest.mark.parametrize("text", ["show me the menu of Tadka Cafe 73", "north indian dishes from tadka cafe", "tadka caffe menu, 25 dishes", "show me their north indian menu", "what else do they have", "north indian from the same place"])
def test_one_restaurant_if_they_ask_for_it(genie, new_user, text):  # noqa: F811
    turn = genie(new_user(city="Bengaluru"), text, MENU, "Here you go!")
    assert set(places(turn)) == {"Tadka Cafe 73"}
    stars = [o["rating"] for o in options_in(turn)]
    assert stars[0] == max(stars) >= 4.5


def test_the_cheapest_are_not_pushed_down_by_taking_turns(genie, new_user):  # noqa: F811
    turn = genie(new_user(city="Bengaluru"), "cheapest north indian, show 25 dishes", [("search_restaurants", {"cuisine": "North Indian", "sort_by": "price"})], "Here!")
    prices = [o["price"] for o in options_in(turn)][10:]
    assert prices == sorted(prices)


# ---------- "Here are the top options!", three times, and no dish on the screen: the AI never searched ----------

EXPRESS = next(r["name"] for r in RESTAURANTS.values() if r["name"] == "Biryani Express 31")
ITS_FOOD = [("search_restaurants", {"restaurant_name": EXPRESS})]


def test_a_promise_without_a_search_is_followed_by_one(genie, new_user):  # noqa: F811
    turn = genie(new_user(city="Bengaluru"), "give me 35 best dishes from biryani express",
                 "Biryani Express has 25 dishes available on its menu. Here are the top options you can choose from!", ITS_FOOD, "Enjoy!")
    assert set(places(turn)) == {EXPRESS} and "fit, so these are all of them" in turn.text


def test_a_list_from_memory_is_not_numbered_and_the_cards_come(genie, new_user):  # noqa: F811
    user = new_user(city="Bengaluru")
    seen = options_in(genie(user, "show me sweets", [("search_restaurants", {"cuisine": "Desserts"})], "Here!"))
    listed = "\n".join(f"{n}. {o['name']} – ₹{o['price']}" for n, o in enumerate(reversed(seen), 1))
    reply = f"Here are the top dishes:\n\n{listed}\n\nLet me know!"
    turn = genie(user, "which dishes are under 200", reply, reply)  # it doesn't search the second time either
    assert "1. " not in turn.text and [o["dish_id"] for o in options_in(turn)] == [o["dish_id"] for o in seen]


@pytest.mark.parametrize(("text", "count"), [("where are the options?", 5), ("show me all 25 dishes", 25), ("I can't see the dishes", 5), ("show me the list again", 5)])
def test_the_list_can_be_shown_again_without_the_ai(genie, new_user, text, count):  # noqa: F811
    user = new_user(city="Bengaluru")
    first = options_in(genie(user, "show me food", [("search_restaurants", {})], "Here!"))
    again = genie(user, text)  # there is no script
    assert len(options_in(again)) == count and options_in(again)[:5] == first
    picked = genie(user, f"{first[2]['name']} from {first[2]['restaurant_name']}")
    assert "preview" in picked.types


def test_a_question_back_is_left_alone(genie, new_user):  # noqa: F811
    turn = genie(new_user(city="Bengaluru"), "something nice", "Here are some ideas: North Indian, Chinese or a biryani. Which one would you like?")
    assert "options" not in turn.types


# ---------- "Find all 25 restaurant near me" showed five ----------

def lines_of(turn):
    return [line for line in turn.text.splitlines() if line.startswith("•")]


@pytest.mark.parametrize(("text", "args", "count"), [
    ("find all 25 restaurant near me", {"sort_by": "restaurant_rating"}, 18), ("show me all restaurants", {"sort_by": "best"}, 18),
    ("top 10 restaurants", {"sort_by": "restaurant_rating"}, 10), ("restaurants near me", {"sort_by": "restaurant_rating"}, 5),
    ("list 7 good places", {}, 7),
])
def test_as_many_restaurants_as_they_asked_for(genie, new_user, text, args, count):  # noqa: F811
    turn = genie(new_user(city="Bengaluru"), text, [("search_restaurants", args)])  # the AI isn't asked again
    assert len(lines_of(turn)) == count and "18 restaurants" in turn.text and "options" not in turn.types
    assert ("These are all 18" in turn.text) == (count == 18)
    minutes = [int(line.rsplit("from ", 1)[1].split()[0]) for line in lines_of(turn)]
    assert "near" not in text or minutes == sorted(minutes)


def test_a_question_about_one_restaurant_is_for_the_ai(genie, new_user):  # noqa: F811
    turn = genie(new_user(city="Bengaluru"), "which restaurant is the best?", [("search_restaurants", {"sort_by": "restaurant_rating"})], "Chaat Hub 1 is rated 4.7.")
    assert turn.text == "Chaat Hub 1 is rated 4.7." and not lines_of(turn)


def test_the_number_after_the_word_and_a_misspelled_restaurant(genie, new_user):  # noqa: F811
    assert len(options_in(ask(genie, new_user, "show dishes 13 from menu"))) == 13
    turn = genie(new_user(city="Bengaluru"), "show all resturants then", [("search_restaurants", {"sort_by": "restaurant_rating"})])
    assert len(lines_of(turn)) == 18


# ---------- "Show me all dishes": five, the real number, and all of them only after a yes ----------

def all_open(**more):
    return len(should_fit(lambda d: all(a not in d["allergens"] for a in more.get("allergens", ()))))


@pytest.mark.parametrize("yes", ["yes", "yes show me", "haan dikhao", "ok", "show all", "show me all dishes"])
def test_all_dishes_are_shown_after_a_yes(genie, new_user, yes):  # noqa: F811
    user = new_user(city="Bengaluru")
    turn = genie(user, "show me all dishes")  # none of this asks the AI
    count = all_open()
    assert len(options_in(turn)) == 5 and f"There are {count} dishes from 18 restaurants" in turn.text and turn.text.strip().endswith("?")
    after = genie(user, yes)
    assert len(options_in(after)) == count and f"{count} dishes" in after.text and "order" not in after.types


def test_no_means_no_and_a_new_wish_goes_to_the_ai(genie, new_user):  # noqa: F811
    user = new_user(city="Bengaluru")
    genie(user, "show me all dishes")
    assert "options" not in genie(user, "no thanks").types
    genie(user, "show me all dishes")
    turn = genie(user, "no, show me masala dosa", [("search_restaurants", {"query": "masala dosa"})], "Here!")
    assert "Masala Dosa" in options_in(turn)[0]["name"]


def test_an_allergy_counts_in_the_number(genie, new_user):  # noqa: F811
    user = new_user(city="Bengaluru", allergens=["dairy"])
    count = all_open(allergens=["dairy"])
    assert count < all_open() and f"There are {count} dishes" in genie(user, "show me all dishes").text
    assert len(options_in(genie(user, "yes"))) == count


def test_all_dishes_after_another_list_is_the_whole_city(genie, new_user):  # noqa: F811
    user = new_user(city="Bengaluru")
    first = options_in(genie(user, "show me masala dosa", [("search_restaurants", {"query": "masala dosa"})], "Here!"))
    turn = genie(user, "show me all dishes")
    assert "options" not in turn.types and f"{all_open()} dishes" in turn.text and "show more" in turn.text
    more = genie(user, "show more")
    assert 0 < len(options_in(more)) < 20 and options_in(more)[0]["dish_id"] != first[0]["dish_id"]
    genie(user, "show me all dishes")
    assert len(options_in(genie(user, "yes"))) == all_open()


def test_all_of_one_kind(genie, new_user):  # noqa: F811
    user = new_user(city="Bengaluru")
    turn = genie(user, "show me all north indian dishes", [("search_restaurants", {"cuisine": "North Indian"})], "Here!")
    assert len(options_in(turn)) == 5 and "There are 125 dishes from 5 restaurants" in turn.text
    assert len(options_in(genie(user, "yes"))) == 125
    small = ask(genie, new_user, "show me all masala dosa dishes", query="masala dosa")
    assert 5 < len(options_in(small)) <= 25 and "Do you want" not in small.text


def test_a_yes_to_the_list_never_places_an_order(client, genie, new_user):  # noqa: F811
    user = new_user(city="Bengaluru")
    user("add_to_cart", dish_id=next(d["id"] for d in DISHES if d["restaurant_id"] in OPEN))
    client.post("/api/orders/preview", headers=user.headers)
    genie(user, "show me all dishes")
    assert "options" in genie(user, "yes").types
    assert client.get("/api/orders", headers=user.headers).json() == []
