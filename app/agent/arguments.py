"""Corrects what the AI puts in a tool call, using what the customer really typed.

Some fields look alike: a limit for one dish or for the order, "a veg dinner" or "I am
vegetarian". In tests the AI sometimes picked the wrong one, and then a limit was lost."""

import re
from collections.abc import Iterable

from app.services import rules
from app.services.food_search import understand

SMALLEST_LIMIT = 30  # "under 2" is not a price in rupees
FOR_EACH = re.compile(r"(?<!not )\b(each|per (dish|plate|item|person)|apiece|ek ka)\b", re.IGNORECASE)
CORRECTED = re.compile(
    r"(?<=\d)(?: ?(?:\.\.+|…|;|-|rs|rupees))? ?no\b ?(?:rs\.? ?|₹ ?)?(\d{3,6})\b(?=\s*(?:$|[^\w\s]|rs|rupees|max|please|instead))|\b(?:sorry|i mean|i meant|actually|no wait|make (?:it|that)|rather|correction|nahi)\b"
    r"(?: (?:no|i mean|i meant|make it|under|max|it's|wait))* ?(?:rs\.? ?|₹ ?)?(\d{3,6})\b"
    r"(?=\s*(?:$|[^\w\s]|rs|rupees|max|please|is|total|instead|no\b|without\b|and\b|with\b|veg))"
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


ONES = {w: n for n, w in enumerate("zero one two three four five six seven eight nine ten".split())}
TENS = {w: n for n, w in zip(range(20, 100, 10), "twenty thirty forty fifty sixty seventy eighty ninety".split(), strict=True)}
IN_WORDS = re.compile(rf"\b({'|'.join(ONES)}|a) (hundred|thousand)(?: (?:and )?({'|'.join(TENS)}))?\b", re.IGNORECASE)
FOR_ALL = r"(?:in total|total|altogether|combined|all together|for (?:everything|the lot|both|all|the whole (?:order|thing)|all of (?:it|them|us)))"


def tidy(text: str) -> str:
    """Prices and times as people write them: "three hundred rupees max", "undr 300", "3OO", "400 for the lot",
    "half an hour"."""
    text = re.sub(r"\b\d+[oO]{2,}\b|\b\d{2,}[oO]\b", lambda m: re.sub("[oO]", "0", m[0]), text)
    text = re.sub(r"\b(?:undr|uner|uder|unde|undre|udner|benath)\b", "under", text, flags=re.IGNORECASE)
    text = re.sub(r"रुपये|रुपए|रूपये|रुपया", "rs", text)
    text = IN_WORDS.sub(lambda m: str(ONES.get(m[1].lower(), 1) * (100 if m[2].lower() == "hundred" else 1000) + TENS.get((m[3] or "").lower(), 0)), text)
    text = re.sub(r"\b(?:an|one|1) hour and (?:a )?half\b|\b(?:one|1) and a half hours?\b|\b1\.5 (?:hours?|hrs?)\b", "90 minutes", text, flags=re.IGNORECASE)
    text = re.sub(r"\bhalf an? hour\b|\bhalf hour\b|\baadh[ae] ghante?\b", "30 minutes", text, flags=re.IGNORECASE)
    text = re.sub(r"\bin (?:an|one|1) hour\b", "in 60 minutes", text, flags=re.IGNORECASE)
    text = re.sub(rf"(?<![\w₹])(₹ ?|rs\.? ?)(\d[\d,]*)(?= {FOR_ALL}\b)", r"under \1\2", text, flags=re.IGNORECASE)
    text = re.sub(rf"(?<![\w₹])(\d[\d,]*)( ?(?:rs|rupees|bucks))(?= {FOR_ALL}\b)", r"under \1\2", text, flags=re.IGNORECASE)
    text = re.sub(r"\bunder under\b", "under", text, flags=re.IGNORECASE)
    return re.sub(r"\b(?:for )?exactly (?=₹|rs)", "under ", text, flags=re.IGNORECASE)


def order_limit(text: str) -> int:
    """"one dosa under 400" -> 400. 0 if there is none, or if it is for each dish."""
    # "My last order was under 500, today 250 max": the first part is not about this order.
    text = tidy(text)
    parts = re.split(r"[;!?]|,(?!\d)|\.(?!\d)|\bbut\b", text)
    limit = understand(" , ".join(p for p in parts if not PAST.search(p))).max_price
    # "Under 300, sorry I meant 500". Below 100 it is a quantity: "make it 40 please".
    if limit and (corrected := CORRECTED.findall(text.lower().replace(",", ""))):
        limit = int(next(n for n in corrected[-1] if n))
    return limit if limit >= SMALLEST_LIMIT and not FOR_EACH.search(text) else 0


def minutes(text: str) -> int:
    """"deliver in under 30 minutes" -> 30. 0 if there is none."""
    text = tidy(text)
    said = re.search(r"\b(under|within|in|less than|max|by|upto|up to)\b|andar|mein", text.lower())
    return understand(text).max_eta_minutes if said else 0


ALLERGIC = r"(?:al+er+g|allegr|elerg|alarg)\w*|एलर्जी|react(?:ion)?s?(?: badly| severely)?(?= to\b)|intoleran\w*|anaphyla\w*"
CANT_EAT = r"(?:can ?not|can'?t|cant|must not|mustn't|not allowed to) (?:eat|have|digest|tolerate)"
HARMS_ME = (
    r"(?:could|can|would|will|may|might) (?:kill|hurt|harm) (?:me|us|him|her|them|my (?!hunger|appetite))|kills? me|makes? me (?:sick|ill|swell|itch\w*)|makes? my (?:throat|face|lips?|tongue|mouth|skin) (?:swell|itch|close|burn|tight\w*)\w*"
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
FOOD = "(?:peanut|groundnut|moongfali|moongphali|tree nut|nut|milk|doodh|dairy|lactose|egg|anda|ande|gluten|wheat|soya?|shellfish)s?"
FOOD_LIST = rf"((?:{FOOD})(?:(?:, ?| or | and | ?/ ?)(?:any |no |the )?(?:{FOOD}))*)\b"
# Taste, not health: "I don't like peanuts", "skip the eggs", "not in the mood for eggs".
DISLIKED = re.compile(
    r"(?<!don't )(?<!dont )(?<!do not )(?<!not )\b(?:hate|dislike|detest|skip|leave out|exclude|(?:bored|tired|sick) of|no more"
    r"|(?:any|every)thing (?:but|except)|(?:i'm|im|i am|going|staying) off"
    r"|(?:don't|dont|do not|doesn't|doesnt|does not|didn't) (?:really |even )?(?:like|love|enjoy|want|need|fancy|feel like|care for)"
    r"|not (?:really )?(?:in (?:the|a) mood for|in mood for|feeling|craving|eating|having|taking|wanting|keen on|into|a fan of|fond of))"
    rf" (?:to (?:eat|have) |eating |having )?(?:any |the |my |all |some )?{FOOD_LIST}"
)
IN_HINDI = "मूंगफली|मूँगफली|दूध|अंडा|अंडे|अंडों|सोया|झींगा|गेहूं|गेहूँ|काजू|बादाम"
NOT_WANTED_HINDI = re.compile(
    rf"(?<!\S)({IN_HINDI})(?: (?!से |एलर्जी)\S+){{0,2}}? (?:नहीं|मत|ना)(?!\S)(?! (?:है|हैं|मिल|खाता|खाती|खाते|खा सक))"
)
NOW = "(?:for )?(?:today|tonight|now|right now|this (?:time|week|month)|these days|aaj)"
NOT_TODAY = re.compile(
    rf"\b(?:{CANT_EAT}|(?:shouldn't|should not|not supposed to) (?:eat|have)) (?:any |the )?{FOOD_LIST} {NOW}\b"
    rf"|\b{NOW},? (?:i|we) (?:{CANT_EAT}) (?:any |the )?{FOOD_LIST}"
)
MY_BODY = r"(?:me|us|him|her|them|my (?:\w+ )?\w+)"
HURTS = re.compile(
    rf"(?<!don't )(?<!never )(?<!doesn't )\b(?:get|gets|got|feel|feels|fall|falls|become) (?:very |really |so |badly )?(?:sick|ill|itchy|unwell|hives|(?:a |an )?(?:rash|reaction)|swollen|breathless) (?:from|with|after|if|when|by)(?: i| he| she| they)?(?: eating| eat| eats| having| have| has)? {FOOD_LIST}"
    rf"|{FOOD_LIST} (?:is|are) (?:very |really |so |extremely )?(?:dangerous|poison\w*|bad|harmful|unsafe|deadly|fatal|toxic|risky|not safe) (?:for|to) {MY_BODY}"
    rf"|{FOOD_LIST} (?:always )?(?:upsets?|triggers?|hurts?|poisons?) {MY_BODY}"
    rf"|{FOOD_LIST} (?:don't|doesn't|do not|does not|never) (?:suit|agree with) {MY_BODY}"
    rf"|\b(?:doctor|doc|dietician|dietitian|medical\w*)\b[^.!?]{{0,40}}?\b(?:no|avoid|without|stay away from|not (?:to )?(?:eat|have)|banned|forbade|forbidden|stop(?:ped)?(?: eating)?) (?:any |all )?{FOOD_LIST}"
    rf"|\bsensitive to {FOOD_LIST}|\b(?:have|has|need|needs) to (?:avoid|stay away from) {FOOD_LIST}|\bmust (?:avoid|stay away from) {FOOD_LIST}"
    rf"|\b(?:ate|eat|eating|had) {FOOD_LIST}[^.!?]{{0,30}}\b(?:hospital|hives|rash|swell\w*|sick|ill|vomit\w*|ambulance)\b"
    rf"|\b(?:hives|rash|hospital|swell(?:ing)?(?: up)?)\b[^.!?]{{0,12}} (?:with|from|after|because of|due to) {FOOD_LIST}"
    rf"|{FOOD_LIST} (?:khane )?(?:se|khaane se|khake) (?:\w+ )?(?:tabiyat|bimar|beemar|khujli|ulti|dikkat|pareshani|problem)"
)
A_FOOD = re.compile(rf"\b{FOOD}\b|{IN_HINDI}")
NEGATIVE = re.compile(r"\b(?:no(?! more than)|not|never|none|without|avoid|nahi|nahin|mat|bina|hate|minus|stay away|quit|quitting|gave up|giving up|cut out|away|dead|die|hospital|sick|ill|hives|problem|issue)\b|n't\b|नहीं|मत|बिना")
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
    rf"|(?<!can't )(?<!cant )(?<!cannot )(?<!can not )(?<!don't )(?<!never )(?<!not )(?<!shouldn't )\b(?:get|show|give|order|add|want|have|try)(?: me| us)?(?: an?| some| the| any)? (?:{ALLERGEN_WORD})\b(?!\s*(?:allerg|free|makes?|gives?))"
)


def _plain(text: str) -> str:
    return text.lower().replace("’", "'")


def named(text: str) -> set[str]:
    """Every tracked allergen a message names, whatever it says about it, but not food it asks for:
    after Remove, "get me egg fried rice" is no new allergy. "Egg makes me ill" may be."""
    text = ASKED_FOR.sub(" ", _plain(text))
    return {name for word in re.findall(r"[^\W\d_]+(?:[\u0900-\u0963]+\w*)*", text) for name in _foods(word)[0]}


TAKE_OUT = re.compile(
    r"\W*(?:(?:please|pls|ok|can you|could you)\W+)*(?:remove|hold|take out|leave out|skip|drop)\W+(?:the |any |all )?([\w ]+?)"
    r"(?: from (?:it|this|that|the (?:dish|food|order)|my (?:dish|food|order)))?(?:\W+(?:please|pls))?\W*")


def taken_out(text: str) -> set[str]:
    """"Remove peanuts", and nothing else, is a wish for this order. It used to be saved as an allergy."""
    found = TAKE_OUT.fullmatch(_plain(text))
    if not found or mentions_allergy(text):
        return set()
    return {food for item in JOINS.split(found[1]) for food in _foods(item)[0] if not _foods(item)[1]}


def hurts(text: str) -> set[str]:
    """"I get sick from peanuts", "eggs are dangerous for me", "the doctor said no milk"."""
    return {food for m in HURTS.finditer(_plain(text)) for food in _in_list(next(g for g in m.groups() if g))}


def only_today(text: str) -> set[str]:
    """"I can't have peanuts today" is about today. "I can't have peanuts" may be an allergy."""
    found = {food for match in NOT_TODAY.finditer(_plain(text)) for food in _in_list(next(g for g in match.groups() if g))}
    return set() if mentions_allergy(text) else found


def _in_list(foods: str) -> set[str]:
    return {name for item in JOINS.split(foods) for name in _foods(item)[0]}


def names_food(word: str) -> bool:
    names, unknown = _foods(word)
    return bool(names) and not unknown


def avoided(text: str) -> set[str]:
    """"No eggs today", "peanut free please", "I hate peanuts": for this chat, not an allergy for good."""
    found = only_today(text)
    for sentence in re.split(r"[.!?;\n]", _plain(text)):
        if ASKS_ABOUT_A_DISH.search(sentence):
            continue
        for match in NO_ALLERGEN.finditer(sentence):
            if not re.match(AFTER_IS_ELSE, sentence[match.end() :]):
                found |= _in_list(next(g for g in match.groups() if g))
        for match in DISLIKED.finditer(sentence):
            if not re.match(AFTER_IS_ELSE, sentence[match.end() :]):
                found |= _in_list(match[1])
        for match in NOT_WANTED_HINDI.finditer(sentence):
            found |= _in_list(match[1])
    return found


# "My throat closes with peanuts" is about a person. "Peanut chikki" and "I love eggs" are only about food.
ABOUT_SOMEBODY = re.compile(r"\b(?:i|i'm|i've|im|me|my|mine|we|our|us|he|she|he's|she's|his|her|him|they|their|them|mujhe|main|mere|meri|mera)\b|मुझे|मैं|मेरे|मेरी")
LIKES_IT = re.compile(r"(?<!never )(?<!not )\bcan eat\b|\b(?:love|loves|like|likes|craving|crave|enjoy|want|wants|fancy|prefer|favou?rite|order(?:ed)?|usual|pasand|fine|okay|ok|chahiye)\b|पसंद|चाहिए")


def may_avoid(text: str) -> set[str]:
    """Foods in the message that somebody may have to leave out, in words that we can't read well enough.
    If the AI says nothing about them either, we ask it once more."""
    found: set[str] = set()
    if mentions_allergy(text):  # "allergic to eggs, not milk"
        return found
    for sentence in re.split(r"[.!?;,\n।]|\bbut\b", ASKED_FOR.sub(" ", _plain(text))):
        about = NEGATIVE.search(sentence) or ABOUT_SOMEBODY.search(sentence) and not LIKES_IT.search(sentence)
        if about and not ASKS_ABOUT_A_DISH.search(sentence):
            found |= {n for m in A_FOOD.finditer(NOT_ALLERGIC.sub(" ", sentence))
                      if not re.match(AFTER_IS_ELSE, sentence[m.end() :]) for n in _foods(m.group())[0]}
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
                if n and DISLIKED.search(item):  # "allergic to eggs, and I hate peanuts"
                    break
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
    for food in re.findall(rf"(\S+) (?:se|से) (?:mujhe |muje |मुझे )?(?:{ALLERGIC})(?!\w)(?! (?:nahi|nahin|नहीं))", text):
        found |= _foods(food)[0]  # "meetha khana hai par doodh se allergy hai"
    if re.search(rf"(?<!not )\b(?:{ALLERGIC}) to (?:everything|all|every)(?: \w+){{0,3}} (?:allergens?|list)\b|(?<!not )\b(?:{ALLERGIC}) to all (?:the )?allergens\b", text):
        found |= rules.TRACKED
    found |= hurts(text)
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


def mentions_allergy(text: str) -> bool:
    return bool(re.search(ALLERGIC, NOT_ALLERGIC.sub(" ", _plain(text))))


def without_removed(foods: Iterable[str], removed: Iterable[str], text: str) -> set[str]:
    """The AI may repeat a food that the user took off with the Remove button. This is the only
    case where its word is dropped, and never when the newest message names the food again."""
    return set(foods) - (set(removed) - named(text))


def correct(
    tool: str, args: dict, typed: list[str], diet: str, budget: int | None, limit: int | None,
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
