"""Decides whether the AI may put a dish in the cart, or the user must pick first.

The prompt also tells the AI to wait, but a prompt is only advice. This is the rule."""

import difflib
import re

# The user hands the choice to Genie, or asks for something they had before.
LEAVES_IT_TO_US = re.compile(
    r"\byou (choose|pick|decide)|\byour (choice|pick)|\bsurprise me|\bwhatever\b(?! you do)"
    r"|\bbest (one|option)|\b(pick|choose|get me|order|give me) anything\b|\bkuch bhi\b|\b(tum|tumhi|aap) (chuno|choose|decide)"
    r"|\b(same|again|usual|repeat|wahi)\b|\bphir se\b|\blast (order|time)",
    re.IGNORECASE,
)
PICKS_ONE = re.compile(
    r"\b(first|second|third|fourth|fifth|last|1st|2nd|3rd|number|option|this|that)\b"
    r"|\b(pehla|pehli|pehle|dusra|dusri|doosra|doosri|teesra|teesri|wala|wali)\b|#?\b[1-9]\b",
    re.IGNORECASE,
)
# "Don't add anything" always wins, even beside "you choose".
STOPS = re.compile(
    r"\b(don'?t|do not|never|mat) (add|order|buy|get|put|choose|pick) (anything|any|it|this|that|yet|for me|now)\b"
    r"|\b(don'?t|do not) (you )?(choose|pick|decide)\b|\b(add|order) (mat|nahi)\b",
    re.IGNORECASE,
)
# "The first one is too costly" turns a dish down. Only that part of the message, though:
# "the first one is too far, give me the second one" still picks one.
TURNS_DOWN = re.compile(
    r"\bnot (the|that|this)\b|(?<!not )(?<!nothing )\btoo (costly|expensive|much|spicy|sweet|heavy|far|slow)\b"
    r"|\b(costly|mehn?ga|mahan?ga|skip|don'?t (want|like))\b|\b(wala|wali|one) nahi\b",
    re.IGNORECASE,
)
PARTS = re.compile(r"[,.;!?\n]|\b(?:but|and|so|lekin)\b", re.IGNORECASE)
SWAPS = re.compile(
    r"\b(swap|replace|instead|change|exchange|badal|badlo|jagah)\b", re.IGNORECASE
)
DISH = re.compile(r'"dish_id": ?"(D\d+)", ?"name": ?"([^"]+)"')


# Narrower than LEAVES_IT_TO_US: "same again" may add a dish, but only this asks us to pick one now.
YOU_CHOOSE = re.compile(
    r"\byou (choose|pick|decide)\b|\b(your|ur) (choice|pick)\b|\bsurprise me\b"
    r"|\b(pick|choose) (anything|(one |something )?for me)\b|\b(tum|tumhi|aap|aap hi) (chuno|choose|decide)\b",
    re.IGNORECASE,
)
NOT_YOU = re.compile(r"\b(don'?t|do not|didn'?t|not) (want|ask|let|need|like) (it |for )?you\b|\bbefore you\b|\?", re.IGNORECASE)


def asks_us_to_pick(text: str) -> bool:
    text = text.replace("’", "'")
    return bool(YOU_CHOOSE.search(text)) and not STOPS.search(text) and not NOT_YOU.search(text)


# "Shall I place the order?" from the AI, right before our own "say yes to place this order".
ORDER = r"(it|this|that|(the|this|your|an?) (\w+ )?order)"
ASKS_FOR_THE_YES = re.compile(
    rf"\b(((place|confirm) {ORDER}|looks? (good|ok|okay|right|fine)|ready to (place|order|confirm|go)"
    rf"|(shall|should) (i|we) (go ahead|proceed)|order (confirm )?kar\w*|confirm kar\w*)"
    # Nothing but these may follow: "place this order without the dosa?" is a real question.
    rf"( (for|to) you| for your order| now| to order| (and |to )*(place|confirm) {ORDER}| {ORDER}"
    rf"| (chaht|chahen|chahog)\w*| hain| hai| hoon| do| dun| doon)*\s*\?$)"
    r"|(पुष्टि|कन्फ़?र्म|ऑर्डर) (कर\S*)( चाह\S*| हैं| है| दूँ| दूं)*\s*\?$",
    re.IGNORECASE,
)
# A real question, or news the customer needs, stays.
SAYS_MORE = re.compile(
    r"\b(or|instead|also|another|different|change|swap|else|both|which|added|picked|chose|but|allerg\w*|spicy|total)\b|₹|या\b|\badd (kar|ho)|जोड़|डाल",
    re.IGNORECASE,
)


