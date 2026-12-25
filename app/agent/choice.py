"""Decides whether the AI may put a dish in the cart, or the user must pick first.

The prompt also tells the AI to wait, but a prompt is only advice. This is the rule."""

import re

# The user hands the choice to Genie, or asks for something they had before.
LEAVES_IT_TO_US = re.compile(
    r"\byou (choose|pick|decide)|\byour (choice|pick)|\bsurprise me|\bwhatever\b(?! you do)"
    r"|\bbest (one|option)|\bkuch bhi\b|\b(tum|tumhi|aap) (chuno|choose|decide)"
    r"|\b(same|again|usual|repeat|wahi)\b|\bphir se\b|\blast (order|time)",
    re.IGNORECASE,
)
PICKS_ONE = re.compile(
    r"\b(first|second|third|fourth|fifth|last|1st|2nd|3rd|number|option|this|that)\b"
    r"|\b(pehla|pehli|pehle|dusra|dusri|doosra|doosri|teesra|teesri|wala|wali)\b|#?\b[1-9]\b",
    re.IGNORECASE,
)
# "Don't add anything", "the first one is too costly".
SAYS_NO = re.compile(
    r"\b(don'?t|do not|never|mat) (add|order|pick|choose|buy|get|put|take|want)\b|\bnot (the|that|this)\b"
    r"|\btoo (costly|expensive|much|spicy|sweet|heavy|far|slow)\b|\b(costly|mehn?ga|mahan?ga|skip)\b"
    r"|\b(add|order) (mat|nahi)\b|\b(wala|wali|one) nahi\b",
    re.IGNORECASE,
)
SWAPS = re.compile(
    r"\b(swap|replace|instead|change|exchange|badal|badlo|jagah)\b", re.IGNORECASE
)
DISH = re.compile(r'"dish_id": ?"(D\d+)", ?"name": ?"([^"]+)"')


def base_name(name: str) -> str:
    return name.split(" (")[0].lower()


def dishes_in(texts: list[str]) -> dict[str, str]:
    """Dish ids and names in earlier tool results, which are dishes the user has seen."""
    return dict(pair for text in texts for pair in DISH.findall(text or ""))


def may_add(
    text: str, dish_id: str, in_cart: set[str], seen: dict[str, str], found: list[dict] | None
) -> bool:
    """`found` is what this turn's search or menu returned, or None if there was none."""
    text = text.replace("’", "'")
    if dish_id in in_cart:
        return True
    if SAYS_NO.search(text) and not SWAPS.search(text):
        return False
    if LEAVES_IT_TO_US.search(text):
        return True
    words = text.lower()
    if found is None:
        return dish_id in seen
    now = [(place, dish) for place in found for dish in place["dishes"]]
    if len(now) == 1:
        return now[0][1]["dish_id"] == dish_id
    if dish_id in seen and (PICKS_ONE.search(text) or base_name(seen[dish_id]) in words):
        return True
    # "Masala Dosa (Large) from Sweet Corner 85" leaves nothing to choose.
    return any(
        dish["dish_id"] == dish_id and dish["name"].lower() in words
        and place["name"].lower() in words
        for place, dish in now
    )


def dish_to_replace(text: str, cart: list[tuple[str, str]]) -> str | None:
    """For "swap the paneer for something less spicy": which dish in the cart goes out?"""
    if not SWAPS.search(text):
        return None
    words = set(re.findall(r"[a-z]+", text.lower()))
    named = [i for i, name in cart if words & set(re.findall(r"[a-z]{4,}", name.lower()))]
    choices = named or [i for i, _ in cart]
    return choices[0] if len(choices) == 1 else None
