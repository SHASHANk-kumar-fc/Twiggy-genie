"""Corrects what the AI puts in a tool call, using what the customer really typed.

Some fields look alike: a limit for one dish or for the order, "a veg dinner" or "I am
vegetarian". In tests the AI sometimes picked the wrong one, and then a limit was lost."""

import re
from collections.abc import Iterable

from app.agent import people
from app.services import rules
from app.services.food_search import understand

SMALLEST_LIMIT = 30  # "under 2" is not a price in rupees
FOR_EACH = re.compile(r"(?<!not )\b(each|per (dish|plate|item|person)|apiece|ek ka)\b", re.IGNORECASE)
CORRECTED = re.compile(
    r"\b(?:sorry|i mean|i meant|actually|no wait|make (?:it|that)|rather|correction|nahi)\b"
    r"(?: (?:no|i mean|i meant|make it|under|max|it's|wait))* ?(?:rs\.? ?|₹ ?)?(\d{3,6})\b"
    r"(?=\s*(?:$|[^\w\s]|rs|rupees|max|please|is|total|instead))"
)
PAST = re.compile(
    r"\b(last (order|time|week|month)|previous\w*|yesterday|earlier|used to|usually|pichl\w+)\b",
    re.IGNORECASE,
)
# Words that show the customer speaks about themselves or someone's rule, not about one dish.
FOLLOWS_A_DIET = re.compile(
    r"\b(i am|i'm|im|i follow|we|we're|main|hum|hoon|hun|pure|strict(ly)?|always|only)\b"
    r"|[^\W\d_a-zA-Z]",  # we can't read other scripts, so keep the stricter meaning
    re.IGNORECASE,
)


def order_limit(text: str) -> int:
    """"one dosa under 400" -> 400. 0 if there is none, or if it is for each dish."""
    # "My last order was under 500, today 250 max": the first part is not about this order.
    parts = re.split(r"[;!?]|,(?!\d)|\.(?!\d)|\bbut\b", text)
    limit = understand(" , ".join(p for p in parts if not PAST.search(p))).max_price
    # "Under 300, sorry I meant 500". Below 100 it is a quantity: "make it 40 please".
    if limit and (corrected := CORRECTED.findall(text.lower().replace(",", ""))):
        limit = int(corrected[-1])
    return limit if limit >= SMALLEST_LIMIT and not FOR_EACH.search(text) else 0


def minutes(text: str) -> int:
    """"deliver in under 30 minutes" -> 30. 0 if there is none."""
    said = re.search(r"\b(under|within|in|less than|max|by|upto|up to)\b|andar|mein", text.lower())
    return understand(text).max_eta_minutes if said else 0


