"""An allergy stays until the customer says that it should go: "remove my peanut allergy", "I'm not allergic
to eggs any more". Code reads that, not the AI, and asks once before it removes anything."""

import re

from app.agent import arguments, others, who

REMOVE = re.compile(r"\b(?:remove|delete|erase|clear|forget|drop|get rid of|hata ?do|hatao|hata dijiye|mita ?do|mitao)\b|हटा दो|हटाओ|हटा दीजिए|मिटा दो", re.IGNORECASE)
CURED = re.compile(
    rf"\b(?:not|no longer|isn't|aren't) (?:{arguments.ALLERGIC})|\b(?:don't|doesn't|do not|does not|no longer) have (?:\w+ ){{0,3}}?(?:{arguments.ALLERGIC})"
    rf"|(?:{arguments.ALLERGIC}) (?:is gone|is over|is cured|is wrong|was wrong|nahi hai|nahin hai|नहीं है)"
    r"|\bnot (?:my|an|a|our|his|her) (?:\w+ )?allerg\w*",  # "peanut is not my allergy"
    re.IGNORECASE,
)
# The whole message must be the request. "Remove peanuts from my order, I'm allergic" has words that aren't
# here, so it deletes nothing: a guess may add protection, but never take it away.
PLAIN = set((
    "please pls kindly ok okay hey hi genie can could you i want to would like now yes actually remove delete erase clear forget drop "
    "get rid of hata do hatao dijiye mita mitao the a an my mine our his her their all any every both of for from and or to is are was "
    "allergy allergies allergic i'm im am we're not no longer isn't aren't don't doesn't have has more anymore gone over cured wrong "
    "profile account list saved ki ka ke se hai nahi nahin meri mera mere mujhe sab saari wali bhai it that this too also "
    "मेरी मेरा मुझे की का से है नहीं हटा दो हटाओ दीजिए मिटा सब सारी एलर्जी कृपया"
).split())
MINE = re.compile(r"\b(?:my|mine|i|i'm|im|meri|mera|mujhe)\b(?! (?:\w+ )?(?:" + "|".join(w for w in others.KIND if w.isascii()) + r")\b)|मेरी|मुझे", re.IGNORECASE)
EVERYONE = re.compile(r"\b(?:all|every|sab|saari)\b|सब|सारी", re.IGNORECASE)
WORDS = re.compile(r"[a-z\u0900-\u097f]+(?:'[a-z]+)?")


def _is_plain(plain: str, names: set[str]) -> bool:
    known = {w for name in names for w in WORDS.findall(name.lower())}
    for word in WORDS.findall(plain):
        bare = word.removesuffix("'s")
        if not (word in PLAIN or bare in known or bare in others.KIND or arguments.names_food(bare)):
            return False
    return not re.search(r"\?\s*$", plain) or bool(re.match(r"\W*(?:please )?(?:can|could) you\b", plain))


def asked_to(text: str, mine: set[str], saved: who.People, last: who.People | None = None) -> tuple[who.People, bool]:
    """What the customer wants us to forget, and whether we know whose it is. {} if it is about something else.
    `last` is what we noted from the message before, because "remove the allergy" is then about that."""
    plain = re.sub(r"\b(do|does|is|are)nt\b", r"\1n't", text.lower().replace("’", "'"))
    everyone = {name: foods for name, foods in {who.ME: sorted(mine), **saved}.items() if foods}
    untracked = {f for foods in everyone.values() for f in foods if f.replace("_", " ") in plain}
    if re.search(rf"\b(?:don't|doesn't|not|never|nahi|mat)(?: \w+){{0,3}} (?:{REMOVE.pattern})|(?:{REMOVE.pattern}) (?:mat|nahi|मत|नहीं)", plain, re.IGNORECASE):
        return {}, True
    if REMOVE.search(plain) and re.search(r"\b(?:i'm|im|i am|have|has|hai)\b", plain):
        return {}, True  # "Can you remove the peanuts? I have an allergy"
    wants = REMOVE.search(plain) and re.search(arguments.ALLERGIC, plain) or CURED.search(plain)
    if not wants or not _is_plain(plain, {*saved, *(f.replace("_", " ") for f in untracked)}):
        return {}, True
    named = arguments.named(plain) | untracked
    people = others.named(plain, saved)
    if not people and re.search(r"\b(?!it's|that's)[a-z]+'s (?:\w+ ){0,2}allerg", plain):
        return {}, True  # "Ravi's allergy", and we know no Ravi
    is_mine = bool(MINE.search(plain))
    if people:
        everyone = {n: f for n, f in everyone.items() if n in people or n == who.ME and re.search(r"\b(?:mine|and my|my own|me too)\b", plain)}
    elif others.names_somebody(plain) or re.search(r"\b(?:he|she|they|he's|she's|his|her|their)\b", plain):
        return {}, True  # somebody we have nothing about
    elif not is_mine and not named and not EVERYONE.search(plain):
        everyone = {n: left for n, f in (last or {}).items() if (left := [x for x in f if x in everyone.get(n, [])])} or everyone
    elif is_mine:
        everyone = {n: f for n, f in everyone.items() if n == who.ME}
    wanted = {n: left for n, f in everyone.items() if (left := [x for x in f if not named or x in named])}
    # "Remove the peanut allergy", and both you and a friend have one: we can't know which.
    return wanted, len(wanted) < 2 or bool(people) or bool(EVERYONE.search(plain))


def fine_again(text: str, today: set[str]) -> set[str]:
    """"Actually eggs are fine", after "no eggs today". Only for what was left out for today, never for an
    allergy, and only if the message says nothing else."""
    plain = re.sub(r"[^\w\s'\u0900-\u097f]", " ", text.lower().replace("’", "'"))
    plain = " ".join(re.sub(r"\b(?:actually|ok|okay|no|now|today|again|too|also|please|pls|for me|then|well|sorry|you can|genie)\b", " ", plain).split())
    foods = r"(?P<foods>[\w\u0900-\u097f]+(?: (?:and|or|aur) [\w\u0900-\u097f]+)?)"
    found = re.fullmatch(
        rf"{foods} (?:is|are) (?:fine|alright|allowed|good|ok|okay|all right)|{foods.replace('foods', 'b')} (?:is|are)|i can (?:eat|have) {foods.replace('foods', 'c')}"
        rf"|(?:show|include|allow|add|bring back) {foods.replace('foods', 'd')}|(?:remove|end|drop) (?:my|the) {foods.replace('foods', 'e')} (?:restriction|limit|rule|block|filter)"
        rf"|{foods.replace('foods', 'f')} (?:chalega|chalegi|chalenge|theek hai|kha sakta hoon|kha sakti hoon)|{foods.replace('foods', 'g')} (?:ठीक है|चलेगा|चलेंगे)", plain)
    if not found or found["b"] and not re.search(r"\b(?:ok|okay)\b", text.lower()) or found["d"] and "again" not in text.lower() or text.strip().endswith("?"):
        return set()
    return arguments.named(next(v for v in found.groupdict().values() if v)) & today
