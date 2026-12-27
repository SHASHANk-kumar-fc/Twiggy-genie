"""The diet that the customer says in the chat. The AI passes it on too, but it sometimes forgets, and then
chicken ended up in the order of somebody who had said "I'm vegetarian"."""

import re

from app.agent import arguments, others

VEG = r"(?:veg|vegg?ie|vegetarian|vegan|shakahari|shaakahari)"
WHAT = rf"(?:(?P<jain>jain)|(?P<egg>eggetarian)|(?P<veg>{VEG}))"
HINDI = r"(?:(?P<jain>जैन)|(?P<egg>(?!))|(?P<veg>शाकाहारी|वेज))"
WE = r"(?:i'm|im|i am|we're|we are|main|mai|mein|hum)"
MEAT = r"(?:chicken|mutton|meat|non[ -]?veg\w*|fish|prawns?|beef|pork|lamb|keema)"
MEAT_HINDI = r"(?:चिकन|मटन|मछली|मांस|नॉन ?वेज|नॉनवेज)"

# "I'm vegetarian" stays true. "Veg today" ends as soon as the customer asks for chicken.
IS_ONE = re.compile(
    rf"\b{WE} (?:(?:a|an|also|too|now|strict|strictly|pure|shuddh|completely|totally|100%|basically|from a|only) )*{WHAT}\b(?! (?:food|dinner|lunch|today))"
    rf"|\bi follow (?:a )?(?:strict )?{WHAT.replace('?P<', '?P<b_')}\b"
)
IS_ONE_HINDI = re.compile(rf"(?:मैं|हम) (?:\S+ )?{HINDI}")
NEVER_MEAT = re.compile(
    r"\b(?:i|we) (?:don't|dont|do not|never|can't|cannot|won't) (?:eat|have|touch) (?:any )?(?:meat|non[ -]?veg\w*)\b(?! (?:today|tonight|now|this|on))"
    r"|\b(?:main|hum) (?:meat|non[ -]?veg) nahi"
)
FOR_NOW = re.compile(
    rf"\b(?:only|pure|sirf|just|strictly|shuddh|bas|something|anything|kuch|all|order|want|eat|have|go|going|aaj|today|tonight|show|get|give|me|it's) (?:pure |only )?{WHAT}"
    rf"(?=\s*(?:$|[,.;!?]|(?:food|khana|khaana|dinner|lunch|breakfast|snacks?|meals?|dishes|dish|options?|items?|stuff|today|tonight|only|please|pls|for|under|this|now|hi|hai|dikhao|khilao|chahiye|khana|se)\b))"
    rf"|\b{WHAT.replace('?P<', '?P<b_')} (?:food|khana|khaana|dinner|lunch|breakfast|snacks?|meals?|dishes|options?|items?|stuff|today|tonight|only|please|hi|dikhao|chahiye)\b"
)
FOR_NOW_HINDI = re.compile(rf"(?:आज|सिर्फ|केवल|कुछ) (?:\S+ )?{HINDI}|{HINDI.replace('?P<', '?P<b_')} (?:खाना|खाने|चाहिए|दिखा)")
NO_MEAT = re.compile(
    rf"\b(?:no|without|avoid|skip|(?:don't|dont|do not|can't|cannot) (?:want|eat|have)|not (?:eating|having|in the mood for)) (?:any )?(?:meat|non[ -]?veg\w*)\b"
    r"|\bmeat[ -]?(?:free|less)\b|\b(?:meat|non[ -]?veg) (?:nahi|mat)\b|(?:मांस|नॉन ?वेज) (?:\S+ )?(?:नहीं|मत)"
)
# Only a plain sentence ends "I'm vegetarian". "Chicken is fine for my dad" and "I eat everything except meat" don't.
NOT_ONE = re.compile(
    rf"\W*(?:(?:actually|ok|okay|no|but|sorry|well|now|hey) )*(?:(?:i'm|im|i am|we're|we are|main|mai) (?:(?:not|no longer) (?:a |an |pure |strictly |strict )?{VEG}|(?:a )?nonveg\w*)|i (?:do )?eat (?:meat|nonveg\w*|chicken))"
    r"(?: (?:any ?more|now|too|also|hoon|hun))*\W*"
)
WANTS_MEAT = re.compile(rf"\b{MEAT}\b|\beggs?\b|\bomelette\b|{MEAT_HINDI}")
ASKS = re.compile(r"^\W*(?:is|are|was|does|do|did|has|have|kya) (?:it|this|that|they|these|those|there|the|you|yeh|ye)\b")
SOMEONE = re.compile(r"\b(?:he|she|they|he's|she's|they're|him|her|them|who|who's)\b")
WITH_ME = re.compile(r"\b(?:me|i|us|myself) and\b|\band (?:me|i)\b|\bfor (?:us|both|all of us)\b|\bwe\b")
CLAUSES = re.compile(r"[,.;!?\n।]|\b(?:but|(?<!me )(?<!\bi )and(?! (?:me|i)\b)|because|lekin|aur|so)\b")


GIVES_UP = re.compile(r"\b(?:except|but not|gave up|given up|giving up|stopped|quit\w*|left|avoid\w*|off|against)\b")
LAST_WORD = rf"(?:{MEAT}|{MEAT_HINDI})"


