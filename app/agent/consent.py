"""Decides in code, not in the AI, whether a message is a clear yes, and to which question."""

import re

YES = {
    "yes", "yeah", "yep", "yup", "ok", "okay", "sure", "confirm", "confirmed", "proceed",
    "haan", "han", "ha", "haa", "ji", "bilkul", "theek", "thik",
    "हाँ", "हां", "जी", "बिल्कुल", "ठीक",
}
# Words that may stand beside a yes without changing the order.
HARMLESS = {
    "please", "pls", "place", "the", "it", "my", "this", "that", "order", "go", "ahead", "now",
    "just", "hai", "kar", "karo", "kardo", "dijiye", "thanks", "thank", "you", "cool",
    "great", "good", "and", "है", "करो", "दीजिए", "ऑर्डर",
}
# Hindi vowel signs are not letters to `re`, so its words need their own pattern.
WORD = re.compile(r"[\u0900-\u0963\u0966-\u097f]+|[^\W_]+")
# Everything else that may appear. Any other sign, such as 👎, "?" or ":(", makes it unclear.
FRIENDLY = re.compile(r"[\s.,।…'\-]|:\)|(?<=\w)!+|[👍👌✅🙏🙂😊😀❤🏻🏼🏽🏾🏿\ufe0f\u200d]")
REFUSES = re.compile(
    r"\b(no|nope|nah|nahi|nahin|mat|not|never ?mind|don'?t|dont|cancel|stop|wait|leave it|forget it"
    r"|rehne do)\b|नहीं|मत",
    re.IGNORECASE,
)
ABOUT_ORDERING = re.compile(r"\b(place|confirm|order)\b", re.IGNORECASE)
ABOUT_SOMETHING_ELSE = re.compile(
    r"\b(cancel|empty|clear|remove|change|swap|replace|another|else|different|instead|search)\b",
    re.IGNORECASE,
)


def _words(text: str) -> list[str]:
    text = text.lower()
    # "do" means "two" in Hindi, so allow it only in "kar do" and "do it".
    text = re.sub(r"\b(?<!do )kar do\b", "karo", text)
    text = re.sub(r"\bdo it\b", "confirm", text)
    text = text.replace("कर दो", "करो")  # the same for "दो"
    return WORD.findall(text)


def is_clear_yes(text: str) -> bool:
    """'yes, but make it two' is not a clear yes: 'but' and 'two' aren't listed."""
    words = _words(text)
    if FRIENDLY.sub("", WORD.sub("", FRIENDLY.sub(" ", text))):
        return False
    if not words or any(w not in YES | HARMLESS for w in words):
        return False
    if sum(w in ("ha", "haa") for w in words) > 1:  # "ha ha" is laughter; one "ha" is a yes
        return False
    return bool(set(words) & YES) or is_explicit(text)


def is_explicit(text: str) -> bool:
    """'confirm' or 'place the order' is clear even some messages later.
    A bare 'yes' only counts right after we asked."""
    words = set(_words(text))
    return bool(words & {"confirm", "confirmed"}) or {"place", "order"} <= words


def may_confirm_later(text: str, last_reply: str) -> bool:
    """The preview was some messages ago. "yes, confirm" may answer a newer question, such as
    "shall I empty your cart?". "Confirm my order" can only mean the order."""
    if not is_explicit(text):
        return False
    questions = re.findall(r"[^.!?\n]*\?", last_reply)
    return "order" in _words(text) or not questions or bool(
        ABOUT_ORDERING.search(questions[-1]) and not ABOUT_SOMETHING_ELSE.search(questions[-1])
    )


def is_yes_to_cancel(text: str) -> bool:
    """The answer to "cancel this order?". "yes, cancel it" and "cancel it" both count."""
    rest = re.sub(r"\bcancel\b", "confirm", text, flags=re.IGNORECASE)
    return "place" not in _words(text) and is_clear_yes(rest)


def refuses(text: str) -> bool:
    return bool(REFUSES.search(text))
