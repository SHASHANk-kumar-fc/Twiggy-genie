"""Corrects what the AI puts in a tool call, using what the customer really typed.

Some fields look alike: a limit for one dish or for the order, "a veg dinner" or "I am
vegetarian". In tests the AI sometimes picked the wrong one, and then a limit was lost."""

import re

from app.services import rules
from app.services.food_search import understand

SMALLEST_LIMIT = 30  # "under 2" is not a price in rupees
FOR_EACH = re.compile(r"(?<!not )\b(each|per (dish|plate|item|person)|apiece|ek ka)\b", re.IGNORECASE)
# Words that show the customer speaks about themselves or someone's rule, not about one dish.
FOLLOWS_A_DIET = re.compile(
    r"\b(i am|i'm|im|i follow|we|we're|main|hum|hoon|hun|pure|strict(ly)?|always|only)\b"
    r"|[^\W\d_a-zA-Z]",  # we can't read other scripts, so keep the stricter meaning
    re.IGNORECASE,
)


def order_limit(text: str) -> int:
    """"one dosa under 400" -> 400. 0 if there is none, or if it is for each dish."""
    limit = understand(text).max_price
    return limit if limit >= SMALLEST_LIMIT and not FOR_EACH.search(text) else 0


def minutes(text: str) -> int:
    """"deliver in under 30 minutes" -> 30. 0 if there is none."""
    said = re.search(r"\b(under|within|in|less than|max|by|upto|up to)\b|andar|mein", text.lower())
    return understand(text).max_eta_minutes if said else 0


ALLERGIC = r"(?:al+er+g|allegr|elerg|alarg)\w*|एलर्जी|intoleran\w*|anaphyla\w*"
CANT_EAT = r"(?:can ?not|can'?t|cant|must not|mustn't|not allowed to) (?:eat|have|digest|tolerate)"
HARMS_ME = (
    r"(?:could|can|would|will|may|might) (?:kill|hurt|harm) (?:me|us|him|her|them|my (?!hunger|appetite))|kills? me|makes? me (?:sick|ill)"
    r"|(?:se|से) (?:dikkat|problem|pareshani|दिक्कत|परेशानी)"
)
NOT_ALLERGIC = re.compile(
    rf"\b(?:not|no|never|without|isn't|aren't|don't have) (?:\w+ ){{0,2}}?(?:{ALLERGIC})"
    rf"|(?:{ALLERGIC}) (?:nahi|nahin|नहीं)"
)
CLAUSE_END = re.compile(r"[.!?;\n।]|\b(?:but|however|although|lekin|magar|though)\b|लेकिन|मगर")
JOINS = re.compile(r",|&|/|\+|:|\b(?:and|or|aur|plus|also|as well as)\b|और")
NOT_THIS = re.compile(r"\b(?:not|except|excluding|besides)\b.*")


def allergies(text: str) -> list[str]:
    """"I'm not allergic to milk but I am allergic to fish, peanuts" -> peanut. Only what our data
    tracks: anything else the AI passes on, and the user is told that we can't check it.

    Each part of a sentence is read alone. Foods count right after "allergic to" or "can't eat",
    or right before "allergy" or "could kill me"."""
    found: set[str] = set()
    for part in CLAUSE_END.split(text.lower().replace("’", "'")):
        if NOT_ALLERGIC.search(part):
            continue
        for cue in re.finditer(rf"\b(?:{ALLERGIC})(?: to)?|{CANT_EAT}", part):
            strict = not re.match(ALLERGIC, cue.group())
            for n, item in enumerate(JOINS.split(NOT_THIS.sub("", part[cue.end() :]))):
                # "peanuts please find rice": what follows "please" is an order, not an allergy.
                allergy = re.split(rf"\b(?:{ORDERING})\b", item)[0]
                names, others = _foods(allergy)
                others -= FILLERS
                if strict:  # "can't eat butter chicken again" is about one dish
                    found |= names if not others else set()
                elif n == 0 or (len(others) < 2 and "rice" not in others):
                    found |= names
                if allergy != item or (n and len(others) > 1):
                    break
        for cue in re.finditer(rf"(?:{ALLERGIC})|{HARMS_ME}", part):
            # Backwards from "allergy", so "a dosa, I have a peanut and soy allergy" is read.
            for item in reversed(JOINS.split(part[: cue.start()])):
                last = item.split()[-3:]
                names, others = _foods(" ".join(last))
                nearest, _ = _foods(" ".join(last[-1:]))
                if not (names if not others else nearest):
                    if item.strip():
                        break
                    continue
                found |= names if not others else nearest
                if others:
                    break
    return sorted(found)


ORDERING = "want|order|get|give|show|add|like|please|find|need|chahiye|dikhao|do|de|make|choose|pick|so"
FILLERS = {"because", "since", "as", "anymore", "at", "all", "medical", "reason", "due", "ever"}


def _foods(text: str) -> tuple[set[str], set[str]]:
    """The tracked allergens in a few words, and the words that aren't one."""
    names, others = set(), set()
    for name in rules.clean_allergens([text]):
        if name in rules.TRACKED:
            names.add(name)
        else:
            others |= set(name.split("_"))
    return names, others


def correct(
    tool: str, args: dict, typed: list[str], diet: str, budget: int | None, limit: int | None
) -> dict:
    """`typed` is every message of the customer in this chat, and `limit` the one in force."""
    args = dict(args)
    said = order_limit(typed[-1])
    if said:
        args["max_total"] = said
        if args.get("max_price") == said:
            del args["max_price"]
    elif total := args.get("max_total"):
        # Only the customer can raise a limit, and the usual budget is not a limit.
        was_typed = str(total) in re.findall(r"\d+", " ".join(typed).replace(",", ""))
        if not was_typed and (total == budget or (limit and total > limit)):
            del args["max_total"]

    # "A veg dinner" is about this search. Kept as a diet, it would block chicken all chat long.
    wanted = args.get("diet")
    if (
        wanted in ("veg", "jain") and diet in ("nonveg", "eggetarian")
        and not FOLLOWS_A_DIET.search(" ".join(typed))
    ):
        del args["diet"]
        if tool == "search_restaurants":
            args["query"] = f"{args.get('query', '')} {wanted}".strip()
    return args
