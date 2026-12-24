import pytest

from app.models import Dish
from app.services.rules import DIETS, TRACKED, Limits, clean_allergens, why_blocked
from tests.data import DISHES, find


def limits(diets=("nonveg",), allergens=()):
    return Limits(frozenset(diets), frozenset(allergens), None)


@pytest.mark.parametrize("diet", DIETS)
def test_every_dish_against_every_diet(diet):
    """Checks both directions: nothing wrong gets in, nothing right is blocked."""
    right = {
        "nonveg": lambda d: True,
        "eggetarian": lambda d: d["veg_type"] != "nonveg",
        "veg": lambda d: d["veg_type"] == "veg",
        "jain": lambda d: d["jain_friendly"],
    }[diet]
    for d in DISHES:
        assert (not why_blocked(Dish(**d), limits([diet]))) == right(d), d


@pytest.mark.parametrize("allergen", sorted(TRACKED))
def test_every_dish_against_every_allergen(allergen):
    for d in DISHES:
        blocked = bool(why_blocked(Dish(**d), limits(allergens=[allergen])))
        assert blocked == (allergen in d["allergens"]), d


def test_everyday_allergy_words():
    assert clean_allergens(["Milk", "Cashews", "peanut allergy"]) == ["dairy", "peanut", "tree_nut"]
    assert clean_allergens(["nuts"]) == ["peanut", "tree_nut"]
    assert clean_allergens(["tree nuts", "tree-nut", "TREE_NUT"]) == ["tree_nut"]
    assert clean_allergens(["eggs", "gluten-free", "none", ""]) == ["egg", "gluten"]


def test_fish_is_not_tracked_so_we_say_so(new_user):
    user = new_user(city="Chennai", allergens=["fish"])
    assert user.error("add_to_cart", dish_id=find(city="Chennai", name="Fish Fry")["id"]) == "DISH_BLOCKED"
    other = user("add_to_cart", dish_id=find(city="Chennai", name="Idli")["id"])
    assert other["cannot_check"] == ["fish"]


def test_missing_allergen_data_is_blocked_not_assumed_safe():
    dish = Dish(**(DISHES[0] | {"allergens": None}))
    assert why_blocked(dish, limits(allergens=["peanut"]))
    assert not why_blocked(dish, limits())


def test_profile_allergen_and_diet_are_enforced(new_user):
    user = new_user(diet="veg", allergens=["peanut"])
    assert user.error("add_to_cart", dish_id=find(has="peanut")["id"]) == "DISH_BLOCKED"
    assert user.error("add_to_cart", dish_id=find(veg_type="nonveg")["id"]) == "DISH_BLOCKED"


def test_allergy_from_search_is_remembered_when_adding(new_user):
    """Test 78: the AI passes the allergy once, then forgets it."""
    user = new_user()
    user("search_restaurants", extra_allergens=["peanuts"])
    assert user.error("add_to_cart", dish_id=find(has="peanut")["id"]) == "DISH_BLOCKED"


def test_allergy_is_remembered_even_when_the_dish_is_refused(new_user):
    user, dish = new_user(), find(has="peanut")
    assert user.error("add_to_cart", dish_id=dish["id"], extra_allergens=["peanut"])
    assert user.error("add_to_cart", dish_id=dish["id"]) == "DISH_BLOCKED"


def test_chat_can_tighten_the_profile_but_never_loosen_it(new_user):
    egg = find(veg_type="egg")
    assert new_user(diet="veg").error(
        "add_to_cart", dish_id=egg["id"], diet="nonveg"
    ) == "DISH_BLOCKED"
    # Eggetarian profile + "I'm Jain today" must pass both.
    user = new_user(diet="eggetarian")
    assert user.error("add_to_cart", dish_id=egg["id"], diet="jain") == "DISH_BLOCKED"
