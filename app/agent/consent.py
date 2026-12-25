"""Decides in code, not in the AI, whether a message is a clear yes."""

import re
import unicodedata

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


# Any other symbol, such as a thumbs down or a cross, makes the message unclear.
FRIENDLY_SYMBOLS = "👍👌✅🙏🙂😊😀❤️🏻🏼🏽🏾🏿"


def _words(text: str) -> list[str]:
    text = text.lower()
    # "do" means "two" in Hindi, so allow it only in "kar do" and "do it".
    text = re.sub(r"\b(?<!do )kar do\b", "karo", text)
    text = re.sub(r"\bdo it\b", "confirm", text)
    text = text.replace("कर दो", "करो")  # the same for "दो"
    # Hindi vowel signs are not letters to `re`, so its words need their own pattern.
    return re.findall(r"[\u0900-\u0963\u0966-\u097f]+|[^\W_]+", text)


def is_clear_yes(text: str) -> bool:
    """'yes, but make it two' is not a clear yes: 'but' and 'two' aren't listed."""
    words = _words(text)
    symbols = (c for c in text if unicodedata.category(c) in ("So", "Sk", "Cn", "Sm"))
    if any(c not in FRIENDLY_SYMBOLS for c in symbols):
        return False
    if sum(w in ("ha", "haa") for w in words) > 1:  # "ha ha" is laughter; one "ha" is a yes
        return False
    if "?" in text or not words or any(w not in YES | HARMLESS for w in words):
        return False
    return bool(set(words) & YES) or is_explicit(text)


def is_explicit(text: str) -> bool:
    """'confirm' or 'place the order' is clear even some messages later.
    A bare 'yes' only counts right after we asked."""
    words = set(_words(text))
    return bool(words & {"confirm", "confirmed"}) or {"place", "order"} <= words
