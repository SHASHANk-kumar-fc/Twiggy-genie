"""Tests the constraints and the formula alone: every open dish goes in, with no search words."""

from itertools import product

import pytest

from app.core.db import transaction
from app.models import User
from app.services import food_search
from app.services.geo import CITY_CENTRES, eta
from app.services.recommender import Wishes, recommend
from app.services.rules import Limits
from app.services.taste_service import Taste

DIET_OK = {
    "veg": lambda d: d.veg_type == "veg",
    "jain": lambda d: d.veg_type == "veg" and d.jain_friendly,
    "eggetarian": lambda d: d.veg_type in ("veg", "egg"),
    "nonveg": lambda d: True,
}


def person(city="Bengaluru", budget=None):
    lat, lng = CITY_CENTRES[city]
    return User(id="test", city=city, budget=budget, lat=lat, lng=lng)


def limits(diet="nonveg", allergens=(), max_total=None):
    return Limits(frozenset([diet]), frozenset(allergens), max_total)


@pytest.mark.parametrize("city", CITY_CENTRES)
def test_no_dish_ever_breaks_a_constraint(client, city):
    wishes = Wishes(max_price=300, max_eta_minutes=40, min_rating=3.5, min_spice=1)
    user = person(city)
    with transaction() as db:
        dishes = food_search.find(db, city)[0]
        for diet, allergens in product(DIET_OK, [(), ("peanut",), ("dairy", "gluten")]):
            for dish in recommend(dishes, user, limits(diet, allergens), wishes, Taste()).dishes:
                assert DIET_OK[diet](dish) and not set(allergens) & set(dish.allergens)
                assert dish.price <= 300 and dish.rating >= 3.5 and dish.spice_level >= 1
                assert eta(dish, user) <= 40


@pytest.mark.parametrize("budget", [None, 200, 400])
def test_a_dish_that_is_better_in_every_way_never_comes_lower(client, budget):
    user = person(budget=budget)
    with transaction() as db:
        best = recommend(food_search.find(db, user.city)[0], user, limits(), Wishes(), Taste())
        facts = [
            (d.rating, d.restaurant.rating, -eta(d, user), -d.price) for d in best.dishes[:80]
        ]
    for i, lower in enumerate(facts):
        for higher in facts[:i]:
            assert lower == higher or any(a < b for a, b in zip(lower, higher, strict=True))


def test_the_cheaper_dish_wins_only_when_the_scores_are_nearly_equal(client):
    user = person()
    with transaction() as db:
        best = recommend(food_search.find(db, user.city)[0], user, limits("veg"), Wishes(), Taste())
        top = best.dishes[0]
        # Medu Vada and Dabeli are both rated 4.9 here. Medu Vada costs ₹341.
        assert top.rating == 4.9 and top.price < 341
        assert sum(d.rating for d in best.dishes[:10]) / 10 > 4.5


def test_same_question_always_gives_the_same_answer(client):
    user = person(budget=300)
    with transaction() as db:
        dishes = food_search.find(db, user.city)[0]
        lists = [
            [d.id for d in recommend(order, user, limits(), Wishes(), Taste()).dishes]
            for order in (dishes, dishes[::-1])
        ]
    assert lists[0] == lists[1]