# "Say **yes** to place the order." is our own line, and the AI copies it from earlier replies.
SAYS_OUR_LINE = re.compile(
    r"\W*(?:please |just |kindly |then |you can )*(?:say|type|reply|respond|write|tell me|send)(?: with| back)?\W+(?:\w+\W+)?(?:yes|haan|confirm)\b"
    r"[^.!?]*\b(?:place|order|confirm|proceed|go ahead)\b[^.!?]*[.!]?\W*"
    r"|\W*(?:order|ise)\b[^.!?]*\bke liye\W+(?:haan|yes)\W+(?:boliye|bolo|likhiye|likho|kahiye|type)\b[^.!?]*[.!]?\W*"
    r"|\W*ऑर्डर[^।.!?]*के लिए\W+(?:हाँ|हां)\W+(?:लिखिए|लिखें|बोलिए|कहिए|कहें)[^।.!?]*[।.!]?\W*",
    re.IGNORECASE,
)


def without_yes_question(sentence: str) -> str:
    """"Added for ₹286. Shall I place the order?" -> "Added for ₹286. "."""
    parts = re.split(r"(?<=\.\s)(?=[A-Z])", sentence)
    ours = asks_for_the_yes(parts[-1]) or SAYS_OUR_LINE.fullmatch(parts[-1])
    return "".join(parts[:-1]) if ours else sentence


def asks_for_the_yes(sentence: str) -> bool:
    sentence = sentence.strip()
    return (
        sentence.endswith("?") and bool(ASKS_FOR_THE_YES.search(sentence))
        and not SAYS_MORE.search(sentence)
    )


def base_name(name: str) -> str:
    return name.split(" (")[0].lower()


# "Number 45", "the 45th", or only "45". Not "under 300" or "45 minutes".
BY_NUMBER = re.compile(r"(?:\b(?:number|no\.?|option)|#) ?(\d{1,3})\b|\b(\d{1,3})(?:st|nd|rd|th)\b|^\W*(\d{1,3})\W*(?:please|pls)?\W*$", re.IGNORECASE)


def by_number(text: str, shown: list[list]) -> dict[int, list]:
    """The dishes that a message picks from the list on the screen, by their number."""
    numbers = {int(next(g for g in m if g)) for m in BY_NUMBER.findall(text)}
    return {n: shown[n - 1] for n in sorted(numbers) if 1 <= n <= len(shown)}


# "Jeera rice", "add the jeera rice too please": the message is a dish on the screen and nothing else.
AROUND_A_NAME = re.compile(
    r"^(?:(?:ok|okay|yes|also|and|plus|then|now|i want|i'd like|i'll take|i'll have|i will take|give me|add|get me|with|the|a|an|one|aur|ek)\s+)+"
    r"|(?:\s+(?:please|pls|too|also|as well|bhi|(?:to|in) (?:the |my )?(?:cart|order)))+$")


# "Show more", "aur dikhao". Only as the whole message: "show me more spicy ones" is a new search.
SHOW_MORE = re.compile(
    r"\W*(?:(?:ok|okay|yes|please|pls|can you|could you|i want to|let me|haan)\W+)*"
    r"(?:(?:show|give|see|list|any|want|load|i want|do you have)\W+)?(?:me\W+|us\W+)?(?:some\W+|the\W+|all\W+(?:the\W+|of\W+)?|any\W+|a few\W+)?"
    r"(?:more|rest|others?|all|them|everything|anything else|something else|what else|full (?:list|menu)|whole (?:list|menu)|remaining|(?:more|other) (?:options?|dishes|choices|ones))"
    r"(?:\W+(?:please|pls|options?|dishes|choices|ones|of them|do you have|is there))*\W*"
    r"|\W*(?:(?:kuch\W+)?aur|sab|saare|baa?ki(?: ke)?)(?:\W+(?:options?|dishes|bhi|kuch))*\W+(?:dikhao|dikha do|dikhaiye|batao|bataiye|hai|hain)\W*"
    r"|\W*(?:(?:कुछ )?और|सब|सारे|बाकी)(?: भी| डिश)? (?:दिखाओ|दिखाइए|दिखा दो|बताओ|बताइए)\W*",
    re.IGNORECASE,
)


