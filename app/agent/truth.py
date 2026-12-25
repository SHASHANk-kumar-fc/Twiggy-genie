"""Stops Genie from naming food that no tool returned. The prompt forbids it too, but in a test
the AI still offered a dish with dairy, at a made-up price, to someone allergic to dairy."""

import re

# Text is shown one sentence at a time, so each can be checked before the user sees it.
# The dot in "1. Masala Dosa" does not end a sentence.
SENTENCE_END = re.compile(r"\n+|(?<=[^\d\s][.!?।])\s+")
PRICE = re.compile(r"(?:₹|\brs\.?)\s?(\d[\d,]*\d|\d)", re.IGNORECASE)

CORRECTION = (
    "[From the app, not from the customer] Your last sentence was not shown, because no tool "
    "returned {what}. Go on from what the customer already sees, and don't repeat it. To offer "
    "food, call search_restaurants first, without the name of any blocked dish."
)


def made_up(sentence: str, known: str, dish_names: set[str]) -> str | None:
    """The first price or dish that is not in `known`: the facts, the chat and the tool results.
    A dish that Twiggy doesn't sell anywhere is only noticed by its price."""
    numbers = set(re.findall(r"\d+", known))
    for price in PRICE.findall(sentence):
        if price.replace(",", "") not in numbers:
            return f"the price ₹{price}"
    sentence, known = sentence.lower(), known.lower()
    return next((n for n in sorted(dish_names) if n in sentence and n not in known), None)