def _gives_up(clause: str) -> bool:
    """"I gave up meat", not "chicken without egg": the meat has to come after the "no"."""
    for no in (*arguments.NEGATIVE.finditer(clause), *GIVES_UP.finditer(clause)):
        if re.match(rf"\W*(?:\w+ ){{0,3}}?{LAST_WORD}", clause[no.end() :]):
            return True
    return bool(re.search(rf"{LAST_WORD} (?:\S+ )?(?:nahi|mat|नहीं|मत)", clause))


def is_sure(text: str) -> bool:
    """"I gave up meat", or two kinds of it, can only mean a diet. "No fish" may be about fish."""
    kinds = set(re.findall(rf"{MEAT}|{MEAT_HINDI}", re.sub(r"\bnon[ -]?veg", "nonveg", text.lower())))
    return len(kinds) > 1 or any(k.startswith(("meat", "nonveg", "मांस", "नॉन")) for k in kinds) or bool(VEG_WORD.search(text.lower()))


def _which(match: re.Match) -> str:
    named = {k.removeprefix("b_") for k, v in match.groupdict().items() if v}
    return "jain" if "jain" in named else "eggetarian" if "egg" in named else "veg"


REPORTED = re.compile(r"\b(?:says?|said|saying|thinks?|thought|told|tells?|claims?|believes?|jok\w+|pretend\w*|if|kehta|kehti|bola|boli)\b")


def said(text: str) -> dict | None:
    """{"is": "veg", "always": True} for "I'm vegetarian", {"is": ""} for "chicken is fine", or None if the
    message says nothing about it. "My friend is vegetarian" isn't about the customer."""
    text = re.sub(r"\bnon[ -]?veg", "nonveg", text.lower().replace("’", "'"))  # it isn't "veg food"
    found: dict | None = None
    meat = ends = False
    for clause in CLAUSES.split(text):
        if ASKS.search(clause):
            continue
        no_meat = NO_MEAT.search(clause) or NEVER_MEAT.search(clause)
        if NOT_ONE.fullmatch(clause):
            ends = True
            continue
        mine = IS_ONE.search(clause) or IS_ONE_HINDI.search(clause)
        if mine or NEVER_MEAT.search(clause):
            found = {"is": _which(mine) if mine else "veg", "always": True}
        elif (others.names_somebody(clause) or SOMEONE.search(clause)) and not WITH_ME.search(clause):
            meat |= bool(WANTS_MEAT.search(clause)) and not no_meat and not _gives_up(clause)
        elif no_meat:
            found = found or {"is": "veg", "always": False}
        elif wish := re.fullmatch(rf"\W*{WHAT}\W*", clause) or FOR_NOW.search(clause) or FOR_NOW_HINDI.search(clause):
            found = found or {"is": _which(wish), "always": False}
        elif WANTS_MEAT.search(clause) and not arguments.NEGATIVE.search(clause) and not _gives_up(clause):
            meat = True
    if ends and not found and not REPORTED.search(text):  # not "my wife says, I eat meat", nor "not vegetarian, I'm vegan"
        return {"is": "", "always": True}
    if meat:  # "veg for my friend and chicken for me" is for both
        return {"is": "", "always": False}
    return found


GUEST = re.compile(
    rf"\b(?:(?:one|two|some|half|most|the other|another|both)(?: of (?:us|them))?|he|she|they|who|my (?:\w+ )?\w+|our (?:\w+ )?\w+)(?:'s|'re| is| are) "
    rf"(?:(?:a|an|also|strict|strictly|pure|completely|totally|both|all) )*{WHAT}\b(?! (?:food|dinner|lunch|restaurant))")
VEGAN = re.compile(r"(?<!not )(?<!not a )(?<!non-)(?<!non )\bvegan\b", re.IGNORECASE)


def of_guests(text: str) -> dict | None:
    """"Lunch for three, one is Jain", "for my mother, she's vegetarian": the food has to suit them too. Not if
    everybody gets something else ("one veg and one chicken"), or if the order is only for the customer."""
    text = re.sub(r"\bnon[ -]?veg", "nonveg", text.lower().replace("’", "'"))
    found = GUEST.search(text)
    if not found or WANTS_MEAT.search(re.sub(r"\beggs?\b", "", text)) or re.search(r"\b(?:only|just) for (?:me|myself)\b|\bnot for (?:him|her|them)\b|\?\s*$", text):
        return None
    return {"is": _which(found), "always": False}


VEG_WORD = re.compile(rf"\b(?:{VEG}|jain|eggetarian)\b(?=\s*(?:$|[,.;!?]|(?:here|by|guy|girl|person|family|household|only|since|for|me|now|and|but|so|person|diet|hoon|hai)\b))|शाकाहारी|जैन")


def unread(text: str) -> bool:
    """The message has words about a diet that `said` can't read: "I gave up meat", "vegetarian here"."""
    if said(text):
        return False
    plain = re.sub(r"\bnon[ -]?veg", "nonveg", text.lower().replace("’", "'"))
    for clause in CLAUSES.split(plain):
        if ASKS.search(clause) or (others.names_somebody(clause) or SOMEONE.search(clause)) and not WITH_ME.search(clause):
            continue
        if _gives_up(clause) or VEG_WORD.search(clause):
            return True
    return False


def in_chat(messages: list[dict]) -> set[str]:
    """The diets in force now. "Chicken biryani" ends "veg today", but not "I'm vegetarian"."""
    always = today = ""
    for m in messages:
        if not (new := m.get("diet")):
            continue
        if new["is"]:
            always, today = (new["is"], "") if new["always"] else (always, new["is"])
        else:
            always, today = "" if new["always"] else always, ""
    return {always, today} - {""}
