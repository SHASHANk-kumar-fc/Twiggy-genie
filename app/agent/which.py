"""Which one do you mean? A restaurant or a dish that fits more than one is asked about, never guessed.

The question and what it was about are saved with the chat, so a short answer ("the second", "large",
"urban co") is read by code. A dish is [id, name, restaurant, price], as in the list on the screen."""

import re
from collections.abc import Iterable
from difflib import get_close_matches

from app.agent.choice import ANY_OF_THEM, AROUND_A_NAME, LEAVES_IT_TO_US, SWAPS, TURNS_DOWN, amounts_in, base_name

SIZES = {"large", "regular", "combo", "special", "coastal"}
ORDINALS = {word: n for n, words in enumerate((
    "first 1st pehla pehli pehle", "second 2nd dusra dusri doosra doosri", "third 3rd teesra teesri", "fourth 4th chautha", "fifth 5th",
)) for word in words.split()} | {"last": -1}
# "The cheapest masala dosa" leaves nothing to ask.
WE_MAY_CHOOSE = re.compile(rf"{LEAVES_IT_TO_US.pattern}|\b(?:any|either|koi|cheapest|sasta|best|top|highest|fastest|nearest|quickest)\b", re.IGNORECASE)


def plain(text: str) -> str:
    return " ".join(re.sub(r"[^\w']+", " ", text.lower().replace("’", "'")).split())


REAL_WORDS = {"friend", "friends", "price", "prices", "point", "special", "specials", "regularly", "large", "larger", "sweets", "chick", "plate", "plates", "plain", "street"}


def fix_spelling(text: str, known: set[str]) -> str:
    """"Dalebi from urban resturant" -> "dabeli from urban restaurant". Only for finding out which dish or
    restaurant is meant. Allergies are read from the customer's own words."""
    words = known | {"restaurant", "restaurants", "menu"}
    long = [w for w in words if len(w) >= 5]

    def fixed(found: re.Match) -> str:
        word = found[0].lower()
        if len(word) < 5 or word in REAL_WORDS or word in words or word.removesuffix("s") in words:
            return found[0]
        near = [w for w in long if w[0] == word[0]]
        same_letters = [w for w in near if sorted(w) == sorted(word)]
        close = same_letters or get_close_matches(word, near, 1, 0.82)
        return close[0] if close and word + "s" != close[0] else found[0]

    return re.sub(r"[A-Za-z]+", fixed, text)


def named_in(text: str, names: Iterable[str]) -> list[str]:
    """The dishes in the text. "Mysore masala dosa" isn't also a masala dosa."""
    said = f" {plain(text)} "
    named = {n for n in {plain(base_name(name)) for name in names} if n and (f" {n} " in said or f" {n}s " in said)}
    return sorted(n for n in named if not any(n != other and n in other for other in named))


def same_dish(text: str, dishes: list[list]) -> list[list]:
    """Every size of the dish that they named, in every restaurant. "Mysore masala dosa" isn't a masala dosa."""
    said = f" {plain(text)} "
    names = {plain(base_name(d[1])) for d in dishes}
    named = [n for n in names if f" {n} " in said or f" {n}s " in said]
    longest = [n for n in named if not any(n != other and n in other for other in named)]
    return [d for d in dishes if plain(base_name(d[1])) in longest[:1]] if len(longest) == 1 else []


def narrow(text: str, dishes: list[list], cart_place: str | None = None) -> list[list]:
    """Only those that also fit the size, the price and the restaurant in the text. One order comes from one restaurant."""
    said = set(plain(text).split())
    if in_cart_place := [d for d in dishes if d[2] == cart_place]:
        dishes = in_cart_place
    if sizes := said & SIZES:
        dishes = [d for d in dishes if sizes <= set(plain(d[1]).split())] or dishes
    if "small" in said or "normal" in said or "plain" in said:
        dishes = [d for d in dishes if not SIZES & set(plain(d[1]).split())] or dishes
    food = {w for d in dishes for w in plain(d[1]).split()}
    # "12 mutton biryanis" isn't Desi House 12.
    food |= {str(n) for n in amounts_in(text)}
    score = {d[2]: len((said - food) & set(plain(d[2]).split())) for d in dishes}
    if best := max(score.values(), default=0):
        dishes = [d for d in dishes if score[d[2]] == best]
    if priced := [d for d in dishes if str(d[3]) in said]:
        dishes = priced
    return dishes


def several(dishes: list[list]) -> bool:
    """Two entries with the same name, restaurant and price are the same to the customer."""
    return len({(d[1], d[2], d[3]) for d in dishes}) > 1


def only_names_a_dish(text: str, dishes: list[list]) -> bool:
    """"2 jeera rice from tadka": a dish, and perhaps the amount, the size and the restaurant, and nothing else."""
    said = AROUND_A_NAME.sub("", AROUND_A_NAME.sub("", re.sub(r"^(?:please |can i (?:get|have) |order |i need |mujhe )+", "", plain(text))))
    extra = SIZES | {"from", "size", "wala", "wali", "plate", "plates", "portion", "portions", "se", "of"}
    places = {w for d in dishes for w in plain(d[2]).split()}
    left = [w for w in said.replace(plain(base_name(dishes[0][1])), " ", 1).split() if w not in extra | places]
    return len(left) <= 1 and (not left or bool(amounts_in(left[0])) or left == ["s"])


def by_position(text: str, how_many: int) -> int | None:
    """"The second one", "2", "number 2" -> 1."""
    said = plain(text)
    if found := re.fullmatch(r"(?:the |number |no |option |i want |i'll take )*(\d{1,2})(?: please| pls| wala| one)?", said):
        n = int(found[1]) - 1
        return n if 0 <= n < how_many else None
    places = [ORDINALS[w] for w in said.split() if w in ORDINALS]
    return places[0] % how_many if len(places) == 1 and places[0] < how_many and len(said.split()) <= 6 else None


def dish_answer(text: str, asked: list[list]) -> list[list]:
    """What the answer to "which one?" leaves. Empty if it isn't an answer."""
    if len(text.split()) > 9 or TURNS_DOWN.search(text) or SWAPS.search(text):
        return []
    if (n := by_position(text, len(asked))) is not None:
        return [asked[n]]
    if re.search(r"\b(?:cheapest|sasta)\b", text, re.IGNORECASE):
        return [min(asked, key=lambda d: d[3])]
    if WE_MAY_CHOOSE.search(text):
        return asked[:1]
    left = narrow(text, asked)
    return left if len(left) < len(asked) or same_dish(text, asked) else []


def place_answer(text: str, asked: list[str]) -> str | None:
    """The restaurant that "urban co", "109" or "the second one" means."""
    if len(text.split()) > 9 or TURNS_DOWN.search(text):
        return None
    said = set(plain(text).split())
    score = {name: len(said & set(plain(name).split())) for name in asked}
    best = [name for name in asked if score[name] == max(score.values())]
    if len(best) == 1:
        return best[0]
    if (n := by_position(text, len(asked))) is not None:
        return asked[n]
    return "any" if ANY_OF_THEM.search(text) or WE_MAY_CHOOSE.search(text) else None