ALLERGIC = r"(?:al+er+g|allegr|elerg|alarg)\w*|एलर्जी|react(?:ion)?s?(?: badly| severely)?(?= to\b)|intoleran\w*|anaphyla\w*"
CANT_EAT = r"(?:can ?not|can'?t|cant|must not|mustn't|not allowed to) (?:eat|have|digest|tolerate)"
HARMS_ME = (
    r"(?:could|can|would|will|may|might) (?:kill|hurt|harm) (?:me|us|him|her|them|my (?!hunger|appetite))|kills? me|makes? me (?:sick|ill|swell|itch\w*)"
    r"|gives? me (?:an? )?(?:\w+ )?(?:hives|rash\w*|reactions?|itch\w*|allerg\w*)"
    r"|(?:se|से) (?:dikkat|problem|pareshani|दिक्कत|परेशानी)"
)
NOT_ALLERGIC = re.compile(
    rf"\b(?:not|no|never|without|isn't|aren't|don't have) (?:\w+ ){{0,2}}?(?:{ALLERGIC})(?: to\b[^,]*)?"
    rf"|(?:\S+ (?:se |से ))?(?:{ALLERGIC}) (?:nahi|nahin|नहीं)"
)
# In "not that I'm allergic to milk", the "I'm" must not start a new part.
STILL_NOT = re.compile(r"\b(?:don't think|not sure|not that|not saying|doesn't mean|if) (?:i'm|i am|im)\b")
CLAUSE_END = re.compile(r"[.!?;\n।]|\b(?:but|however|although|lekin|magar|though)\b|लेकिन|मगर"
    # "I'm not allergic to milk, I'm allergic to peanuts", "to peanuts and not to milk"
    r"|\b(?=(?:i'm|i am|im|he's|he is|she's|she is|we're|we are)\b)|,\s*(?=my\b)"
    r"|(?:,|\band\b|&)\s*(?=(?:not|never|no)\b)"
)
# "No peanuts". Only words that name an allergen: "no butter" is about taste, not all dairy.
NO_ALLERGEN = re.compile(
    r"(?<!not )(?<!have )(?<!there is )(?<!there are )(?<!there's )(?<!there was )(?<!got )\b(?:no|without|avoid|zero|nothing with|(?:don't|dont|do not) (?:want|put|add|use)) (?:any )?"
    r"((?:{0})s?(?:(?:, ?| or | and | ?/ ?)(?:any |no )?(?:{0})s?)*)\b"
    r"|\b({0})s?[- ]?(?:free|less)\b|\b({0})s? (?:mat|nahi)\b"
    .format("peanut|groundnut|moongfali|tree nut|nut|milk|dairy|lactose|egg|gluten|wheat|soya?|shellfish")
)
# "No egg fried rice" is a dish, not an allergy.
IS_A_DISH = (
    r"\s*(?:fried|rice|biryani|curry|roll|masala|dosa|noodles?|chikki|bhurji|shakes?|omelette|sandwich|soup"
    r"|chaat|bowl|salad|korma|combo|manchurian|khichdi)\b"
)
AFTER_IS_ELSE = (
    rf"\s*(?:{ALLERGIC}|problem|issue|hai\b|left\b|in my|at (?:my |our |the )?(?:home|house|office|place)\b)|{IS_A_DISH}"
)
NO_ALLERGY_BUT = re.compile(
    rf"\b(?:not|no|never|isn't|aren't|don't have) (?:\w+ ){{0,2}}?(?:{ALLERGIC})(?: to)?(?: \w+){{0,2}}? "
    r"(?:except|but|other than|apart from|besides|only)(?: for| to)? (?!i\b|i'm|im\b|my\b|he\b|she\b|we\b)([^.;!?]+)"
)
SOMEONE_IS = re.compile(
    r"(?:\b(?:but|while|whereas|lekin|and)\b|[,.])\s*(?:[\w']+ ){1,4}?(?:is|am|are|do|does|has)(?: too| though| also)?"
    r"\s*(?:[.,;!?]|$)|\bme too\b|\bso (?:am|do) i\b"
)
JOINS = re.compile(r",|&|/|\+|:|\b(?:and|or|aur|plus|also|as well as)\b|और")
NOT_THIS = re.compile(r"\b(?:not|except|excluding|besides)\b.*")


# "Is it peanut free?" asks about a dish. "Anything peanut free?" is a wish.
ASKS_ABOUT_A_DISH = re.compile(r"^\s*(?:so |and |but )?(?:is|are|was|does|do|has) (?:it|this|that|these|those|they|the)\b")
ALLERGEN_WORD = "peanuts?|groundnuts?|nuts?|milk|dairy|eggs?|gluten|wheat|soya?|shellfish"


ASKED_FOR = re.compile(
    rf"\b(?:{ALLERGEN_WORD}){IS_A_DISH}"
    rf"|\b(?:get|show|give|order|add|want|have|try)(?: me| us)?(?: an?| some| the| any)? (?:{ALLERGEN_WORD})\b(?!\s*(?:allerg|free|makes?|gives?))"
)


def _plain(text: str) -> str:
    return text.lower().replace("’", "'")


def named(text: str) -> set[str]:
    """Every tracked allergen a message names, whatever it says about it, but not food it asks for:
    after Remove, "get me egg fried rice" is no new allergy. "Egg makes me ill" may be."""
    text = ASKED_FOR.sub(" ", _plain(text))
    return {name for word in re.findall(r"[^\W\d_]+(?:[\u0900-\u0963]+\w*)*", text) for name in _foods(word)[0]}


CHANGES_ORDER = re.compile(
    r"\b(extra|less|more|with|add|get|give|show|order|swap|change|replace|instead|dikhao|badlo|make (it|one|two|that|\d+))\b"
)


def answer(text: str, dish_words: set[str]) -> set[str]:
    """We just said "if someone else is eating, tell me their allergies", so "my daughter, peanuts"
    is an allergy. "Change one to paneer butter masala" and "is there milk in it?" are not."""
    if "?" in text:
        return set()
    text = ASKED_FOR.sub(" ", NOT_ALLERGIC.sub(" ", _plain(text)))
    found: set[str] = set()
    for item in re.split(rf"{JOINS.pattern}|[.;!\n।]", re.sub(r"\bnot \w+", " ", text)):
        if not item or CHANGES_ORDER.search(item):
            continue
        rest = {w for w in re.findall(r"[a-z]+", item) if not _foods(w)[0]}
        if not {w.removesuffix("s") for w in rest} & dish_words:
            found |= _foods(item)[0]
    return found