def is_only_a_number(text: str) -> bool:
    return bool(re.fullmatch(r"\W*\d{1,3}\W*(?:please|pls)?\W*", text, re.IGNORECASE))


def asks_for_more(text: str) -> bool:
    return bool(SHOW_MORE.fullmatch(text.replace("’", "'")))


def dishes_in(texts: list[str]) -> dict[str, str]:
    """Dish ids and names in earlier tool results, which are dishes the user has seen."""
    return dict(pair for text in texts for pair in DISH.findall(text or ""))


def may_add(
    text: str, dish_id: str, in_cart: set[str], seen: dict[str, str], found: list[dict] | None
) -> bool:
    """`found` is what this turn's search or menu returned, or None if there was none."""
    text = text.replace("’", "'")
    if dish_id in in_cart:
        return True
    if STOPS.search(text):
        return False
    if LEAVES_IT_TO_US.search(text):
        return True
    if TURNS_DOWN.search(text) and not SWAPS.search(text):
        # The last word counts: "the second one looks good, but too costly" is a no.
        picked = False
        for part in PARTS.split(text):
            if TURNS_DOWN.search(part):
                picked = False
            elif PICKS_ONE.search(part) or base_name(seen.get(dish_id, "?")) in part.lower():
                picked = True
        if not picked:
            return False
    words = text.lower()
    if found is None:
        return dish_id in seen
    now = [(place, dish) for place in found for dish in place["dishes"]]
    if len(now) == 1:
        return now[0][1]["dish_id"] == dish_id
    if dish_id in seen and (PICKS_ONE.search(text) or base_name(seen[dish_id]) in words):
        return True
    # "Masala Dosa (Large) from Sweet Corner 85" leaves nothing to choose.
    return any(
        dish["dish_id"] == dish_id and dish["name"].lower() in words
        and place["name"].lower() in words
        for place, dish in now
    )


ASKS = re.compile(r"^\W*(?:is|are|was|does|do|did|has|have|how|what|which|why|when|where|who|kya|kitn\w*|kaisa|kaisi)\b|\?\W*$|\bhai kya\b", re.IGNORECASE)
CHANGES = re.compile(
    r"\d|\b(?:two|three|four|five|six|seven|eight|nine|ten|do|teen|double|another|more|extra|add|make|change|increase|reduce|less|fewer|remove|order|get|give|want|same|again|swap|replace|instead|for us|people|bana|kar|karo|aur)\b",
    re.IGNORECASE,
)


def only_asks(text: str) -> bool:
    """"Is it spicy?" asks, and "can you make it two?" wants a change."""
    return bool(ASKS.search(text)) and not CHANGES.search(re.sub(r"^\W*(?:do|does) ", "", text, flags=re.IGNORECASE))


COUNT = {w: n for n, words in enumerate(("", "", "two do", "three teen", "four char chaar", "five paanch", "six", "seven", "eight", "nine", "ten"))
         for w in words.split()}
FOR_SO_MANY = re.compile(
    r"\bfor (?:the )?(\d{1,2}|" + "|".join(w for w in COUNT if len(w) > 2) + r")\b(?=\s*(?:$|[,.;!?]|(?:people|persons?|of us|guests?|adults|friends|kids|please|pls|you|under|and|with)\b))"
    r"|\b(\d{1,2}|" + "|".join(COUNT) + r") log(?:on)? ke liye\b", re.IGNORECASE)
SAYS_HOW_MANY = re.compile(r"\b(?:one|single|just a|only a|ek)\b|(?<!₹)(?<!\d)\b[1-9]\d?\b(?! ?(?:st|nd|rd|th|min))", re.IGNORECASE)


