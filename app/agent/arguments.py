"""Corrects what the AI puts in a tool call, using what the customer really typed.

Some fields look alike: a limit for one dish or for the order, "a veg dinner" or "I am
vegetarian". In tests the AI sometimes picked the wrong one, and then a limit was lost."""

import re

from app.services import rules
from app.services.food_search import understand

SMALLEST_LIMIT = 30  # "under 2" is not a price in rupees
FOR_EACH = re.compile(r"(?<!not )\b(each|per (dish|plate|item|person)|apiece|ek ka)\b", re.IGNORECASE)
# Words that show the customer speaks about themselves or someone's rule, not about one dish.
FOLLOWS_A_DIET = re.compile(
    r"\b(i am|i'm|im|i follow|we|we're|main|hum|hoon|hun|pure|strict(ly)?|always|only)\b"
    r"|[^\W\d_a-zA-Z]",  # we can't read other scripts, so keep the stricter meaning
    re.IGNORECASE,
)


def order_limit(text: str) -> int:
    """"one dosa under 400" -> 400. 0 if there is none, or if it is for each dish."""
    limit = understand(text).max_price
    return limit if limit >= SMALLEST_LIMIT and not FOR_EACH.search(text) else 0


def allergies(text: str) -> list[str]:
    """"I'm allergic to soy and nuts" -> soy, tree_nut, peanut. Only what our data tracks:
    for anything else, the AI passes it on and the user is told that we can't check it."""
    text = text.lower()
    if re.search(r"\b(not|no|never|without) (an? |any )?allerg", text):
        return []
    said = re.findall(r"([^\W\d_]\S*) (?:se |से )?(?:allerg(?:y|ies)\b|एलर्जी)", text)
    said += re.findall(r"(\S+) (?:se|से) (?:dikkat|problem|pareshani|दिक्कत|परेशानी)", text)
    for rest in re.findall(r"allergic to ([^.!?;]+)", text):
        for item in re.split(r",|&|\band\b|\bor\b", rest):
            # "soy, want egg fried rice": the second part is an order, not an allergy.
            if len(item.split()) > 2 or not rules.TRACKED & set(rules.clean_allergens([item])):
                break
            said.append(item)
    return sorted(rules.TRACKED & set(rules.clean_allergens(said)))


def correct(
    tool: str, args: dict, typed: list[str], diet: str, budget: int | None, limit: int | None
) -> dict:
    """`typed` is every message of the customer in this chat, and `limit` the one in force."""
    args = dict(args)
    said = order_limit(typed[-1])
    if said:
        args["max_total"] = said
        if args.get("max_price") == said:
            del args["max_price"]
    elif total := args.get("max_total"):
        # Only the customer can raise a limit, and the usual budget is not a limit.
        was_typed = str(total) in re.findall(r"\d+", " ".join(typed).replace(",", ""))
        if not was_typed and (total == budget or (limit and total > limit)):
            del args["max_total"]

    # "A veg dinner" is about this search. Kept as a diet, it would block chicken all chat long.
    wanted = args.get("diet")
    if (
        wanted in ("veg", "jain") and diet in ("nonveg", "eggetarian")
        and not FOLLOWS_A_DIET.search(" ".join(typed))
    ):
        del args["diet"]
        if tool == "search_restaurants":
            args["query"] = f"{args.get('query', '')} {wanted}".strip()
    return args
