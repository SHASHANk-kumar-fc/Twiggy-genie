"""Chooses which dishes to show, and in what order. It gets dishes and returns dishes,
and never looks at what words the user typed: finding food is the job of `food_search.py`.

1. Constraints: a dish that breaks one is removed.
2. Formula: `ranking.py` gives every dish that is left a score, and the best come first.
"""

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from statistics import median

from app.models import Dish, User
from app.services import ranking, rules
from app.services.geo import eta
from app.services.rules import Limits
from app.services.taste_service import Taste


@dataclass(frozen=True)
class Wishes:
    """What the user asked for, apart from the food itself."""

    veg_only: bool = False
    max_price: int = 0  # 0 means no limit, for all of these
    min_price: int = 0
    price_level: str = ""  # "cheap" or "expensive", when the user names no price
    min_rating: float = 0  # of the dish
    min_restaurant_rating: float = 0
    max_eta_minutes: int = 0
    min_spice: int = 0
    max_spice: int = 0
    sort_by: str = "best"
    sweets_last: bool = False  # for "jain food", nobody expects a dessert first


@dataclass(frozen=True)
class Recommendation:
    dishes: list[Dish]  # best first
    hidden: dict[str, int]  # why dishes were left out, and how many
    based_on: list[str]
    budget: int | None  # the usual budget, if it was used

    def over_budget(self, dish: Dish) -> bool:
        return bool(self.budget and dish.price > self.budget)


def _fits(dish: Dish, user: User, w: Wishes) -> bool:
    return (
        (not w.veg_only or dish.veg_type == "veg")
        and (not w.max_price or dish.price <= w.max_price)
        and dish.price >= w.min_price
        and dish.rating >= w.min_rating
        and dish.restaurant.rating >= w.min_restaurant_rating
        and dish.spice_level >= w.min_spice
        and (not w.max_spice or dish.spice_level <= w.max_spice)
        and (not w.max_eta_minutes or eta(dish, user) <= w.max_eta_minutes)
    )


def recommend(
    dishes: Iterable[Dish], user: User, limits: Limits, wishes: Wishes, taste: Taste
) -> Recommendation:
    allowed, hidden = _apply_constraints(dishes, user, limits, wishes)

    # A limit said in the chat replaces the usual budget from the profile.
    # Asking for something expensive replaces it too. The second yes still applies.
    use_budget = not limits.max_total and wishes.price_level != "expensive"
    budget = user.budget if use_budget else None

    def score(d: Dish) -> float:
        return ranking.score(
            d.rating, d.restaurant.rating, d.price, eta(d, user), budget, wishes.price_level,
            d.restaurant.price_band, taste.match(d), taste.confidence,
        )

    order = {
        "best": lambda d: (-round(score(d) / ranking.TIE), d.price, -score(d)),
        "price": lambda d: (d.price, -d.rating),
        "eta": lambda d: (eta(d, user), -d.rating),
        "rating": lambda d: (-d.rating, d.price),
        "restaurant_rating": lambda d: (-d.restaurant.rating, -d.rating),
    }[wishes.sort_by]
    # The usual budget is a habit, not a rule. Dishes above it are marked and come last.
    # The id comes last, so exact ties never depend on how the database returned them.
    allowed.sort(key=lambda d: (
        bool(budget and d.price > budget),
        wishes.sweets_last and d.restaurant.cuisine == "Desserts",
        *order(d), d.id,
    ))
    allowed, level_note = _apply_price_level(allowed, wishes.price_level)
    return Recommendation(
        allowed, hidden, _based_on(limits, budget, taste) + level_note, budget
    )


def _apply_constraints(
    dishes: Iterable[Dish], user: User, limits: Limits, wishes: Wishes
) -> tuple[list[Dish], dict[str, int]]:
    allowed, hidden = [], Counter()
    for dish in dishes:
        if not _fits(dish, user, wishes):
            continue
        reasons = rules.why_blocked(dish, limits)
        if limits.max_total and dish.price > limits.max_total:
            reasons = [*reasons, f"costs more than the ₹{limits.max_total} limit"]
        hidden.update(reasons)
        if not reasons:
            allowed.append(dish)
    return allowed, dict(hidden)


def _apply_price_level(dishes: list[Dish], level: str) -> tuple[list[Dish], list[str]]:
    """Dish price is a hard filter. "Expensive" keeps the dearer half of what matched and
    "cheap" the cheaper half, so it means the right thing for a dosa or a biryani."""
    if not dishes or not level:
        return dishes, []
    middle = median(d.price for d in dishes)
    if level == "expensive":
        dishes = [d for d in dishes if d.price >= middle]
        return dishes, [f"expensive for this search, ₹{min(d.price for d in dishes)} or more"]
    dishes = [d for d in dishes if d.price <= middle]
    return dishes, [f"cheap for this search, ₹{max(d.price for d in dishes)} or less"]


def _based_on(limits: Limits, budget: int | None, taste: Taste) -> list[str]:
    """What the ranking used, in words the user can check."""
    parts = [f"{diet} diet" for diet in sorted(limits.diets) if diet != "nonveg"]
    parts += [f"no {a.replace('_', ' ')}" for a in sorted(limits.allergens & rules.TRACKED)]
    if limits.max_total:
        parts.append(f"up to ₹{limits.max_total} in total")
    elif budget:
        parts.append(f"your usual ₹{budget} budget")
    if taste.cuisines:
        parts.append("your past orders")
    return parts
