"""Who eats, and what each of them is allergic to. The AI reads that from the message, because words
can say "me too" in endless ways. It is sometimes wrong, so its answer never decides what is safe: every
food in it is blocked for everyone in this chat. It only decides what is saved for the next chat."""

import re

from app.agent import arguments, people, phrases
from app.services import rules

ME = "me"
SOMEONE = "someone"  # the words mention somebody, but the AI didn't say who
MOST = 12  # people, and foods for each

FIELDS = {
    "people": {
        "type": "array",
        "description": "Everyone the newest message says is eating or has an allergy, one entry each. "
        "Send it whenever the message mentions an allergy or another person. \"My wife is allergic to milk, "
        "same for me, and a friend is coming\": [{\"who\": \"me\", \"allergies\": [\"milk\"]}, {\"who\": \"wife\", "
        "\"allergies\": [\"milk\"]}, {\"who\": \"friend\"}].",
        "items": {
            "type": "object",
            "properties": {
                "who": {
                    "type": "string",
                    "description": "\"me\" for the customer. Otherwise one or two words, like wife, daughter or "
                    "Ravi. Use the name from the facts if the person is there. If it isn't clear whose "
                    "allergy it is, send \"me\".",
                },
                "allergies": {
                    "type": "array", "items": {"type": "string"},
                    "description": "Foods this person is allergic to or must not eat, in English. [] only if the "
                    "customer said that this person has none. Leave it out if we weren't told.",
                },
            },
            "required": ["who"],
        },
    },
    "not_wanted": {
        "type": "array", "items": {"type": "string"},
        "description": "Foods to leave out only for now, without an allergy: \"no eggs today\".",
    },
}
TOOL = {
    "type": "function", "name": "note_people", "strict": False,
    "description": "Notes who is eating and who has which allergy.",
    "parameters": {"type": "object", "properties": FIELDS, "required": ["people"]},
}
ASK_AGAIN = """You read one message to a food ordering app and call note_people. List everyone the message \
says is eating or has an allergy, and the customer as "me" if they have one. Read carefully whose allergy it \
is: "same for me", "me too" or "so do I" means that the customer has it too. If the message answers our \
question about someone's allergies, it is about that person, unless it says otherwise. Use only what the \
newest message says."""

IS_ME = {"", "me", "i", "myself", "self", "mine", "user", "customer", "the customer", "unknown", "unsure", "unclear", "mujhe", "main"}
IS_ALL = {"we", "us", "both", "everyone", "everybody", "all", "all of us", "both of us", "family", "sab", "hum"}
HAS_NONE = re.compile(
    r"\b(?:no|none|nothing|not|isn't|doesn't|don't|without|any(?:thing)?|everything|fine|nahi|nahin|koi|kuch bhi|sab kuch)\b|नहीं|कुछ भी"
)

People = dict[str, list[str] | None]  # None: we don't know yet


def read(sent: object, text: str) -> People:
    """The AI's list, without anything we can't use. Broken entries are left out."""
    found: People = {}
    for entry in sent[:MOST] if isinstance(sent, list) else []:
        if not isinstance(entry, dict):
            continue
        who = re.sub(r"[^\w ]|_", " ", str(entry.get("who") or "").lower())
        who = re.sub(r"^(?:my|our|the|a|an|his|her|meri|mera|mere) ", "", " ".join(who.split()))[:24].strip()
        foods = entry.get("allergies")
        foods = clean(foods) if isinstance(foods, list | str) else None
        # An empty list often only means that nothing was said, and then we should still ask.
        if foods == [] and not HAS_NONE.search(text.lower().replace("’", "'")):
            foods = None
        for name in [ME] if who in IS_ME else [ME, who] if who in IS_ALL else [who]:
            merge(found, {name: foods})
    return found


def clean(foods: list | str) -> list[str]:
    foods = [foods] if isinstance(foods, str) else [str(f)[:40] for f in foods[:MOST]]
    nothing = {"none", "no", "nothing", "null", "unknown", "not_told", "na"}
    return sorted(set(rules.clean_allergens(foods)) - nothing)


def merge(known: People, new: People) -> People:
    for name, foods in new.items():
        old = known.get(name)
        known[name] = old if foods is None else sorted({*(old or []), *foods})
    return known


def without_repeats(found: People, earlier: People, text: str) -> People:
    """The AI may list a friend from an older order again. We only ask about those who eat now."""
    if people.someone_else_eats(text):
        return found
    return {
        name: foods for name, foods in found.items()
        if foods is not None or name not in earlier or name in text.lower()
    }


def in_chat(messages: list[dict]) -> People:
    known: People = {}
    for m in messages:
        merge(known, m.get("people") or {})
    return known


def guests(known: People) -> set[str]:
    return {food for name, foods in known.items() if name != ME for food in foods or []}


def said(known: People) -> set[str]:
    return {food for foods in known.values() for food in foods or []}


def is_missing(text: str, heard: set[str], known: People, answers: bool) -> bool:
    """The words mention a person or an allergy that isn't in the AI's list."""
    if heard - said(known):
        return True
    if people.someone_else_eats(text) and not known.keys() - {ME}:
        return True
    # "No, he has none" answers our question too.
    return not known and (arguments.mentions_allergy(text) or answers and bool(HAS_NONE.search(text.lower())))


def to_ask(messages: list[dict]) -> list[str]:
    """Those who eat this time, whose allergies we don't know, and whom we didn't ask about yet. Only
    if the customer mentioned them. After an order it starts again, for those we still don't know."""
    start = max((i for i, m in enumerate(messages) if m.get("ordered")), default=-1) + 1
    known, now = in_chat(messages), messages[start:]
    asked = {name for m in now for name in m.get("asked", [])}
    mentioned = [name for name in in_chat(now) if name != ME]
    if not mentioned and any(people.someone_else_eats(m["content"]) for m in now if m["role"] == "user"):
        mentioned = [SOMEONE]
    return [name for name in mentioned if known.get(name) is None and name not in asked]


def as_fact(known: People) -> str:
    lines = [
        f"{name}: {'not told yet' if foods is None else ', '.join(foods) or 'no allergies'}"
        for name, foods in known.items() if name != ME or foods
    ]
    return f"\nAllergies told in this chat: {'; '.join(lines)}." if lines else ""


def understood(saved: set[str], new: People, lang: int) -> str:
    """Says whose allergy we think it is, so that the customer can see a mistake."""
    lines = [phrases.say("saved", lang, foods=phrases.foods(saved, lang))] if saved else []
    all_new = saved | {food for name, foods in new.items() if name != ME for food in foods or []}
    unknown = all_new - rules.TRACKED
    theirs = [
        f"**{phrases.foods(set(foods) & rules.TRACKED, lang)}** ({name})" for name, foods in new.items()
        if name != ME and set(foods or []) & rules.TRACKED and not (name in IS_ALL and saved >= set(foods))
    ]
    if theirs:
        lines.append(phrases.say("avoiding", lang, foods=", ".join(theirs)))
    if unknown:  # never say that we avoid something we can't see
        lines.append(phrases.say("cannot", lang, foods=phrases.foods(unknown, lang)))
    return " ".join([*lines, phrases.say("wrong", lang)]) if lines else ""
