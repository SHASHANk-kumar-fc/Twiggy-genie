from collections.abc import Callable, Iterable
from dataclasses import replace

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
from app.services import food_search, recommender, rules, taste_service
from app.services.food_search import Asked
from app.services.geo import eta
from app.services.recommender import Wishes
from app.services.rules import Limits
from app.services.taste_service import Taste


def restaurant_out(r: Restaurant) -> RestaurantOut:
    return RestaurantOut(
        restaurant_id=r.id, name=r.name, city=r.city, cuisine=r.cuisine,
        rating=r.rating, price_band=r.price_band, is_open=r.is_open,
    )


def dish_out(dish: Dish, user: User, limits: Limits) -> DishOut:
    reasons = rules.why_blocked(dish, limits)
    if dish.restaurant.city != user.city:
        reasons.append(f"is in {dish.restaurant.city}, not in {user.city}")
    if not dish.restaurant.is_open:
        reasons.append("can't be ordered now, because the restaurant is closed")
    return DishOut(
        dish_id=dish.id, name=dish.name, price=dish.price, veg_type=dish.veg_type,
        jain_friendly=dish.jain_friendly, spice_level=dish.spice_level,
        allergens=dish.allergens, rating=dish.rating, eta_minutes=eta(dish, user),
        allowed=not reasons, blocked_because=reasons,
    )


def search(
    db: Session, user: User, limits: Limits, query: str, cuisine: str, wishes: Wishes, limit: int,
    restaurant_name: str = "", food_type: str = "", dish_names: Iterable[str] = (), most_each: int = 3,
) -> SearchResult:
    found, asked = food_search.find(
        db, user.city, query, cuisine, restaurant_name, food_type, dish_names
    )
    typed_wishes = wishes
    limits = asked.add_to_limits(limits)
    wishes = asked.add_to_wishes(wishes)
    taste = taste_service.learn(db, user)
    # "Jain food" should not start with a dessert, unless this user often orders them.
    named = asked.names or asked.kinds or cuisine or asked.place or asked.dish_names
    if wishes.sort_by == "best" and not named and "Desserts" not in taste.cuisines:
        wishes = replace(wishes, sweets_last=True)
    best = recommender.recommend(found, user, limits, wishes, taste)

    rank = {d.id: n for n, d in enumerate(best.dishes, 1)}
    groups: dict[str, list[Dish]] = {}
    for dish in best.dishes:
        if dish.restaurant_id in groups or len(groups) < limit:
            groups.setdefault(dish.restaurant_id, []).append(dish)

    def shown(dish: Dish) -> DishOut:
        extra = {
            "your_taste": taste.reason(dish),
            "over_usual_budget": best.over_budget(dish),
            "rank": rank[dish.id],
        }
        return dish_out(dish, user, limits).model_copy(update=extra)

    return SearchResult(
        restaurants=[
            RestaurantMatch(
                **restaurant_out(dishes[0].restaurant).model_dump(),
                dishes=[shown(d) for d in dishes[:most_each]],
            )
            for dishes in groups.values()
        ],
        dishes_found=len(best.dishes),
        dishes_hidden=best.hidden,
        cannot_check=limits.untracked,
        based_on=best.based_on,
        unknown_words=sorted(asked.unknown),
        dishes_here=(
            _dishes_here(db, user, limits, typed_wishes) if asked.unknown or not best.dishes else []
        ),
        note=_note(db, user, limits, asked, found, bool(best.dishes), closed_only=lambda: bool(food_search.find(
            db, user.city, query, cuisine, restaurant_name, food_type, dish_names, closed_too=True)[0])),
    )


def _dishes_here(db: Session, user: User, limits: Limits, wishes: Wishes) -> list[str]:
    """The kinds of dishes this user can order now. The AI knows that khichdi suits a rainy
    day, but not that we sell it."""
    everything, _ = food_search.find(db, user.city)
    fits = recommender.recommend(everything, user, limits, wishes, Taste())
    return sorted({food_search.base_name(d) for d in fits.dishes})


UNKNOWN_WORDS = (
    "We don't know these words: {}. If a field fits (spice, food_type, cuisine, restaurant_name, "
    "price_level), search again with it. If one is a dish, tell the user we don't have it. If they "
    "describe a mood or a quality, choose up to 4 dishes from dishes_here that suit it, search again "
    "with dish_names, and say it is your suggestion, because our data can't confirm it."
)


def _note(
    db: Session, user: User, limits: Limits, asked: Asked, found: list[Dish], any_left: bool, closed_only: Callable[[], bool],
) -> str:
    """Tells the AI what went wrong, so it can fix the search or answer the user."""
    notes = []
    if asked.unknown:
        notes.append(UNKNOWN_WORDS.format(", ".join(sorted(asked.unknown))))
    if not any_left and not asked.understood_nothing:
        notes.append(_why_nothing(db, user, limits, asked, found, closed_only))
    return " ".join(notes)


def _why_nothing(
    db: Session, user: User, limits: Limits, asked: Asked, found: list[Dish], closed_only: Callable[[], bool],
) -> str:
    if asked.place and not asked.place_is_open:
        return (
            f"No open restaurant in {user.city} is called '{asked.place}'. Tell the user, and offer "
            "to search for the food in other restaurants."
        )
    if not found:
        open_here = food_search.open_cuisines(db, user.city)
        food = " ".join(sorted(asked.names | asked.kinds)) or asked.cuisine or "non-veg food"
        where = asked.place or f"No open restaurant in {user.city}"
        return (
            f"{where} {'does not have' if asked.place else 'has'} this: {food}. "
            f"{'It is only closed now' if closed_only() else f'Nobody in {user.city} sells it, so do not say that it is only missing now'}. "
            f"Tell the user, and offer something else. Open here: {', '.join(open_here)}."
        )
    # Everything except the diet and allergies is dropped, to see how close we can get.
    rules_only = replace(limits, max_total=None)
    can_eat = recommender.recommend(found, user, rules_only, Wishes(sort_by="price"), Taste())
    if not can_eat.dishes:
        return (
            f"{user.city} has this food, but the user's diet or allergies rule out every dish. "
            "Tell the user why, then search again without this food and offer what it finds."
        )
    d = can_eat.dishes[0]
    return (
        f"{user.city} has this food, but nothing fits every limit. Tell the user which limit is "
        f"the problem. The cheapest is {d.name} from {d.restaurant.name}: ₹{d.price}, "
        f"spice {d.spice_level} of 5, {eta(d, user)} minutes. Don't drop a limit without saying so."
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
