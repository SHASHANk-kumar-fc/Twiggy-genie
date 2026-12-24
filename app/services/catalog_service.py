import re
from collections import Counter
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import TwiggyError
from app.models import Dish, Restaurant, User
from app.schemas.commerce import (
    DishOut,
    MenuResult,
    RestaurantMatch,
    RestaurantOut,
    SearchResult,
)
from app.services import rules
from app.services.geo import travel_minutes
from app.services.rules import Limits

IGNORED_WORDS = {"a", "an", "the", "some", "food", "dish", "please", "for", "with", "and", "of"}


@dataclass(frozen=True)
class Filters:
    query: str = ""
    cuisine: str = ""
    veg_only: bool = False
    max_price: int = 0  # 0 means no limit, for all of these
    min_rating: float = 0
    max_eta_minutes: int = 0
    min_spice: int = 0
    max_spice: int = 0
    sort_by: str = "rating"
    limit: int = 5


def words(text: str) -> set[str]:
    """Lowercase words without a plural s, so 'Biryanis' matches 'biryani'."""
    found = re.findall(r"[a-z]+", text.lower())
    return {w[:-1] if len(w) > 3 and w.endswith("s") else w for w in found}


def eta(dish: Dish, user: User) -> int:
    r = dish.restaurant
    return dish.prep_minutes + travel_minutes(r.lat, r.lng, user.lat, user.lng)


def restaurant_out(r: Restaurant) -> RestaurantOut:
    return RestaurantOut(
        restaurant_id=r.id, name=r.name, city=r.city, cuisine=r.cuisine,
        rating=r.rating, is_open=r.is_open,
    )


def dish_out(dish: Dish, user: User, limits: Limits) -> DishOut:
    reasons = rules.why_blocked(dish, limits)
    return DishOut(
        dish_id=dish.id, name=dish.name, price=dish.price, veg_type=dish.veg_type,
        jain_friendly=dish.jain_friendly, spice_level=dish.spice_level,
        allergens=dish.allergens, rating=dish.rating, eta_minutes=eta(dish, user),
        allowed=not reasons, blocked_because=reasons,
    )


def _matches(dish: Dish, user: User, f: Filters, wanted: set[str]) -> bool:
    r = dish.restaurant
    return (
        wanted <= words(f"{dish.name} {r.name} {r.cuisine}")
        and (not f.cuisine or words(f.cuisine) <= words(r.cuisine))
        and (not f.veg_only or dish.veg_type == "veg")
        and (not f.max_price or dish.price <= f.max_price)
        and dish.rating >= f.min_rating
        and dish.spice_level >= f.min_spice
        and (not f.max_spice or dish.spice_level <= f.max_spice)
        and (not f.max_eta_minutes or eta(dish, user) <= f.max_eta_minutes)
    )


def search(db: Session, user: User, limits: Limits, f: Filters) -> SearchResult:
    wanted = words(f.query) - IGNORED_WORDS
    # "Biryani House 7" also names a restaurant, so keep its number.
    number = re.search(r"\d+", f.query)
    dishes = db.scalars(
        select(Dish).join(Dish.restaurant).where(Restaurant.city == user.city, Restaurant.is_open)
    )
    matches = [
        d for d in dishes
        if _matches(d, user, f, wanted)
        and (number is None or number.group() in re.findall(r"\d+", d.restaurant.name))
    ]
    # "chicken biryani" should not return a chicken bowl from Biryani House,
    # so if any dish name matches fully, keep only those.
    named = [d for d in matches if wanted <= words(d.name)]
    matches = named or matches

    allowed, hidden = [], Counter()
    for dish in matches:
        reasons = rules.why_blocked(dish, limits)
        hidden.update(reasons)
        if not reasons:
            allowed.append(dish)

    order = {
        "price": lambda d: (d.price, -d.rating),
        "eta": lambda d: (eta(d, user), -d.rating),
        "rating": lambda d: (-d.rating, d.price),
    }.get(f.sort_by, lambda d: (-d.rating, d.price))
    allowed.sort(key=order)

    groups: dict[str, list[Dish]] = {}
    for dish in allowed:
        if dish.restaurant_id in groups or len(groups) < f.limit:
            groups.setdefault(dish.restaurant_id, []).append(dish)

    return SearchResult(
        restaurants=[
            RestaurantMatch(
                **restaurant_out(ds[0].restaurant).model_dump(),
                dishes=[dish_out(d, user, limits) for d in ds[:3]],
            )
            for ds in groups.values()
        ],
        dishes_found=len(allowed),
        dishes_hidden=dict(hidden),
        cannot_check=limits.untracked,
    )


def menu(db: Session, user: User, limits: Limits, restaurant_id: str) -> MenuResult:
    restaurant = db.get(Restaurant, restaurant_id.strip().upper())
    if restaurant is None:
        raise TwiggyError(
            "RESTAURANT_NOT_FOUND", "No restaurant has this id. Use search_restaurants.", 404
        )
    dishes = db.scalars(
        select(Dish).where(Dish.restaurant_id == restaurant.id).order_by(Dish.id)
    )
    return MenuResult(
        restaurant=restaurant_out(restaurant),
        dishes=[dish_out(d, user, limits) for d in dishes],
        cannot_check=limits.untracked,
    )