# "No, add 10 more from another type" takes nothing out, though it starts with a "no".
NO_BUT_ADD = re.compile(r"^\W*(?:no|nope|nah|nahi)\b(?=[\s,.!]*(?:i (?:want|need|said|meant)|please|just|also|and|you|can|add|order|get|give|put|more|\d)\b)", re.IGNORECASE)
REMOVES = re.compile(
    r"\b(?:remove|delete|drop|take (?:it |that |this |the \w+ )?(?:out|off|away)|cancel|empty|clear|no|not|nope|without|instead|swap\w*|replac\w*|chang\w*|switch|only|rather|skip|forget|leave out"
    r"|start over|hata\w*|nikal\w*|nahi|nahin|mat|badal\w*)\b|n't\b|\bdont\b|हटा|निकाल|नहीं|मत|बदल", re.IGNORECASE)
LESS = re.compile(
    r"\b(?:less|fewer|reduce|decrease|lower|cut|half|only|just|too many|too much|instead|swap\w*|replac\w*|remove|delete|drop|take (?:out|off|away)|kam|hata\w*|ghata\w*)\b|कम|घटा|हटा", re.IGNORECASE)
MORE = re.compile(r"\b(?:more|another|extra|also|add|increase|aur|zyada|badha\w*)\b|और|ज़्यादा|बढ़ा", re.IGNORECASE)
NUMBER = "|".join(COUNT) + (
    "|one|ek|chhe|che|saat|aath|nau|das|eleven|twelve|fifteen|twenty|thirty|forty|fifty|hundred|bees|pachees|tees|chalis|chaalis|pachas|pachaas|dozen|couple|pair|both|few")
# Numbers in Hindi, and any script that we can't read. There the AI knows better than we do.
OTHER_NUMBER = r"\d|बीस|पच्चीस|तीस|चालीस|पचास|एक|दो|तीन|चार|पाँच|पांच|छह|छः|छे|सात|आठ|नौ|दस|दर्जन|[\u0980-\u0dff]"
CHANGES_AMOUNT = re.compile(rf"\b(?:{NUMBER}|more|another|extra|double|triple|less|fewer|increase|decrease|reduce|quantity|portions?|plates?|aur|ek aur|zyada|kam|same|again|usual)\b|और|कम|ज़्यादा|{OTHER_NUMBER}", re.IGNORECASE)
OTHER_SCRIPT = re.compile(r"[\u0980-\u0dff]")  # numbers that we can't read
AN_AMOUNT = re.compile(rf"\b(?:{NUMBER}|double|triple|same|again|usual|repeat|last (?:order|time)|everyone|us|we|people|guests|party|office)\b|{OTHER_NUMBER}", re.IGNORECASE)
STARTS_NEW = re.compile(r"\b(?:replace|swap|instead|empty|clear|start over|new (?:order|cart)|only|remove|change|badal\w*|same|again|usual|repeat)\b|बदल", re.IGNORECASE)
AGREES = re.compile(r"\W*(?:yes|yeah|yep|ok|okay|sure|haan|ha|ji|हाँ|हां)\b", re.IGNORECASE)
# Every restaurant's name ends in a number: "dosa from Grill Co 43" isn't 43 dosas.
NOT_AN_AMOUNT = re.compile(
    r"\b(?:express|point|junction|kitchen|cafe|co|house|darbar|corner|hub|flat|sector|budget is|rated|rating|level)\s+\d{1,4}(?:\.\d+)?\b|"
    r"(?:\b(?:under|below|within|above|over|budget|number|option|dish|no\.)\s*(?:of\s*)?(?:₹|rs\.?)?\s*|₹\s*|\brs\.?\s*|#)\d[\d,]*(?:\.\d+)?|\d[\d,]*\s*(?:min\w*|hours?|hrs?|years?|rupees|rs\b|bucks|%|st\b|nd\b|rd\b|th\b|km\b|types?\b|kinds?\b)",
    re.IGNORECASE)
WORTH = {"one": 1, "ek": 1, "eleven": 11, "twelve": 12, "dozen": 12, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "couple": 2, "pair": 2,
         "chhe": 6, "che": 6, "saat": 7, "aath": 8, "nau": 9, "das": 10, "bees": 20, "pachees": 25, "tees": 30, "chalis": 40, "chaalis": 40, "pachas": 50, "pachaas": 50,
         "बीस": 20, "पच्चीस": 25, "तीस": 30, "चालीस": 40, "पचास": 50, "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पाँच": 5, "पांच": 5, "छह": 6, "छः": 6, "सात": 7, "आठ": 8, "नौ": 9, "दस": 10}


