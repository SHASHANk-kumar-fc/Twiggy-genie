"""An allergy stays until the customer says that it should go: "remove my peanut allergy", "I'm not allergic
to eggs any more". Code reads that, not the AI, and asks once before it removes anything."""

import re

from app.agent import arguments, others, who

REMOVE = re.compile(r"\b(?:remove|delete|forget|clear|erase|drop|take (?:off|out|away)|get rid of|hata\w*|mita\w*|nikal\w*)\b|हटा|मिटा|निकाल", re.IGNORECASE)
DONT = re.compile(r"\b(?:don't|dont|do not|never|not|mat|nahi) (?:\w+ )?(?:remove|delete|forget|clear|erase|drop|take|hata\w*|mita\w*)\b|(?:हटा|मिटा)\S* (?:मत|नहीं)|\b(?:hata\w*|mita\w*) (?:mat|nahi)\b", re.IGNORECASE)
CURED = re.compile(
    rf"\b(?:not|no longer|isn't|aren't|never) (?:\w+ )?(?:{arguments.ALLERGIC})|\b(?:don't|doesn't|do not|does not) have (?:\w+ ){{0,3}}?(?:{arguments.ALLERGIC})"
    rf"|\b(?:{arguments.ALLERGIC})(?: to \w+)? (?:is |was )?(?:gone|over|cured|wrong|a mistake|nahi|nahin)\b|(?:एलर्जी) नहीं",
    re.IGNORECASE,
)
QUESTION = re.compile(r"\?\s*$|^\W*(?:if|agar|is|are|am|do|does|can i eat)\b", re.IGNORECASE)
MINE = re.compile(r"\b(?:my|mine|i|i'm|im|me|meri|mera|mujhe|main)\b(?! (?:\w+ )?(?:friend|wife|husband|son|daughter|mother|father|brother|sister|kid|guest|cousin|colleague|mom|dad|partner|beti|beta|dost|biwi|pati)\b)|मेरी|मुझे", re.IGNORECASE)
EVERYONE = re.compile(r"\b(?:all|every|everyone's|everybody's|sab|saari|saare)\b|सब|सारी", re.IGNORECASE)


def asked_to(text: str, mine: set[str], saved: who.People, last: who.People | None = None) -> tuple[who.People, bool]:
    """What the customer wants us to forget, and whether we know whose it is. {} if it is about something else.
    `last` is what we noted from the message before, because "remove the allergy" is then about that."""
    plain = text.lower().replace("’", "'")
    about = arguments.mentions_allergy(plain) or re.search(arguments.ALLERGIC, plain)
    wants = REMOVE.search(plain) and not DONT.search(plain) and about or CURED.search(plain)
    if not wants or QUESTION.search(plain) or (CURED.search(plain) and arguments.allergies(plain)):
        return {}, True
    everyone = {name: foods for name, foods in {who.ME: sorted(mine), **saved}.items() if foods}
    named = arguments.named(plain) | {f for foods in everyone.values() for f in foods if f.replace("_", " ") in plain}
    people = others.named(plain, saved)
    if not people and re.search(r"\b(?!it's|that's|what's|let's)\w+'s (?:\w+ ){0,2}allerg", plain):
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
