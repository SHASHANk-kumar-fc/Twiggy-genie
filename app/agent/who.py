"""Whose allergy is it? The AI reads that from the message, because words can say "me too" in endless
ways. It is sometimes wrong, so its answer never decides what is safe: every food in it is blocked for
everyone in this chat. It only decides what is kept: "me" for good, and the others as something to ask
about later, see others.py."""

import re

from app.agent import arguments, phrases
from app.services import rules

ME = "me"
MOST = 12  # people, and foods for each

FIELDS = {
    "people": {
        "type": "array",
        "description": "Everyone with an allergy in the newest message, one entry each. Send it whenever the "
        "message mentions one. \"My wife is allergic to milk, same for me, and a friend is coming\": "
        "[{\"who\": \"me\", \"allergies\": [\"milk\"]}, {\"who\": \"wife\", \"allergies\": [\"milk\"]}].",
        "items": {
            "type": "object",
            "properties": {
                "who": {
                    "type": "string",
                    "description": "\"me\" for the customer. Otherwise the customer's own words, not translated or "
                    "shortened: Ravi, younger daughter, beti. Use the name from the facts if the person is there. If it isn't clear whose "
                    "allergy it is, send \"me\".",
                },
                "allergies": {
                    "type": "array", "items": {"type": "string"},
                    "description": "Foods this person is allergic to or must not eat, in English.",
                },
            },
            "required": ["who", "allergies"],
        },
    },
    "not_wanted": {
        "type": "array", "items": {"type": "string"},
        "description": "Foods that somebody doesn't want or doesn't like, without an allergy: \"no eggs today\", \"I hate peanuts\".",
    },
}
CHECK = FIELDS | {
    "wanted": {
        "type": "array", "items": {"type": "string"},
        "description": "Foods from the list that somebody wants to eat, or that the message only mentions.",
    },
    "diet": {
        "type": "string", "enum": ["veg", "jain", "eggetarian", "none"],
        "description": "The customer's own diet or wish: \"veg\" if they eat no meat, now or always (\"I gave up meat\", \"no chicken "
        "or mutton for me\"). \"none\" if the message says nothing like that about the customer.",
    },
}
TOOL = {
    "type": "function", "name": "note_people", "strict": False,
    "description": "Notes who has which allergy.",
    "parameters": {"type": "object", "properties": CHECK, "required": ["people", "not_wanted", "wanted", "diet"]},
}
ASK_AGAIN = """You read one message to a food ordering app and call note_people. List everyone the message \
says has an allergy, and the customer as "me". Foods that they only don't want or don't like go in \
not_wanted. Read carefully whose allergy it is: "same for me", "me too" or \
"so do I" means that the customer has it too. Use only what the newest message says. \
If a question follows it, make sure that your answer covers everything the question names."""

IS_ME = {"", "me", "i", "myself", "self", "mine", "user", "customer", "the customer", "unknown", "unsure", "unclear", "mujhe", "main"}
IS_ALL = {"we", "us", "both", "everyone", "everybody", "all", "all of us", "both of us", "family", "sab", "hum"}

People = dict[str, list[str]]


def read(sent: object) -> People:
    """The AI's list, without anything we can't use. Broken entries are left out."""
    found: People = {}
    for entry in sent[:MOST] if isinstance(sent, list) else []:
        foods = entry.get("allergies") if isinstance(entry, dict) else None
        if not isinstance(foods, list | str) or not (foods := clean(foods)):
            continue
        # Kept as the customer said it: "Ravi", "younger daughter", "beti".
        who = " ".join(re.sub(r"[^\w\u0900-\u097f '-]|_", " ", str(entry.get("who") or "")).split())
        who = re.sub(r"^(?:my|our|the|a|an|his|her|meri|mera|mere) ", "", who, flags=re.IGNORECASE)[:40].strip()
        for name in [ME] if who.lower() in IS_ME else [ME, who] if who.lower() in IS_ALL else [who]:
            merge(found, {name: foods})
    return found


def clean(foods: list | str) -> list[str]:
    foods = [foods] if isinstance(foods, str) else [str(f)[:40] for f in foods[:MOST]]
    nothing = {"none", "no", "nothing", "null", "unknown", "not_told", "na"}
    return sorted(set(rules.clean_allergens(foods)) - nothing)


def merge(known: People, new: People) -> People:
    for name, foods in new.items():
        name = next((n for n in known if n.lower() == name.lower()), name)  # "ravi" is "Ravi"
        known[name] = sorted({*(known.get(name) or []), *(foods or [])})
    return known


def in_chat(messages: list[dict]) -> People:
    known: People = {}
    for m in messages:
        merge(known, m.get("people") or {})
    return known


def guests(known: People) -> set[str]:
    return {food for name, foods in known.items() if name != ME for food in foods}


def said(known: People) -> set[str]:
    return {food for foods in known.values() for food in foods or []}


def is_missing(text: str, heard: set[str], known: People) -> bool:
    """The words mention an allergy, or a food to leave out, that isn't in the AI's list."""
    return bool(heard - said(known)) or not known and arguments.mentions_allergy(text)


def as_fact(known: People) -> str:
    lines = [f"{name}: {', '.join(foods)}" for name, foods in known.items() if foods]
    return f"\nAllergies told in this chat: {'; '.join(lines)}." if lines else ""


def with_names(known: People, lang: int, between: str = ", ") -> str:
    you = phrases.say("you", lang)
    return between.join(f"**{phrases.foods(foods, lang)}** ({you if name == ME else name})" for name, foods in known.items() if foods)


def understood(saved: set[str], new: People, lang: int, unclear: bool = False) -> str:
    """Says whose allergy we think it is, so that the customer can see a mistake."""
    lines = [phrases.say("saved", lang, foods=phrases.foods(saved, lang))] if saved else []
    all_new = saved | {food for name, foods in new.items() if name != ME for food in foods}
    unknown = all_new - rules.TRACKED
    theirs = [
        f"**{phrases.foods(set(foods) & rules.TRACKED, lang)}** ({name})" for name, foods in new.items()
        if name != ME and set(foods) & rules.TRACKED and not (name.lower() in IS_ALL and saved >= set(foods))
    ]
    if theirs:
        lines.append(phrases.say("avoiding", lang, foods=", ".join(theirs)))
    if unknown:  # never say that we avoid something we can't see
        lines.append(phrases.say("cannot", lang, foods=phrases.foods(unknown, lang)))
    if unclear and all_new & rules.TRACKED:
        lines.append(phrases.say("only today?", lang))
    return " ".join([*lines, phrases.say("wrong", lang)]) if lines else ""
