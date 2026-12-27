"""An allergy, or just not today? "I'm allergic to peanuts" is kept until the customer removes it, "no peanuts
today" ends with the chat. If it could be either ("I can't eat peanuts"), it is kept too, because forgetting an
allergy is worse than keeping one too many. Then we say how to undo it: "just today"."""

import re

from app.agent import arguments, consent

# How "allergy" is written in other Indian scripts, and what happens to somebody who has one.
SAYS_SO = re.compile(
    r"এলার্জি|অ্যালার্জি|અલર્જી|એલર્જી|ॲलर्जी|अॅलर्जी|अलर्जी|ऍलर्जी|அலர்ஜி|ஒவ்வாமை|అలర్జీ|అలెర్జీ|ಅಲರ್ಜಿ|അലർജി|അലര്‍ജി|ਐਲਰਜੀ|ଆଲର୍ଜି"
    r"|\b(?:throat|lips?|tongue|face|eyes?) (?:\w+ )?(?:close[sd]?|closing|swells?|swelling|swollen|itch\w*)|\b(?:swell up|hives|rash(?:es)?|epi-?pen)\b"
    r"|\bclos\w+ (?:my|his|her|their) throat\b|\bcan(?:'t|not) breathe\b|\bbreak out\b|\bc(?:o)?eliac\b|\b(?:hospital|die|died|deadly|fatal)\b",
    re.IGNORECASE,
)
ME_TOO = re.compile(r"\b(?:me too|same|also|as well|so (?:am|do) i|too|bhi)\b|भी", re.IGNORECASE)
ONLY_TODAY = re.compile(
    r"\b(?:just|only|sirf|bas) (?:for )?(?:today|now|tonight|this (?:time|order|meal)|aaj)\b|\b(?:today only|for today|for now|this time only)\b"
    r"|\b(?:just )?(?:a preference|don'?t like (?:it|them)|a dislike|my taste)\b|\baaj ke liye\b|(?:सिर्फ|बस|केवल) (?:\S+ )?आज|आज के लिए",
    re.IGNORECASE,
)
NOT_ONLY = re.compile(
    r"\bnot (?:just|only)\b|\bnot for today\b|\b(?:permanent\w*|always|forever|for good|for life|serious\w*|severe\w*|hamesha|medical|every ?day)\b|हमेशा|सिर्फ (?:\S+ )?(?:आज )?(?:के लिए )?नहीं",
    re.IGNORECASE,
)
# What may stand in an answer. If there is more, such as "just today, show me biryani", the AI goes on with it.
ANSWER = set((
    "yes yeah yep yup ya haan han ha haa ji sure right correct exactly bilkul no nope nah nahi nahin not it it's its is isn't "
    "an a the allergy allergies allergic to of i i'm im am have has my me mine for just only today now tonight this time really "
    "actually please thanks thank you food medical preference taste mood don't dont like want them both that aaj ke liye hai "
    "sirf bas mujhe se and but save both are all these they theek ok okay severe serious bad permanent always forever good order "
    "meal life hamesha dislike हाँ हां जी नहीं आज के लिए है एलर्जी सिर्फ मुझे से बस"
).split())


def says_allergy(text: str, before: list[dict]) -> bool:
    """Do the words say that it is an allergy? `before` is the chat so far."""
    plain = text.lower().replace("’", "'")
    if (
        arguments.mentions_allergy(plain) or SAYS_SO.search(plain) or arguments.hurts(plain)
        or re.search(rf"\b(?:{arguments.HARMS_ME})", plain)
    ):
        return True
    if len(plain.split()) > 8 or consent.refuses(plain):
        return False
    said = [m for m in before if m["role"] in ("user", "assistant") and m.get("content")]
    # "Do you have any allergies?" - "Peanuts"
    asked = re.findall(r"[^.!?\n]*\?", said[-1]["content"]) if said and said[-1]["role"] == "assistant" else []
    if asked and len(plain.split()) <= 4 and arguments.mentions_allergy(asked[-1]):
        return True
    # "My friend is allergic to peanuts" - "Me too"
    return bool(ME_TOO.search(plain)) and any(arguments.mentions_allergy(m["content"]) for m in said if m["role"] == "user")


def is_clear(food: str, text: str, clear: bool, told: set[str]) -> bool:
    """"I'm allergic to eggs, and I hate peanuts" is clear about the eggs only."""
    return clear and (food in told or not told or food not in arguments.named(text))


def answered(text: str) -> bool | None:
    """The answer to "if it's only for today, say just today". Only words like these undo it: a bare "no", or
    anything we don't understand, keeps the allergy. None if the message is about something else."""
    plain = text.lower().replace("’", "'")
    if consent.is_explicit(plain):  # "place the order"
        return None
    if NOT_ONLY.search(plain) or arguments.mentions_allergy(plain):
        return True
    if ONLY_TODAY.search(plain) or re.search(rf"\b(?:not|isn't|no) (?:an? |really an? )?(?:{arguments.ALLERGIC})|(?:एलर्जी|allergy) (?:नहीं|nahi)", plain):
        return False
    return None


def is_only_an_answer(text: str, asked: set[str]) -> bool:
    if arguments.named(text) - asked:  # "just today, and no eggs"
        return False
    words = re.findall(r"[\w\u0900-\u097f']+", text.lower().replace("’", "'"))
    return all(w in ANSWER or arguments.named(w) for w in words)
