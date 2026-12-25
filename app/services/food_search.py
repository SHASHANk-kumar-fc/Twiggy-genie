"""Finds the dishes a search asks for. It knows nothing about ratings: `recommender.py`
decides which of these dishes are shown, and in what order.

The AI understands the sentence and fills in separate fields: restaurant_name, food_type,
cuisine and so on. So "something sweet from the restaurant Teekha" is never read as spicy.

`query` should only hold a dish or an ingredient. If an assistant sends a whole sentence there
anyway, `understand` reads the common words. Words it doesn't know are reported, not guessed.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass, field, replace

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Dish, Restaurant
from app.services import rules
from app.services.recommender import Wishes
from app.services.rules import Limits

IGNORED_WORDS = {
    "a", "an", "the", "some", "something", "food", "dish", "item", "option", "please", "for",
    "with", "and", "of", "in", "me", "my", "i", "want", "get", "order", "good", "nice",
    "khana", "khane", "kuch", "chahiye", "hai", "mujhe",
}
SAME_WORD = {
    "murgh": "chicken", "machli": "fish", "jhinga": "prawn", "anda": "egg", "chawal": "rice",
    "biriyani": "biryani", "sabzi": "curry",
}
SPICY = {"spicy", "teekha", "teekhi", "tikha", "masaledar"}
MILD = {"mild", "bland"}

SWEETS = {"Chocolate Brownie", "Fruit Custard", "Gulab Jamun", "Peanut Chikki", "Rasmalai"}
SNACKS = {"Bhel Puri", "Dabeli", "Medu Vada", "Pani Puri", "Sprouts Chaat", "Vada Pav"}
BREAKFAST = {
    "Aloo Paratha", "Idli Sambar", "Masala Dosa", "Medu Vada", "Mysore Masala Dosa", "Rava Upma",
}
LIGHT = {
    "Grilled Chicken Bowl", "Idli Sambar", "Millet Khichdi", "Paneer Tikka Salad",
    "Quinoa Salad", "Rava Upma", "Sprouts Chaat",
}
# Word -> food_type. The dataset has no such column, so `is_kind` uses the lists above.
KINDS = {
    "lunch": "meal", "dinner": "meal", "meal": "meal",
    "breakfast": "breakfast", "nashta": "breakfast", "snack": "snack",
    "dessert": "dessert", "sweet": "dessert", "meetha": "dessert", "mithai": "dessert",
    "light": "light", "halka": "light",
}


@dataclass
class Asked:
    """What a search means, from its fields and its words together."""

    names: set[str] = field(default_factory=set)
    kinds: set[str] = field(default_factory=set)
    diets: set[str] = field(default_factory=set)
    allergens: set[str] = field(default_factory=set)
    unknown: set[str] = field(default_factory=set)
    dish_names: set[str] = field(default_factory=set)  # chosen from the menu we sent
    cuisine: str = ""
    place: str = ""
    place_is_open: bool = False
    only_meat: bool = False
    min_spice: int = 0
    max_spice: int = 0
    max_price: int = 0
    max_eta_minutes: int = 0

    @property
    def understood_nothing(self) -> bool:
        return bool(self.unknown) and self == Asked(unknown=self.unknown)

    def add_to_limits(self, limits: Limits) -> Limits:
        return replace(
            limits, diets=limits.diets | self.diets, allergens=limits.allergens | self.allergens
        )

    def add_to_wishes(self, wishes: Wishes) -> Wishes:
        """A limit given twice keeps the stricter one. 0 means no limit."""
        def lower(a: int, b: int) -> int:
            return min(a or b, b or a)

        return replace(
            wishes,
            min_spice=max(wishes.min_spice, self.min_spice),
            max_spice=lower(wishes.max_spice, self.max_spice),
            max_price=lower(wishes.max_price, self.max_price),
            max_eta_minutes=lower(wishes.max_eta_minutes, self.max_eta_minutes),
        )


def base_name(dish: Dish) -> str:
    """"Masala Dosa (Large)" -> "Masala Dosa"."""
    return dish.name.split(" (")[0]


def words(text: str) -> set[str]:
    """Lowercase words without a plural s, so 'Biryanis' matches 'biryani'."""
    found = re.findall(r"[a-z]+", text.lower())
    return {w[:-1] if len(w) > 3 and w.endswith("s") else w for w in found}


def understand(query: str) -> Asked:
    asked = Asked()
    text = re.sub(r"(?<=\d),(?=\d)", "", query.lower())  # "1,200" is one number

    def take(pattern: str) -> list[str]:
        """Finds a phrase and removes it, so its words are not searched for as names."""
        nonlocal text
        found = [next(g for g in m.groups() if g) for m in re.finditer(pattern, text)]
        text = re.sub(pattern, " ", text)
        return found

    if found := take(r"(\d+) ?min\w*"):
        asked.max_eta_minutes = int(found[0])
    if found := take(
        r"\b(?:under|below|within|less than|not more than|max|maximum|up ?to|budget(?: is| of)?) ?"
        r"(?:rs\.?|₹)? ?(\d+)|(\d+) ?(?:rs|rupees|rupaye)? ?(?:ke andar|se kam|tak\b|के अंदर|से कम|तक)"
    ):
        asked.max_price = int(found[0])
    if take(r"\b((?:not|less|non|no)[ -](?:too |very )?spicy)\b"):
        asked.max_spice = 2
    if take(r"\b(non[ -]?veg(?:etarian)?)\b"):
        asked.only_meat = True
    asked.allergens = set(rules.clean_allergens(
        take(r"\b([a-z]+)[ -]free\b") + take(r"\b(?:without|no|allergic to) (?:any )?([a-z]+)\b")
    ))

    # We can't read other scripts, so those words are kept whole and end up as unknown.
    asked.names = {w for w in text.split() if re.search(r"[^\W\d_a-z]", w)}
    for word in words(text) - IGNORED_WORDS:
        word = SAME_WORD.get(word, word)
        if word in SPICY:
            asked.min_spice = 4
        elif word in MILD:
            asked.max_spice = 2
        elif word in ("veg", "vegetarian"):
            asked.diets.add("veg")
        elif word == "jain":
            asked.diets.add("jain")
        elif KINDS.get(word):
            asked.kinds.add(KINDS[word])
        else:
            asked.names.add(word)
    return asked


_known: dict[str, set[str]] = {}


def known_words(db: Session) -> dict[str, set[str]]:
    """Every name anywhere in the dataset, not only in this city. The dataset never
    changes while the app runs, so this is read once."""
    if not _known:
        foods = words(" ".join(db.scalars(select(Dish.name).distinct())))
        foods |= words(" ".join(db.scalars(select(Restaurant.cuisine).distinct())))
        places = {name.lower() for name in db.scalars(select(Restaurant.name))}
        names = {name.split(" (")[0].lower() for name in db.scalars(select(Dish.name).distinct())}
        _known.update(dishes=names, places=places, foods=foods, all=foods | words(" ".join(places)))
    return _known


def open_cuisines(db: Session, city: str) -> list[str]:
    return list(db.scalars(
        select(Restaurant.cuisine).distinct()
        .where(Restaurant.city == city, Restaurant.is_open).order_by(Restaurant.cuisine)
    ))


def take_place(query: str, places: set[str]) -> tuple[str, str]:
    """"spicy from Sweet Corner 85" -> ("sweet corner 85", "spicy from  ")."""
    text = query.lower()
    for name in sorted({re.sub(r" \d+$", "", place) for place in places}):
        if found := re.search(rf"\b{re.escape(name)}\b(?: \d+)?", text):
            return found.group(), text.replace(found.group(), " ")
    return "", text


def is_kind(dish: Dish, kind: str) -> bool:
    name = base_name(dish)
    if kind == "meal":
        return name not in SWEETS | SNACKS
    return name in {"dessert": SWEETS, "snack": SNACKS, "breakfast": BREAKFAST, "light": LIGHT}[kind]


def find(
    db: Session, city: str, query: str = "", cuisine: str = "",
    restaurant_name: str = "", food_type: str = "", dish_names: Iterable[str] = (),
) -> tuple[list[Dish], Asked]:
    """Dishes from open restaurants in the city. Nothing filled in means all of them."""
    known = known_words(db)
    place, text = take_place(query, known["places"])
    asked = understand(text)
    asked.cuisine, asked.place = cuisine.strip(), restaurant_name.strip() or place
    if food_type:
        asked.kinds.add(food_type)
    chosen = {name.split(" (")[0].strip().lower() for name in dish_names}
    asked.dish_names = chosen & known["dishes"]
    if query.strip() and not re.search(r"\w", query):
        asked.names.add(query.strip())  # an emoji, for example
    asked.unknown = (asked.names - known["all"]) | (chosen - known["dishes"])
    asked.names -= asked.unknown
    # If we understood nothing at all, showing everything would look like an answer.
    if asked.understood_nothing:
        return [], asked

    dishes = db.scalars(
        select(Dish).join(Dish.restaurant).where(Restaurant.city == city, Restaurant.is_open)
    ).all()
    if asked.place:
        name = set(asked.place.lower().split())
        dishes = [d for d in dishes if name <= set(d.restaurant.name.lower().split())]
        asked.place_is_open = bool(dishes)
    dishes = [d for d in dishes if words(cuisine) <= words(d.restaurant.cuisine)]
    # "Dosa" means the dish or cuisine, never a restaurant like "Dosa Junction" that sells sweets.
    foods = asked.names & known["foods"]
    # If any dish here has all the words in its name, those are what the user means.
    if named := [d for d in dishes if asked.names <= words(d.name)]:
        dishes = named
    return [
        d for d in dishes
        if (not asked.dish_names or base_name(d).lower() in asked.dish_names)
        and foods <= words(f"{d.name} {d.restaurant.cuisine}")
        and asked.names - foods <= words(d.restaurant.name)
        and all(is_kind(d, kind) for kind in asked.kinds)
        and (not asked.only_meat or d.veg_type == "nonveg")
    ], asked
