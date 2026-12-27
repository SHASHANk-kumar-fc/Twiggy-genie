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
# "ok" is also said to end a chat. Beside a polite word, or to a cancel question, it isn't enough.
WEAK = {"ok", "okay", "sure", "yeah", "theek", "thik", "ठीक", "confirm", "confirmed", "proceed"}
POLITE = {"thanks", "thank", "you", "great", "good", "cool"}
# Hindi vowel signs are not letters to `re`, so its words need their own pattern.
WORD = re.compile(r"[\u0900-\u0963\u0966-\u097f]+|[^\W_]+")
# Everything else that may appear. Any other sign, such as 👎, "?" or ":(", makes it unclear.
FRIENDLY = re.compile(r"[\s,।'\-]|(?<!\.)\.(?!\.)|:\)|(?<=\w)!+|[👍👌✅🙏🙂😊😀❤🏻🏼🏽🏾🏿\ufe0f\u200d]")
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
    if words[-1] == "and":  # still typing
        return False
    if "confirmed" in words and {"order", "you"} & set(words) and not {*words} & (YES - {"confirmed"}):
        return False  # "order confirmed", "thanks, you confirmed my order" tell us something
    if sum(w in ("ha", "haa") for w in words) > 1:  # "ha ha" is laughter; one "ha" is a yes
        return False
    if is_explicit(text):
        return True
    said = set(words) & YES
    # "yeah sure, great, thanks" may be the end of the chat, or a joke.
    return bool(said - WEAK if POLITE & set(words) else said)


def is_sure_yes(text: str) -> bool:
    """For something that can't be undone, such as deleting an allergy. "Ok" and "sure" aren't enough."""
    text = re.sub(r"(?i)\b(?:remove|delete) (?:it|that|them|this)\b|\b(?:remove|delete|hata do|hatao)\b|हटा दो|हटाओ", " ", text)
    return is_clear_yes(text) and not is_explicit(text) and bool(set(_words(text)) & (YES - WEAK))


def is_explicit(text: str) -> bool:
    """'confirm' or 'place the order' is clear even some messages later.
    A bare 'yes' only counts right after we asked."""
    words = set(_words(text))
    return "confirm" in words or words <= HARMLESS | YES and "confirmed" in words and not words & {"order", "you"} or {"place", "order"} <= words


def may_confirm_later(text: str, last_reply: str) -> bool:
    """The preview was some messages ago. "yes, confirm" may answer a newer question, such as
    "shall I empty your cart?". "Confirm my order" can only mean the order."""
    if not is_explicit(text):
        return False
    questions = re.findall(r"[^.!?\n]*\?", last_reply)
    return "order" in _words(text) or not questions or bool(
        ABOUT_ORDERING.search(questions[-1]) and not ABOUT_SOMETHING_ELSE.search(questions[-1])
    )


def _hindi_cancel(text: str) -> str:
    return re.sub(r"कैंस[िे]?ल", "cancel", re.sub(r"ऑर्डर|आर्डर|ऑडर", "order", text)).replace("मेरा", "my")


def is_yes_to_cancel(text: str) -> bool:
    """The answer to "cancel this order?". It costs the full price, so only "yes" itself or the
    word "cancel" counts. "Ok thanks" and "confirm my order" keep the order."""
    text = _hindi_cancel(text)
    words = set(_words(text))
    if "cancel" in words:
        return "place" not in words and is_clear_yes(re.sub(r"(?i)\bcancel\b", "confirm", text))
    return is_clear_yes(text) and bool(words & (YES - WEAK)) and not words & {"order", "ऑर्डर", "place"}


CANCEL_WORDS = YES | HARMLESS | {
    "cancel", "i", "want", "to", "wanna", "need", "a", "last", "latest", "current", "hi", "hey", "sorry",
    "mera", "meri", "ko", "मेरा", "मेरी", "को", "दीजिए", "प्लीज़", "do", "dijiye", "genie", "wait", "actually",
}


def asks_to_cancel_order(text: str) -> bool:
    """"Cancel my order" and nothing else. "Cancel the dosa" or a question goes to the AI."""
    words = _words(_hindi_cancel(text))
    return {"cancel", "order"} <= set(words) and "?" not in text and all(w in CANCEL_WORDS for w in words)


NOT_A_REQUEST = re.compile(r"\b(?:don'?t|dont|do not|not|never|mat|nahi|nahin|if|what|why|how|fees?|charged?|refund|and|then|instead|order (?:from|a|an|the) .* order)\b|नहीं|मत", re.IGNORECASE)


def place_to_cancel(text: str, places: set[str]) -> str | None:
    """"Can I cancel my order from sweet co 1111": the restaurant of one of their own orders. A wrong number is
    fine, because the question that follows names the restaurant. Anything less plain goes to the AI."""
    plain = _hindi_cancel(text.lower().replace("’", "'"))
    if not re.search(r"\bcancel\b", plain) or NOT_A_REQUEST.search(plain) or len(plain.split()) > 14:
        return None
    said = set(re.findall(r"[a-z]+|\d+", plain))
    named = [p for p in places if set(re.findall(r"[a-z]+", p.lower())) <= said]
    exact = [p for p in named if set(re.findall(r"\d+", p)) & said]
    left = exact or named
    return left[0] if len(left) == 1 else None


ALL_OF_THEM = {"all", "both", "every", "orders", "sab", "sabhi", "saare", "sare", "saari", "dono", "सब", "सभी", "सारे", "दोनों"}


def asks_to_cancel_all(text: str) -> bool:
    """"Cancel all", "cancel both orders", "sab cancel karo", and nothing else."""
    words = _words(_hindi_cancel(text))
    return "cancel" in words and bool(ALL_OF_THEM & set(words)) and "?" not in text and all(
        w in CANCEL_WORDS | ALL_OF_THEM | {"of", "them", "these", "kar", "ke"} for w in words)


def only_ok(text: str) -> bool:
    """"OK" to "cancel it?" may be a yes, or just "I see". It costs the full price, so we ask once more."""
    words = _words(text)
    return bool(words) and set(words) <= WEAK | {"hai", "ji"} and "?" not in text


def only_polite(text: str) -> bool:
    """"Ok thanks", "great": no wish of its own, so it changes nothing."""
    words = _words(text)
    return bool(words) and "?" not in text and all(w in YES | HARMLESS for w in words)


def refuses(text: str) -> bool:
    return bool(REFUSES.search(text))
