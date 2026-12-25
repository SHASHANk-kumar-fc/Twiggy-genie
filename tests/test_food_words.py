"""What everyday words in a search mean, checked against the dataset."""

import pytest

from app.agent import language
from app.services.food_search import SNACKS, SWEETS, understand
from tests.data import DISHES, RESTAURANTS
from tests.test_search_and_cart import dishes

BY_ID = {d["id"]: d for d in DISHES}


def base(dish):
    return dish["name"].split(" (")[0]


@pytest.mark.parametrize(("query", "test"), [
    ("spicy", lambda d: d["spice_level"] >= 4),
    ("kuch teekha", lambda d: d["spice_level"] >= 4),
    ("something not spicy", lambda d: d["spice_level"] <= 2),
    ("less spicy paneer", lambda d: d["spice_level"] <= 2 and "Paneer" in d["name"]),
    ("vegetarian dinner", lambda d: d["veg_type"] == "veg" and base(d) not in SWEETS | SNACKS),
    ("non-veg lunch", lambda d: d["veg_type"] == "nonveg"),
    ("jain food", lambda d: d["jain_friendly"]),
    ("gluten free", lambda d: "gluten" not in d["allergens"]),
    ("dinner without dairy", lambda d: "dairy" not in d["allergens"]),
    ("no peanuts", lambda d: "peanut" not in d["allergens"]),
    ("kuch meetha", lambda d: base(d) in SWEETS),
    ("snacks", lambda d: base(d) in SNACKS),
    ("dosa under 300", lambda d: "Dosa" in d["name"] and d["price"] <= 300),
    ("dosa 300 ke andar", lambda d: "Dosa" in d["name"] and d["price"] <= 300),
])
def test_words_find_the_right_food(new_user, query, test):
    found = dishes(new_user()("search_restaurants", query=query, limit=20))
    assert found, f"nothing found for {query!r}"
    assert all(test(BY_ID[d["dish_id"]]) for d in found)


def test_time_and_price_are_read_from_the_query(new_user):
    found = dishes(new_user()("search_restaurants", query="veg food in 30 minutes under ₹250"))
    assert found and all(d["eta_minutes"] <= 30 and d["price"] <= 250 for d in found)


def test_light_jain_lunch(new_user):
    found = dishes(new_user(city="Mumbai")("search_restaurants", query="light jain lunch"))
    assert found and {base(d) for d in found} <= {"Idli Sambar", "Millet Khichdi", "Quinoa Salad", "Rava Upma"}


def test_a_restaurant_name_is_not_read_as_a_wish(new_user):
    result = new_user()("search_restaurants", query="Sweet Corner 85")
    assert [r["name"] for r in result["restaurants"]] == ["Sweet Corner 85"]


def test_a_whole_sentence_is_understood(new_user):
    """Other assistants may send what the user typed, word for word."""
    result = new_user(city="Mumbai")("search_restaurants", query="chicken biryani for two")
    assert dishes(result) and all("Chicken Biryani" in d["name"] for d in dishes(result))
    assert result["unknown_words"] == ["two"]
    result = new_user(city="Delhi")("search_restaurants", query="chicken biryani for two")
    assert dishes(result) == [] and "Delhi has this: biryani chicken" in result["note"]
    result = new_user()("search_restaurants", query="order something spicy under 300 that arrives "
                        "in 30 minutes, no peanuts, I am vegetarian")
    assert dishes(result)
    for d in dishes(result):
        assert d["spice_level"] >= 4 and d["price"] <= 300 and d["eta_minutes"] <= 30
        assert d["veg_type"] == "veg" and "peanut" not in d["allergens"]
    chinese = new_user()("search_restaurants", query="chinese food, I am allergic to soy")
    assert dishes(chinese) == [] and "allergies rule out every dish" in chinese["note"]


@pytest.mark.parametrize("word", ["pizza", "fiery", "crispy", "तीखा"])
def test_an_unknown_word_never_returns_everything(new_user, word):
    result = new_user()("search_restaurants", query=word)
    assert dishes(result) == [] and result["unknown_words"] == [word]
    assert "If a field fits" in result["note"] and result["dishes_here"]


def test_an_unknown_word_next_to_a_known_one_is_reported(new_user):
    result = new_user()("search_restaurants", query="fiery dosa")
    assert all("Dosa" in d["name"] for d in dishes(result)) and result["unknown_words"] == ["fiery"]


def test_a_restaurant_called_sweet_is_not_a_dessert(new_user):
    """Sweet Corner 85 sells South Indian food."""
    user = new_user()
    for search in (
        {"restaurant_name": "Sweet Corner 85", "spice": "spicy"},
        {"query": "something spicy from Sweet Corner 85"},
        {"query": "spicy", "restaurant_name": "sweet corner"},
    ):
        result = user("search_restaurants", **search)
        assert dishes(result) and all(d["spice_level"] >= 4 for d in dishes(result))
        assert {r["name"] for r in result["restaurants"]} == {"Sweet Corner 85"}
    result = user("search_restaurants", restaurant_name="Sweet Corner 85", food_type="dessert")
    assert dishes(result) == [] and "Sweet Corner 85 does not have this: dessert" in result["note"]