def amounts_in(text: str) -> list[int]:
    """The numbers that may be an amount of food: "10 more" -> 10. Not "under 300" or "30 minutes"."""
    values = COUNT | WORTH
    words = re.findall(r"\d+|[a-z]+|[\u0900-\u097f]+", NOT_AN_AMOUNT.sub(" ", text.lower()))
    return [int(w) if w.isdigit() else values[w] for w in words if w.isdigit() or w in values]


def says_an_amount(text: str) -> bool:
    return bool(AN_AMOUNT.search(NOT_AN_AMOUNT.sub(" ", text)))


# "Give me 25 dishes", "top 10", "show me 20 biryanis" is the length of the list. "Order 10 dishes" is an amount.
A_COUNT = r"(\d{1,3}|" + "|".join(w for w, n in WORTH.items() if n >= 10 and w.isascii() and w != "das") + "|" + "|".join(w for w in COUNT if len(w) > 3) + ")"
LIST_LENGTH = re.compile(
    rf"\b{A_COUNT}\s+(?:(?!(?:for|under|of|from|people|persons?|guests?|adults?|kids|friends?|stars?)\b)[a-z-]+\s+){{0,3}}?(?:dishes|options?|choices|items|suggestions?|recommendations?|ideas)\b"
    r"|\b(?:dishes|options|items)\s+(\d{1,2})\b(?!\s*(?:people|guests|min|hour|rs\b|rupees|%))"  # "show dishes 13 from the menu"
    rf"|\b(?:top|best|show|list|suggest|recommend)(?: me| us)?(?: the| some| top| best)* {A_COUNT}\b(?!\s*(?:min|hour|rs\b|rupees|%|plates?\b|portions?\b|more\b|people\b|st\b|nd\b|rd\b|th\b))",
    re.IGNORECASE)
WANTS_FOOD_NOW = re.compile(r"\b(?:order|add|buy|place|deliver|send|remove|cart|mangwa\w*|mangao|chahiye|you (?:choose|pick|decide))\b", re.IGNORECASE)


def how_many_to_show(text: str) -> int | None:
    if WANTS_FOOD_NOW.search(text) or not (found := LIST_LENGTH.search(NOT_AN_AMOUNT.sub(" ", text))):
        return None
    word = next(g for g in found.groups() if g).lower()
    many = int(word) if word.isdigit() else (WORTH | COUNT)[word]
    return many if many > 1 else None


# "North indian menu, give me 25 dishes" is about every restaurant. "Their menu", "from the same place" and
# "add a raita too" are about one, and so is a message with its name.
KIND_OF_FOOD = re.compile(r"\b(?:(?:north|south)[ -]?indian|chinese|biryani|sea ?food|street ?food|chaat|healthy|desserts?|sweets?|mughlai|punjabi)\b", re.IGNORECASE)
WANTS_A_LIST = re.compile(r"\b(?:show|list|give me|suggest|recommend|options?|dikhao|dikha do|batao)\b", re.IGNORECASE)
ABOUT_ONE_PLACE = re.compile(
    r"\b(?:here|there|their|theirs|they|them|its|same|this|that|these|those|cart|add|also|too|along|with|extra|another|more|else|bhi|aur|saath|wahan|yahan|vahan|unka|unke|isi|usi|iska|uska|wahi)\b"
    r"|[\u0900-\u0dff]", re.IGNORECASE)


def asks_every_place(text: str, place: str, menu: bool = False) -> bool:
    """Did the AI narrow it to `place` by itself? It liked to choose the restaurant in the cart."""
    wants = KIND_OF_FOOD.search(text) or how_many_to_show(text) or not menu and WANTS_A_LIST.search(text)
    if not wants or ABOUT_ONE_PLACE.search(text):
        return False
    said = re.findall(r"[a-z]{3,}|\d+", KIND_OF_FOOD.sub(" ", text.lower()))
    names = re.findall(r"[a-z]{3,}", place.lower())
    return not any(difflib.get_close_matches(word, names, 1, 0.75) for word in said)