def avoided(text: str) -> set[str]:
    """"No eggs today", "peanut free please": for this chat, not an allergy for good."""
    found: set[str] = set()
    for sentence in re.split(r"[.!?;\n]", _plain(text)):
        if ASKS_ABOUT_A_DISH.search(sentence):
            continue
        for match in NO_ALLERGEN.finditer(sentence):
            if not re.match(AFTER_IS_ELSE, sentence[match.end() :]):
                for item in JOINS.split(next(g for g in match.groups() if g)):
                    found |= _foods(item)[0]
    return found


def allergies(text: str) -> set[str]:
    """"I'm not allergic to milk but I am allergic to fish, peanuts" -> peanut. Only what our data
    tracks: anything else the AI passes on, and the user is told that we can't check it.

    Each part of a sentence is read alone. Foods count right after "allergic to" or "can't eat",
    or right before "allergy" or "could kill me". Whose allergy it is makes no difference: guessing
    that once let a daughter's allergy get lost."""
    text = STILL_NOT.sub("not", _plain(text))
    found: set[str] = set()
    # "Not allergic to anything except peanuts".
    for only in NO_ALLERGY_BUT.findall(text):
        for item in JOINS.split(only):
            names, others = _foods(re.split(rf"\b(?:{ORDERING})\b", item)[0])
            found |= names if len(others) < 2 else set()
    # "My son isn't allergic to peanuts but my wife is".
    if SOMEONE_IS.search(text):
        for denied in NOT_ALLERGIC.finditer(CLAUSE_END.sub(" , ", text)):
            found |= _foods(denied.group())[0]
    # "I'm allergic. Peanuts."
    for foods in re.findall(rf"(?<!not )\b(?:{ALLERGIC})\s*[.!;:]+\s*(?:to |it's |its )?([^.!?;]+)", text):
        for item in JOINS.split(foods):
            names, others = _foods(item)
            found |= names if not others else set()
    for part in CLAUSE_END.split(text):
        # Only the denied half goes: "I don't have a milk allergy, just a peanut allergy".
        part = NOT_ALLERGIC.sub(" ", part)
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
    # "Doodh se allergy nahi, moongfali se hai": the second half leaves the word out.
    if re.search(ALLERGIC, text):
        for food in re.findall(r"(\S+) (?:se|से) (?:hai|है)", text):
            found |= _foods(food)[0]
    # "I'm allergic, no peanuts please".
    if not found and re.search(ALLERGIC, NOT_ALLERGIC.sub(" ", text)):
        found = avoided(text)
    return found


ORDERING = "love|enjoy|eat|fine|okay|ok|want|order|get|give|show|add|like|please|find|need|chahiye|dikhao|do|de|make|choose|pick|so"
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


# Whose allergy is it? Only a clear "my daughter", "she" or "Ravi is" makes it someone else's.
# Everything unclear is the customer's own, because only that one is remembered for good.
PARTS = re.compile(
    r"[.;!?\n।,()]+|\b(?:but|while|whereas|lekin|magar|though)\b|लेकिन"
    r"|\b(?:and|aur)\b(?=\s+(?:my|our|he|she|they|his|her|i|i'm|im|me|mujhe|meri|mere|mera)\b)|और(?= मु?झे| मेर)"
)
# "Get me a dosa" and "not me" don't say that the customer has the allergy.
NOT_ABOUT_ME = re.compile(
    r"\bnot (?:me|i|us)\b|\b(?:i'm|i am|im|we're|we are|i do|i have|i was) (?:not|no|fine|ok|okay|good)\b|\bi (?:don't|dont|haven't|can(?!'t| not))\b(?! have (?:an?y? )?\w+ or)"
    r"|\b(?:mujhe|mujhko|hume|hame) (?:nahi|nahin|koi)\b|मुझे नहीं"
    r"|\b(?:get|give|show|find|bring|order|tell|help|let|suggest) (?:me|us)\b|\bfor (?:me|us)\b(?! no\b| without\b)|\bwith (?:me|us)\b"
    r"|\b(?:i|we) (?:want|need|would like|like|think|know|also want|also need|have (?:guests|friends|a guest|a friend))\b"
    r"|\b(?:i'm|i am|im|we're|we are) (?:ordering|buying|getting|with|two|three|four|\d+)\b|\b(?:i'd|i'll|we'll|we'd)\b"
    r"|\bmujhe (?:order|chahiye|khana|mangwana)\b"
)
MYSELF = re.compile(
    r"\b(?:i|i'm|i've|im|me|myself|mine|we|we're|us|ourselves|same here|everyone|everybody|mujhe|mujhko|mereko|main|hum|hame|hume|humko|hamein"
    r"|family|(?:my|our|meri|mera|hamari) (?:own |\w+ )?(?:allerg\w*|throat|tongue|skin|body|lips|face))\b"
    r"|मुझे|हमें|हम |परिवार|मेरी एलर्जी"
)
SOMEBODY = re.compile(
    rf"\b{people.PERSON}\b|\b(?:he|he's|she|she's|they|they're|his|her|him|them|who|uska|uski|usko|use|unko|unki|woh|wo)\b"
    rf"|\b[a-z]{{3,}} (?:is|has|was) (?:an? |also |very |badly )*(?:\w+ )?(?:{ALLERGIC})"
    r"|बेट[ीेा]|बच्च|पत्नी|पति|माँ|मां|मम्मी|पापा|भाई|बहन|दोस्त|मेहमान|उस(?:को|े|की)|उन(?:को|की|्हें)",
    re.IGNORECASE,
)


