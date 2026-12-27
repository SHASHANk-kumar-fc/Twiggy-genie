"""Works out which language the customer uses, so the AI doesn't answer English in Hinglish."""

import re

# Only words that are not English too, so "do" and "me" are left out.
HINGLISH = {
    "aap", "accha", "acha", "andar", "aur", "batao", "bhai", "bhejo", "bhi", "chahiye", "chalo",
    "dena", "dikhao", "doosra", "dusra", "haan", "hai", "hain", "hoga", "jaldi", "kar", "karo",
    "kardo", "khana", "kitna", "kitne", "koi", "kuch", "kya", "lekin", "mangwao", "meetha",
    "mera", "mujhe", "nahi", "nahin", "pehla", "sasta", "teekha", "theek", "wala", "wali", "yaar",
}


# Two words are enough if one of them is such an English one: "order biryani", "cancel all", "show more".
ENGLISH = {"order", "show", "cancel", "all", "want", "add", "remove", "give", "find", "get", "need", "swap", "change", "more", "what", "where", "which", "how"}


def of(messages: list[str]) -> str:
    """The newest message decides. One like "ok" or "2" says nothing, so then look further back."""
    for text in reversed(messages):
        if re.search(r"[^\W\d_a-zA-ZÀ-ÿ]", text):
            return "the customer's language and script"
        found = re.findall(r"[a-z]+", text.lower())
        if HINGLISH & set(found):
            return "Hinglish"
        if len(found) >= 3 or len(found) == 2 and ENGLISH & set(found):
            return "English"
    return "English"