# "Where are the options?", "show me all 25 dishes": the list we have already, from its first dish.
LIST_AGAIN = re.compile(
    r"\W*(?:(?:but|ok|okay|please|pls|and)\W+)*(?:where(?:'s| is| are)|(?:i )?(?:can't|cannot|can not|don't|do not) see|(?:show|give|list|see)(?: me| us)?)\W+"
    r"(?:any\W+)?(?P<all>all\W+)?(?:the|those|these|my|your|of the|of them)?\W*(?P<many>\d{1,3}\W+)?(?:options?|dishes|choices|list|cards|items|them)"
    r"(?:\W+(?:again|please|pls|now|here|you (?:said|mentioned|found)))*\W*", re.IGNORECASE)


def asks_for_the_list_again(text: str) -> tuple[bool, int | None]:
    """Whether they do, and how many. "Show me dishes" and "give me 25 dishes" are new wishes."""
    found = LIST_AGAIN.fullmatch(text.replace("’", "'"))
    points_back = found and (found["all"] or re.search(r"\b(?:where|see|the|those|these|them|again|my|your)\b", text, re.IGNORECASE))
    if not points_back or re.search(r"\bsee (?:options?|dishes|items)\b", text) and not re.search(r"n't|not\b", text):
        return False, None
    return True, int(re.sub(r"\W", "", found["many"])) if found["many"] else 1000 if found["all"] else None


# "Show me all dishes" is the whole city. "All the dishes", "all of them" and "all 25 dishes" are the list on the screen.
EVERY_DISH = re.compile(
    r"\W*(?:(?:ok|okay|please|pls|can you|could you|now|then|and|i want to|genie)\W+)*(?:(?:show|give|list|see|get|display|dikhao|find)\W+)?(?:me\W+|us\W+)?"
    r"(?:all|every|each|saare|sari|sabhi|sab)\W+(?:available\W+|possible\W+|your\W+)?(?:dish(?:es)?|foods?|food items|items)"
    r"(?:\W+(?:you have|available|that you have|there are|in (?:the |my )?(?:city|app|menu)|near me|please|pls|now|then|again|dikhao|dikha do|batao))*\W*", re.IGNORECASE)
SAYS_ALL = re.compile(r"\b(?:all|every|everything|full|whole|entire|saare|sari|sabhi|sab|poora|poori)\b", re.IGNORECASE)
YES_SHOW = re.compile(r"\W*(?:yes|yeah|yep|yup|ya|sure|ok|okay|haan|han|ha|ji|please|go ahead|show|हाँ|हां)\b(?:\W+(?:show|me|them|it|all|of|the|dishes|please|pls|dikhao|dikha|do|ji|go|ahead|sure|yes|everything|\d+))*\W*", re.IGNORECASE)


def asks_for_every_dish(text: str) -> bool:
    return bool(EVERY_DISH.fullmatch(text))


LATER = re.compile(
    r"\b(?:schedule|pre-?order|book|deliver|order|send|bring|need|want)\b[^.!?]*\b(?:tomorrow|next (?:day|week|month)|day after|on (?:mon|tues|wednes|thurs|fri|satur|sun)day)\b|\bschedule\b|\bkal (?:ke liye|bhej\w*|chahiye)", re.IGNORECASE)


def spice_said(text: str) -> tuple[int, int] | None:
    """"Zero spice", "level 5": the search only knows mild and spicy, which are 0 to 2 and 4 to 5."""
    text = text.lower().replace("’", "'")
    if re.search(r"\b(?:don't|do not|nothing|not|never|no)\b[^.,;]*\bwithout (?:any )?spice\b", text):
        return 1, 5
    if re.search(r"\b(?:zero|no|0|without(?: any)?) (?:spice|spiciness|mirchi|masala)\b|\bnot (?:spicy|hot) at all\b|\bmirchi bilkul (?:nahi|mat)\b|\bbilkul (?:teekha|mirchi) (?:nahi|mat)\b", text):
        return 0, 0
    if found := re.search(r"\b(?:spice|spicy|spiciness)?\s*level (?:of )?([0-5])\b", text):
        return int(found[1]), int(found[1])
    return (5, 5) if re.search(r"\b(?:max|maximum|extreme|full) (?:spice|spicy|teekha)\b", text) else None


