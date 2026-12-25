"""Puts dishes in order. Diet, allergies, stated prices and times are not here:
those are hard filters, and a dish that fails one never reaches this file.

The weights are our own judgement, not measured values."""

import math

DISH, RESTAURANT, PRICE, TIME = 0.45, 0.20, 0.20, 0.15
TASTE = 0.25  # at full confidence, after many orders
PRICE_BAND = 0.10  # only when the user says cheap or expensive
# Ratings are not exact enough to separate 0.86 from 0.84. In a tie, the cheaper dish wins.
TIE = 0.05


def quality(rating: float) -> float:
    """Ratings in our data run from 3.0 to 4.9. Dividing by 5 would squeeze them together."""
    return min(1.0, max(0.0, (rating - 3) / 2))


def price_fit(price: int, budget: int) -> float:
    """1 within the budget, then half for every 15% above it. Cheaper is not better."""
    return 1.0 if price <= budget else 0.5 ** ((price / budget - 1) / 0.15)


def time_fit(minutes: int) -> float:
    """Close to 1 up to about 30 minutes, 0.5 at 45, and low after an hour."""
    return 1 / (1 + math.exp((minutes - 45) / 8))


def band_fit(price_band: int, price_level: str) -> float:
    return (3 - price_band if price_level == "cheap" else price_band - 1) / 2


def score(
    dish_rating: float, restaurant_rating: float, price: int, minutes: int,
    budget: int | None = None, price_level: str = "", price_band: int = 2,
    taste_match: float = 0, taste_confidence: float = 0,
) -> float:
    """From 0 to 1. A part that doesn't apply is left out, with its weight."""
    parts = [
        (DISH, quality(dish_rating)),
        (RESTAURANT, quality(restaurant_rating)),
        (TIME, time_fit(minutes)),
        (TASTE * taste_confidence, taste_match),
    ]
    if budget:
        parts.append((PRICE, price_fit(price, budget)))
    if price_level:
        parts.append((PRICE_BAND, band_fit(price_band, price_level)))
    return sum(weight * value for weight, value in parts) / sum(weight for weight, _ in parts)
