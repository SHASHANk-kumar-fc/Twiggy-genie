"""Every food rule lives here, so the website, MCP and Genie can't disagree."""

import re
from dataclasses import dataclass

from app.core.errors import TwiggyError
from app.models import Cart, Dish, User

DIETS = ("veg", "jain", "eggetarian", "nonveg")
TRACKED = {"peanut", "dairy", "soy", "gluten", "egg", "tree_nut", "shellfish"}

# What people say -> what the dataset calls it.
SAME_AS = {
    "milk": ["dairy"], "lactose": ["dairy"], "cheese": ["dairy"], "paneer": ["dairy"],
    "butter": ["dairy"], "ghee": ["dairy"], "curd": ["dairy"], "cream": ["dairy"],
    "cashew": ["tree_nut"], "almond": ["tree_nut"], "walnut": ["tree_nut"],
    "pistachio": ["tree_nut"], "hazelnut": ["tree_nut"], "nut": ["tree_nut", "peanut"],
    "groundnut": ["peanut"], "wheat": ["gluten"], "maida": ["gluten"], "soya": ["soy"],
    "soybean": ["soy"], "prawn": ["shellfish"], "shrimp": ["shellfish"],
    "crab": ["shellfish"], "lobster": ["shellfish"], "seafood": ["shellfish", "fish"],
}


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
    found: set[str] = set()
    for word in words:
        key = re.sub(r"[^a-z]+", "_", word.lower()).strip("_")
        key = re.sub(r"_(allergy|allergies|free)$", "", key)
        if not key or key in ("none", "no"):
            continue
        singular = key[:-1] if key.endswith("s") else key
        name = key if key in TRACKED or key in SAME_AS else singular
        found.update(SAME_AS.get(name, [name]))
    return sorted(found)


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
        allergens=frozenset([*user.allergens, *cart.allergens]),
        max_total=cart.max_total,
    )


def fits_diet(dish: Dish, diet: str) -> bool:
    if diet == "jain":
        return dish.veg_type == "veg" and dish.jain_friendly
    if diet == "veg":
        return dish.veg_type == "veg"
    if diet == "eggetarian":
        return dish.veg_type in ("veg", "egg")
    return True


def why_blocked(dish: Dish, limits: Limits) -> list[str]:
    """Empty list = allowed. It means nothing is listed, not that it is safe."""
    reasons = [f"does not fit a {d} diet" for d in sorted(limits.diets) if not fits_diet(dish, d)]
    if dish.allergens is None and limits.allergens:
        return [*reasons, "has no allergen information"]
    for allergen in sorted(limits.allergens):
        if allergen in (dish.allergens or []):
            reasons.append(f"contains {allergen}")
        elif allergen not in TRACKED and allergen.replace("_", " ") in dish.name.lower():
            reasons.append(f"has {allergen} in its name")
    return reasons