RATED = re.compile(
    r"\b(?:rat(?:ed|ing|ings)|stars?)\b(?: (?:is|of|above|over|at least|more than|minimum|min|atleast|more|or|than|greater))*\s*([34](?:\.\d)?)\b"
    r"|(?<![\d.₹])\b([34](?:\.\d)?)\s*(?:\+|plus\b|or (?:more|above|higher|up)\b|and (?:above|up)\b)?\s*-?\s*(?:stars?|rat(?:ed|ing|ings))\b", re.IGNORECASE)


def rating_said(text: str) -> dict[str, float]:
    """"Dishes from green cafe with 4.5 rating". The AI opens the menu for that, and a menu has no rating filter."""
    found = RATED.search(text)
    if not found or re.search(r"\b(?:below|under|less than|lower than|at most|not)\b", text, re.IGNORECASE):
        return {}
    of_place = how_many_places(text) is not None or re.search(r"\brestaurants? (?:rat|with|above|over)", text, re.IGNORECASE)
    return {"min_restaurant_rating" if of_place and not re.search(r"\bdish", text, re.IGNORECASE) else "min_rating": float(found[1] or found[2])}


def says_all(text: str) -> bool:
    text = re.sub(r"\b(?:for (?:us |them )?all|all of us|at all|after all|that's all|all (?:day|night|good|right|set)|allergic to (?:everything|all|every\w*)(?: on)?)\b", " ", text.lower().replace("’", "'"))
    return bool(SAYS_ALL.search(text)) and wants_a_list(text)


def wants_a_list(text: str) -> bool:
    return bool(WANTS_A_LIST.search(text) or how_many_to_show(text) or re.search(r"\b(?:dishes|menu|options?|choices)\b", text, re.IGNORECASE))


# "Find all 25 restaurant near me", "top 10 places". Not "which restaurant is best?", which is a question.
PLACES = r"(?:restaurants|cafes|places|outlets|eateries|hotels)"
NOT_THE_FOOD = r"(?!(?:dish(?:es)?|items?|options?|foods?|from|of|at|in)\b)"  # "25 dishes from Green Cafe" is about dishes
SOME_PLACES = re.compile(rf"\b{A_COUNT}\s+(?:{NOT_THE_FOOD}[a-z-]+\s+){{0,3}}?(?:{PLACES}|restaurant|cafe)\b", re.IGNORECASE)
ALL_PLACES = re.compile(rf"\b(?:all|every|each|full list of|saare|sabhi|sab)\b(?:\s+{NOT_THE_FOOD}[a-z-]+){{0,3}}?\s+(?:{PLACES}|restaurant|cafe)\b", re.IGNORECASE)
NEAR = re.compile(r"\b(?:near|nearby|nearest|closest|close to|around me|paas|aas ?paas|nazdeek)\b", re.IGNORECASE)


def how_many_places(text: str) -> int | None:
    """How many restaurants they want to see, 0 if they didn't say, and None if it isn't about a list of them."""
    if found := SOME_PLACES.search(text):
        word = found[1].lower()
        return int(word) if word.isdigit() else (WORTH | COUNT)[word]
    if ALL_PLACES.search(text):
        return 1000
    return 0 if re.search(rf"\b{PLACES}\b", text, re.IGNORECASE) else None


# "Order from urban", "dishes from the urban restaurant". Only right after "from" or before "restaurant":
# "order a dosa" is about the food, though there are restaurants called Dosa.
A_PLACE = re.compile(
    r"\b(?:from|at)\s+(?:the\s+|a\s+)?([a-z]+(?:\s+[a-z]+)?(?:\s+\d{1,3})?)|\b([a-z]+(?:\s+[a-z]+)?)\s+(?:restaurants?|ke yahan|wale|ka menu|menu)\b", re.IGNORECASE)
ANY_OF_THEM = re.compile(r"\b(?:any|all|both|every|each|either|koi|koi bhi|sab|dono|cheapest|nearest|fastest|best|top|higher|highest|better|lower|lowest|which|konsa|kaunsa|kaunse)\b", re.IGNORECASE)


ORDINARY = set("biryani chaat coastal desi dosa dragon green grill royal spice sweet tiffin wok curry".split())