def _of_others(text: str) -> str:
    """The parts of the message that are clearly about somebody else. None if any doubt is left."""
    theirs, about_other = [], False
    for part in PARTS.split(_plain(text)):
        about_me = MYSELF.search(NOT_ABOUT_ME.sub(" ", part))
        if about_me and not named(part) and not re.search(ALLERGIC, part):
            return ""  # "my wife is allergic to peanuts, just like me"
        if about_me or re.search(r"\bwith \w+", part):
            about_other = False
        elif SOMEBODY.search(part):
            about_other = True
        # "For my daughter, allergic to peanuts": a part without a person is still about her.
        if about_other:
            theirs.append(part)
    return ". ".join(theirs)


def own_allergies(text: str) -> set[str]:
    return allergies(text) - of_guests(text)


def of_guests(text: str) -> set[str]:
    """Allergies of other people. They count for this order only: next time we ask again."""
    theirs = _of_others(text)
    foods = {food for part in theirs.split(". ") for food in _foods_in(part)}
    if re.search(r"\b(?:is|has|does|can't|cannot|hai)(?: too| also)?\s*(?:\.|$)", theirs):
        foods = allergies(text)  # "I'm not allergic to peanuts but my wife is"
    return allergies(text) & foods - _said_of_me(text, theirs)


def _foods_in(part: str) -> set[str]:
    """Like named(), but in "he can't have peanuts" nobody is asking for peanuts."""
    return {f for word in re.findall(r"\w+", part) for f in _foods(word)[0]} if re.search(CANT_EAT, part) else named(part)


def _said_of_me(text: str, theirs: str) -> set[str]:
    """"I'm allergic to peanuts, my wife is allergic to peanuts and milk": peanuts are also mine."""
    about_others = set(theirs.split(". "))
    mine = [p for p in PARTS.split(_plain(text)) if p not in about_others and not NOT_ALLERGIC.search(p)]
    return {food for part in mine for food in _foods_in(NOT_ABOUT_ME.sub(" ", part)) if MYSELF.search(NOT_ABOUT_ME.sub(" ", part))}


def about_someone_else(text: str, foods: set[str]) -> set[str]:
    """Which of these foods, found only by the AI, the message ties to another person."""
    theirs = _of_others(text)
    return foods & named(theirs) - _said_of_me(text, theirs)


def correct(
    tool: str, args: dict, typed: list[str], diet: str, budget: int | None, limit: int | None,
    removed: Iterable[str] = (),
) -> dict:
    """`typed` is every message of the customer in this chat, and `limit` the one in force."""
    args = dict(args)
    said = order_limit(typed[-1])
    if said:
        # If the AI read a lower limit in this same message, the lower one is safer.
        read = args.get("max_total")
        in_text = str(read) in re.findall(r"\d+", typed[-1].replace(",", ""))
        args["max_total"] = min(said, read) if read and in_text else said
        if args.get("max_price") == said:
            del args["max_price"]
    elif total := args.get("max_total"):
        # Only the customer can raise a limit, and the usual budget is not a limit.
        was_typed = str(total) in re.findall(r"\d+", " ".join(typed).replace(",", ""))
        if not was_typed and (total == budget or (limit and total > limit)):
            del args["max_total"]

    # The AI may repeat a food that the user took off with the Remove button. This is the only
    # case where its word is dropped, and never when the newest message names the food again.
    if extra := args.get("extra_allergens"):
        gone = set(removed) - named(typed[-1])
        args["extra_allergens"] = [e for e in extra if not _foods(str(e))[0] or _foods(str(e))[0] - gone]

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
