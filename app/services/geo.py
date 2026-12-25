import math

from app.models import Dish, User

CITY_CENTRES = {
    "Bengaluru": (12.968, 77.587),
    "Mumbai": (19.059, 72.878),
    "Delhi": (28.623, 77.215),
    "Hyderabad": (17.389, 78.480),
    "Pune": (18.512, 73.875),
    "Chennai": (13.069, 80.275),
}
OLD_NAMES = {"bangalore": "Bengaluru", "bombay": "Mumbai", "new delhi": "Delhi", "madras": "Chennai"}
SPEED_KMH = 25  # our assumption for a scooter in city traffic


def find_city(name: str) -> str | None:
    key = name.strip().lower()
    return OLD_NAMES.get(key) or next((c for c in CITY_CENTRES if c.lower() == key), None)


def distance_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Straight-line distance over the curve of the Earth (haversine)."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(a))


def travel_minutes(lat1: float, lng1: float, lat2: float, lng2: float) -> int:
    return math.ceil(distance_km(lat1, lng1, lat2, lng2) / SPEED_KMH * 60)


def eta(dish: Dish, user: User) -> int:
    """Minutes until delivery: cooking time plus travel."""
    r = dish.restaurant
    return dish.prep_minutes + travel_minutes(r.lat, r.lng, user.lat, user.lng)