def which_places(text: str, names: list[str], foods: set[str] = frozenset()) -> list[str]:
    """The restaurants that this message could mean, if that is more than one."""
    if ANY_OF_THEM.search(text) or LEAVES_IT_TO_US.search(text):
        return []
    for found in A_PLACE.finditer(text):
        said = (found[1] or found[2]).lower().split()
        if not found[1] and set(said) & ({"dosa", "biryani", "chaat", "sweet"} | foods):
            continue  # "dosa menu", "a biryani restaurant": the food
        # "from urban please": the second word may be something else. "The urban restaurant": the first may.
        for part in (said, said[:1], said[-1:]):
            fits = [n for n in names if set(part) <= set(n.lower().split()) and n.lower().split()[0] == part[0]]
            if fits:
                full = [n for n in fits if n.lower() in text.lower()]
                return fits if len(fits) > 1 and not full else []
    # "2 pav bhaji urban". Not "spicy" or "royal", which are also ordinary words.
    said = set(re.findall(r"[a-z]+|\d+", text.lower()))
    for first in sorted({n.lower().split()[0] for n in names} & said - ORDINARY - foods):
        fits = [n for n in names if n.lower().split()[0] == first]
        more = [n for n in fits if set(n.lower().split()) & said - {first}]
        if len(more or fits) > 1:
            return more or fits
    return []


def only_wants_to_know(text: str) -> bool:
    """"Why did you order only 2?" isn't a wish for 2."""
    return bool(ASKS.search(text)) and not re.search(r"\b(?:can|could|will|would|please|pls|make it|instead)\b", text, re.IGNORECASE)


def may_take_out(text: str) -> bool:
    return not only_wants_to_know(text) and bool(REMOVES.search(NO_BUT_ADD.sub(" ", text)))


def may_replace_cart(text: str) -> bool:
    return bool(STARTS_NEW.search(text) or AGREES.match(text) and len(text.split()) <= 4)


def amount_they_mean(text: str, wanted: int, have: int) -> int:
    """`wanted` is the amount that the AI sends for a dish that is in the cart `have` times. "Add 10 more of
    another type" once made it move 5 plates from one dish to the other."""
    said = amounts_in(text)
    if only_wants_to_know(text):
        return have
    if wanted < have:
        return wanted if wanted in said and not MORE.search(text) or LESS.search(NO_BUT_ADD.sub(" ", text)) else have
    if wanted == have or OTHER_SCRIPT.search(text):
        return wanted
    if said:
        fits = {n for n in said} | {have + n for n in said} | {have * n for n in said}
        if wanted in fits:
            return wanted
        return have + said[0] if len(said) == 1 and MORE.search(text) else have
    return wanted if CHANGES_AMOUNT.search(text) else have


def for_how_many(typed: list[str]) -> int:
    """"Chicken biryani for two", and in the next message "you choose". The AI forgot the "two" once."""
    for text in reversed(typed[-2:]):
        if found := FOR_SO_MANY.search(text):
            word = next(g for g in found.groups() if g).lower()
            many = int(word) if word.isdigit() else COUNT[word]
            rest = text[: found.start()] + text[found.end() :]
            return many if 2 <= many <= 10 and not SAYS_HOW_MANY.search(rest) else 0
        if SAYS_HOW_MANY.search(text) and not PICKS_ONE.search(text):
            return 0
    return 0


SAYS_ADDED = re.compile(
    r"\b(?:i|we)(?:'ve| have)?(?: also| now| just| already)* (?:added|picked|chosen|chose|selected|put)\b(?! (?:a few|some|these|out|several|\d+ options))"
    r"|\b(?:add|daal) (?:kar )?(?:diya|di)\b|जोड़ (?:दिया|दी)", re.IGNORECASE)


def says_added(text: str) -> bool:
    return bool(SAYS_ADDED.search(text.replace("’", "'")))


def dish_to_replace(text: str, cart: list[tuple[str, str]]) -> str | None:
    """For "swap the paneer for something less spicy": which dish in the cart goes out?"""
    if not SWAPS.search(text):
        return None
    words = set(re.findall(r"[a-z]+", text.lower()))
    named = [i for i, name in cart if words & set(re.findall(r"[a-z]{4,}", name.lower()))]
    choices = named or [i for i, _ in cart]
    return choices[0] if len(choices) == 1 else None
