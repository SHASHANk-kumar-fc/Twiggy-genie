"""Every food rule lives here, so the website, MCP and Genie can't disagree."""

import re
from difflib import get_close_matches
from dataclasses import dataclass

from app.core.errors import TwiggyError
from app.models import Cart, Dish, Restaurant, User

DIETS = ("veg", "jain", "eggetarian", "nonveg")
TRACKED = {"peanut", "dairy", "soy", "gluten", "egg", "tree_nut", "shellfish"}

# What people say -> what the dataset calls it.
SAME_AS = {name: [name] for name in TRACKED} | {
    word: names
    for words, names in [
        ("milk lactose cheese paneer butter ghee curd dahi yogurt yoghurt cream khoya mawa "
         "malai buttermilk chaas chhachh lassi whey casein kefir doodh "
         "दूध पनीर दही घी मक्खन", ["dairy"]),
        ("cashew almond walnut pistachio hazelnut pecan macadamia kaju badam akhrot pista "
         "काजू बादाम अखरोट पिस्ता", ["tree_nut"]),
        ("groundnut singdana shengdana moongfali mungfali moongphali मूंगफली मूँगफली शेंगदाणे शेंगदाणा", ["peanut"]),
        ("nut", ["tree_nut", "peanut"]),
        ("wheat gehu gehun genhu maida atta flour suji sooji rava semolina barley rye celiac coeliac गेहूं गेहूँ ग्लूटेन मैदा आटा सूजी", ["gluten"]),
        ("soya soybean tofu सोया", ["soy"]),
        ("anda mayonnaise mayo अंडा अंडे", ["egg"]),
        ("prawn shrimp crab lobster crustacean oyster mussel clam squid kolambi jhinga jheenga झींगा", ["shellfish"]),
        ("seafood", ["shellfish", "fish"]),
    ]
    for word in words.split()
}
LONG_NAMES = [name for name in SAME_AS if name.isascii() and len(name) >= 5]
# Two words with one meaning. Without this, "peanut butter" would also mean dairy.
TWO_WORDS = {
    "tree nut": "tree_nut", "ground nut": "groundnut", "shell fish": "shellfish",
    "sea food": "seafood", "peanut butter": "peanut", "cashew nut": "cashew",
    "soy milk": "soy", "almond milk": "almond", "coconut milk": "coconut",
}
# Words around an allergy that aren't food.
NOT_FOOD = set(
    "allergy allergies allergic intolerant intolerance to from of free severe severely mild very "
    "product products item items food foods i am im m my have has is are me the a an any no none anything something everything with containing contain contains "
    "dish dishes made raw cow even type types disease "
    "allergen allergens list on "
    "vegetarian veg veggie vegan jain eggetarian nonveg "
    "nil ka ki ke na n not nothing seed seeds all kind kinds oil se hai hoon hu mujhe ko से है हूं हूँ मुझे को एलर्जी".split()
)


@dataclass(frozen=True)
class Limits:
    diets: frozenset[str]
    allergens: frozenset[str]
    max_total: int | None

    @property
    def untracked(self) -> list[str]:
        """Allergens the dataset has no information about, such as fish."""
        return sorted(self.allergens - TRACKED)


def clean_allergens(words: list[str]) -> list[str]:
    """"allergic to peanuts, milk" -> dairy, peanut. A word we don't know is kept as it is,
    so the user is told that we can't check it."""
    found: set[str] = set()
    for text in words:
        for part in re.split(r"[,;/&+()\n]|\b(?:and|or|aur)\b|और", text.lower().replace("_", " ")):
            # Hindi vowel signs are not letters to `re`, so they are listed.
            every = re.findall(r"(?:[^\W\d_]|[\u0900-\u0963])+", part)
            phrase = " ".join(_singular(w) for w in every if w not in NOT_FOOD)
            for two, one in TWO_WORDS.items():
                phrase = re.sub(rf"\b{two}\b", one, phrase)
            names = phrase.split()
            found.update(name for w in names for name in SAME_AS.get(w, []))
            if unknown := [w for w in names if w not in SAME_AS]:
                found.add("_".join(unknown))
    return sorted(found)


def _singular(word: str) -> str:
    word = word[:-1] if word.endswith("s") and not word.endswith("ss") else word
    if len(word) >= 5 and word not in SAME_AS and word.isascii():
        # A typing mistake, such as "penuts". Longer words only, so "beans" stays "beans".
        word = next(iter(get_close_matches(word, LONG_NAMES, 1, 0.85)), word)
    return word


def clean_diet(diet: str) -> str:
    key = diet.strip().lower().replace("-", "").replace("_", "").replace(" ", "")
    key = {"vegetarian": "veg", "nonvegetarian": "nonveg", "egg": "eggetarian"}.get(key, key)
    if key not in DIETS:
        raise TwiggyError("UNKNOWN_DIET", f"Diet must be one of: {', '.join(DIETS)}.", 422)
    return key


def limits_for(user: User, cart: Cart) -> Limits:
    """The profile plus anything said in chat. A dish must pass all of it."""
    return Limits(
        diets=frozenset([user.diet, *cart.diets]),
        allergens=frozenset(clean_allergens([*user.allergens, *cart.allergens, *(cart.avoid or [])])),
        max_total=cart.max_total,
    )


def check_city(restaurant: Restaurant, user: User) -> None:
    if restaurant.city != user.city:
        raise TwiggyError(
            "OUT_OF_CITY",
            f"{restaurant.name} is in {restaurant.city} and can't deliver to {user.city}. "
            f"Search for restaurants in {user.city}.",
        )


def fits_diet(dish: Dish, diet: str) -> bool:
    if diet == "jain":
        return dish.veg_type == "veg" and dish.jain_friendly
    if diet == "veg":
        return dish.veg_type == "veg"
    if diet == "eggetarian":
        return dish.veg_type in ("veg", "egg")
    return True


def _named(allergen: str, dish_name: str) -> bool:
    """Whole words only, or an allergy to ice would block every rice dish."""
    word = re.escape(allergen.replace("_", " "))
    return bool(re.search(rf"\b{word}(s|es)?\b", dish_name.lower()))


def why_blocked(dish: Dish, limits: Limits) -> list[str]:
    """Empty list = allowed. It means nothing is listed, not that it is safe."""
    reasons = [f"does not fit a {d} diet" for d in sorted(limits.diets) if not fits_diet(dish, d)]
    if dish.allergens is None and limits.allergens:
        return [*reasons, "has no allergen information"]
    for allergen in sorted(limits.allergens):
        if allergen in (dish.allergens or []):
            reasons.append(f"contains {allergen}")
        elif allergen not in TRACKED and _named(allergen, dish.name):
            reasons.append(f"has {allergen} in its name")
    return reasons