@pytest.mark.parametrize("search", [
    {"restaurant_name": "Teekha", "food_type": "dessert"},
    {"query": "Spice House 7, whatever they recommend"},
    {"query": "Biryani Express 99"},
])
def test_a_restaurant_that_is_not_there(new_user, search):
    result = new_user()("search_restaurants", **search)
    assert dishes(result) == [] and "is called" in result["note"]


@pytest.mark.parametrize(("food_type", "test"), [
    ("dessert", lambda d: base(d) in SWEETS),
    ("snack", lambda d: base(d) in SNACKS),
    ("meal", lambda d: base(d) not in SWEETS | SNACKS),
])
def test_food_type(new_user, food_type, test):
    found = dishes(new_user()("search_restaurants", food_type=food_type, limit=20))
    assert found and all(test(d) for d in found)


def test_the_menu_only_lists_what_this_user_can_order(new_user):
    user = new_user(city="Pune", diet="veg", allergens=["dairy"])
    result = user("search_restaurants", query="warm and comforting", extra_allergens=["soy"])
    expected = {
        base(d) for d in DISHES
        if RESTAURANTS[d["restaurant_id"]]["city"] == "Pune"
        and RESTAURANTS[d["restaurant_id"]]["is_open"]
        and d["veg_type"] == "veg" and not {"dairy", "soy"} & set(d["allergens"])
    }
    assert set(result["dishes_here"]) == expected and expected
    assert dishes(result) == []


def test_the_menu_is_only_sent_when_a_search_goes_wrong(new_user):
    assert new_user()("search_restaurants", query="dosa")["dishes_here"] == []
    assert new_user(city="Delhi")("search_restaurants", query="biryani")["dishes_here"]


def test_dishes_chosen_from_the_menu(new_user):
    user = new_user()
    menu = user("search_restaurants", query="for a rainy day")["dishes_here"]
    chosen = [name for name in menu if name in ("Dal Makhani", "Idli Sambar", "Pav Bhaji")]
    assert len(chosen) == 3
    result = user("search_restaurants", dish_names=chosen, limit=20, max_price=300)
    assert {base(d) for d in dishes(result)} == set(chosen)
    assert all(d["price"] <= 300 for d in dishes(result))
    result = user("search_restaurants", dish_names=["Dal Tadka"])
    assert dishes(result) == [] and result["unknown_words"] == ["dal tadka"]


@pytest.mark.parametrize(("spice", "test"), [
    ("spicy", lambda level: level >= 4), ("mild", lambda level: level <= 2),
])
def test_spice_is_one_field(new_user, spice, test):
    found = dishes(new_user()("search_restaurants", spice=spice, limit=20))
    assert found and all(test(d["spice_level"]) for d in found)


def test_a_wrong_food_type_is_refused(new_user):
    call = {"name": "search_restaurants", "arguments": {"food_type": "fiery"}}
    assert new_user().raw("tools/call", call)["isError"]


def test_a_dish_word_never_matches_a_restaurant_name(new_user):
    """Delhi has places called "Biryani ..." and "Dosa ...", but no biryani and no dosa."""
    for query in ("biryani", "chicken biryani", "dosa"):
        assert dishes(new_user(city="Delhi")("search_restaurants", query=query)) == []


def test_words_never_loosen_the_profile_or_a_filter(new_user):
    user = new_user(diet="jain", allergens=["gluten"])
    found = dishes(user("search_restaurants", query="non veg food without soy", limit=20))
    assert found == []
    found = dishes(user("search_restaurants", query="food under 900", max_price=200, limit=20))
    assert all(d["price"] <= 200 and d["jain_friendly"] and "gluten" not in d["allergens"] for d in found)


def test_an_allergen_we_do_not_track_is_reported(new_user):
    assert new_user()("search_restaurants", query="curry without onion")["cannot_check"] == ["onion"]


def test_dessert_is_not_the_first_answer_to_jain_food(new_user):
    found = new_user(diet="jain")("search_restaurants", limit=20)
    first = min(dishes(found), key=lambda d: d["rank"])
    assert base(first) not in SWEETS


@pytest.mark.parametrize(("profile", "search", "said"), [
    ({"city": "Mumbai"}, {"query": "dessert"}, "No open restaurant in Mumbai has this: dessert"),
    ({"city": "Pune", "allergens": ["soy"]}, {"query": "chinese"}, "allergies rule out every dish"),
    ({"diet": "veg"}, {"cuisine": "South Indian", "max_price": 200}, "The cheapest is Lemon Rice"),
])
def test_an_empty_search_says_why(new_user, profile, search, said):
    result = new_user(**profile)("search_restaurants", **search)
    assert result["restaurants"] == [] and said in result["note"]


def test_nothing_is_added_that_was_not_said():
    asked = understand("paneer butter masala")
    assert asked.names == {"paneer", "butter", "masala"}
    assert not (asked.kinds or asked.diets or asked.allergens or asked.min_spice or asked.max_price)


@pytest.mark.parametrize(("messages", "expected"), [
    (["chicken biryani for two"], "English"),
    (["kuch teekha khana hai, 300 ke andar"], "Hinglish"),
    (["kuch meetha chahiye", "2"], "Hinglish"),
    (["kuch meetha chahiye", "show me something else please"], "English"),
    (["something nice"], "English"),
    (["do you have masala dosa"], "English"),
    (["मुझे डोसा चाहिए"], "the customer's language and script"),
])
def test_language(messages, expected):
    assert language.of(messages) == expected
