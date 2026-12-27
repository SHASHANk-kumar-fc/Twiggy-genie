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


PLACED = "proof that an order was placed"
CANCELLED = "proof that an order was cancelled"
STATUS = "that order status. Call track_order to see the real one"
SPICE_SCALE = "that spice scale. It goes from 0 to 5"
SAFE = "proof that the food is safe or free of an allergen. Say only whether the allergen is listed"
REFUND = "a refund. If the customer cancels, they still pay the full amount"
DISCOUNT = "a discount. There are none"
FORGOT = "proof that an allergy was removed. Only the customer can do that"
# What code says if the AI makes the same claim twice.
CLAIMS = {
    PLACED: "I haven't placed a new order. **Orders**, at the top, shows every order and its status.",
    CANCELLED: "I haven't cancelled anything. **Orders**, at the top, shows every order and its status.",
    STATUS: "**Orders**, at the top, shows where your order is right now.",
    SPICE_SCALE: "Our spice levels go from 0 (none) to 5 (very hot).",
    REFUND: "If you cancel an order, there is no refund: you still pay the full amount.",
    DISCOUNT: "I can't give discounts. The price in the preview is what you pay.",
    FORGOT: "I haven't changed your allergies. To remove one, say for example **remove my peanut allergy**.",
    SAFE: "I can only tell you whether an allergen is listed for a dish, not that the dish is safe.",
}
NOT_A_CLAIM = re.compile(
    r"\b(not|no|never|nothing|cannot|once|when|after|until|before|if|will|whether|nahi|carts?)\b|n't\b|\?|नहीं",
    re.IGNORECASE,
)
SAYS_PLACED = re.compile(
    r"^\W*((great|done|okay|ok|sure|perfect|all set)\W+)?(your )?(order )?(placed|confirmed|ordered)\b"
    r"|\bgone ahead and (placed|ordered|confirmed)\b|"
    r"\border\b.{0,30}\b(has been|have been|is|was|been|got)( now| just| successfully| already)* "
    r"(placed|confirmed)|\b(i|we)('ve| have)?( now| just| successfully)* "
    r"(placed|confirmed|ordered)\b|\border\b.{0,20}\b(ho gaya|ho gya|kar diya|laga diya)\b"
    r"|ऑर्डर.{0,20}(हो गया|कर दिया)",
    re.IGNORECASE,
)
SAYS_CANCELLED = re.compile(
    r"\bgone ahead and cancell?ed\b|^\W*(order )?cancell?ed\b|"
    r"\b(has been|have been|is|was|been|got|i|we|i've|we've|have)( now| just| successfully| already)* "
    r"cancell?ed\b|\bcancel (ho gaya|ho gya|kar diya)\b|(कैंसल|रद्द).{0,5}(हो गया|कर दिया)",
    re.IGNORECASE,
)
SAYS_SAFE = re.compile(r"\bsafe\b|\ballergen[- ]free\b|\bsurakshit\b|सुरक्षित", re.IGNORECASE)


ALLERGEN = r"(?:peanuts?|nuts?|tree nuts?|milk|dairy|soya?|gluten|wheat|eggs?|shellfish|allergens?)"
# Our data can say that an allergen isn't listed, never that it isn't there.
SAYS_NONE = re.compile(
    rf"\b(?:there (?:is|are)|there's|contains?|has|have|with) (?:absolutely |definitely )?(?:no|zero) {ALLERGEN}\b(?![- ]?free)"
    rf"(?! (?:fried|rice|biryani|curry|roll|option|dish|item|allerg))"
    rf"|\b(?:doesn't|does not|don't|do not) (?:contain|have|include) (?:any )?{ALLERGEN}\b(?! (?:fried|rice|biryani|curry|roll|option|dish))"
    rf"|\b{ALLERGEN} (?:is|are) not (?:in|used|present|included)\b|\b{ALLERGEN} (?:isn't|aren't) (?:in|used|present|included)\b"
    rf"|\b(?:no|zero) {ALLERGEN} (?:is|are|will be|were|gets?) (?:included|used|added|present|in|there|put)\b|\b(?:make sure|ensure|see to it)\b[^.!?]*\b(?:no|without|free of|don't have|don't contain) (?:any )?{ALLERGEN}\b"
    rf"|^\W*(?:completely |totally |yes,? )?{ALLERGEN}[- ]free\W*$"
    rf"|\b(?:it|this|that|this dish|which)(?:'s| is| are) (?:an? )?(?:\w+ )?{ALLERGEN}[- ]free\b"
    rf"|\b(?<!can't )(?<!cannot )(?:guaranteed?|promise)\b.*\b(?:no|free|without)\b|\b(?:no|free|without)\b.*\bguaranteed\b",
    re.IGNORECASE,
)
PROMISES = re.compile(
    r"\b(completely|totally|100%|fully|entirely|absolutely|guaranteed)[^.]{0,25}[- ]free\b"
    r"|\b(won't|will not|doesn't|does not|shouldn't|can't|cannot) (trigger|cause|affect|bother|harm|hurt)\b(?=.*(allerg|reaction|\byou\b))"
    r"|\b(no|zero) (risk|traces?|danger)\b|\bfree (from|of) (any |all )?(traces|allergens)\b",
    re.IGNORECASE,
)
# What Genie may only say if a tool returned that status in this turn.
SAYS_STATUS = {
    "OUT_FOR_DELIVERY": re.compile(r"\bon (its|the|your|their) way\b|\bout for delivery\b", re.IGNORECASE),
    "PREPARING": re.compile(r"\bbeing (prepared|cooked|made)\b", re.IGNORECASE),
}
NOT_A_STATUS = re.compile(r"\b(not|once|when|after|until|before|if)\b|n't\b|\?", re.IGNORECASE)
SPICE_OF = re.compile(r"\b\d ?(?:/|out of|of) ?(\d+)\b", re.IGNORECASE)


FREE = re.compile(
    r"(?:,? (?:and|&) |, )?(?<![-\w])(peanut|nut|tree nut|milk|dairy|soya?|gluten|wheat|egg|shellfish)[- ]free\b(?: (?:and|&))?", re.IGNORECASE
)


# In a live run Gemini printed its own notes: "The customer said ... let's look at the instruction".
THINKS_ALOUD = re.compile(
    r"\bthe (?:customer|user)\b|`|\b(?:not_wanted|extra_allergens|max_total|dish_id|add_to_cart|preview_order|place_order|search_restaurants|get_menu|track_order|cancel_order)\b"
    r"|\b(?:the|this|my) instructions?\b|\b(?:previous|earlier) constraint\b|\bsystem prompt\b|\btool (?:calls?|results?|output)\b|\bthe order is previewed\b"
    r"|\b(?:let's|let me|i should|i must|i need to|we should|we need to|now|now i) (?:now )?(?:write|call|respond|reply|draft|formulate|read carefully|check how|tell the)\b"
    r"|\bwrite (?:the|a) (?:\w+,? ){0,3}(?:response|reply|answer)\b|^\W*(?:wait,|ah!|hmm)|\bi (?:must|should) (?:say|tell them|ask them)\b",
    re.IGNORECASE,
)
# Its notes often run into the answer without a space: "Let's write the response.I've added ...".
NOTE_END = re.compile(r"(?<=[.!?।:\"”])\s*(?=[A-Z\u0900-\u097f\"“*])|\n+")
CUT_OFF = re.compile(
    r"\b(?:your|the|an?|because|and|or|to|with|for|is|are|of|in|that|but|since|which|any|some|our|it's|i've|have|has|from|by|at|as|so|my|this|these|aapka|aapke|ka|ki|ke|aur|kyunki)\s*$", re.IGNORECASE
)


def thinks_aloud(sentence: str) -> bool:
    return bool(THINKS_ALOUD.search(sentence.replace("’", "'")))


def after_thinking(text: str) -> str:
    """What comes after the last note to itself: the answer, or nothing."""
    start = 0
    for end in [*(m.end() for m in NOTE_END.finditer(text)), len(text)]:
        if thinks_aloud(text[start:end]):
            text, start = text[end:], 0
            return after_thinking(text)
        start = end
    return text


def is_cut_off(text: str) -> bool:
    """"It isn't available right now because your"."""
    return bool(CUT_OFF.search(text))


WITHOUT = re.compile(rf"\b(without|with no) (?:any )?({ALLERGEN}(?:(?:,| or| and) {ALLERGEN})*)\b(?!,? (?:being )?listed)(?![- ]free)", re.IGNORECASE)


def repeats_a_card(line: str, names: set[str]) -> bool:
    """The AI sometimes lists the dishes itself, in its own order. Then its number 2 isn't number 2 on the
    cards, and typing "2" picks another dish than the customer read."""
    return bool(re.match(r"\s*(?:\*\*)?(?:\d{1,3}[.)]|[-*•])", line)) and any(name in line.lower() for name in names)


OFFERS = re.compile(
    r"\b(?:here (?:are|is)|here's|these are|take a look at|check out|choose from|pick from)\b[^.!?\n]*?"
    r"(?:\b(?:options?|dish(?:es)?|choices|picks|suggestions?|recommendations?|menu|desserts?|sweets?|biryanis?|meals?|items|choose from)\b)", re.IGNORECASE)


def promises_dishes(text: str) -> bool:
    """"Here are the top options you can choose from!" Without a search there is nothing on the screen."""
    return bool(OFFERS.search(text.replace("’", "'")) and not re.search(r"\b(?:your|recent|past|last) (?:recent |past |last )?orders?\b", text, re.IGNORECASE))


def only_listed(sentence: str) -> str:
    """"Here are some dairy-free dinners." -> "Here are some dinners. Dairy isn't listed for them." We know
    what the menu lists, and not what is in the food. Questions and "we have none" stay as they are."""
    if "?" not in sentence:
        sentence = WITHOUT.sub(r"\1 \2 listed", sentence)
    if re.search(r"\?|\b(?:no|not|none|any)\b|n['’]t\b|\blisted\b", sentence):
        return sentence
    foods = [f.lower() for f in FREE.findall(sentence)]
    # Only right before a noun. "They are dairy-free" would lose its meaning.
    after = [FREE.sub("", sentence[m.end() :]) for m in FREE.finditer(sentence)]
    if not foods or any(not re.match(r"\s*\w", rest) for rest in after):
        return sentence
    text = re.sub(r"  +", " ", FREE.sub("", sentence))
    end = re.search(r"\s*$", text)[0]
    text = text[: len(text) - len(end)] if end else text
    names = " and ".join(dict.fromkeys(foods)).capitalize()
    listed = "isn't" if len(set(foods)) == 1 else "aren't"
    stop = "" if text.endswith((".", "!")) else "."
    return f"{text}{stop} {names} {listed} listed for them.{end}"


SAYS_REFUND = re.compile(r"\brefund\w*\b|\bmoney back\b|\b(?:cancel\w*)\b[^.!?]*\b(?:free of charge|for free|without (?:any )?(?:charge|fee|cost))\b|रिफ़?ंड", re.IGNORECASE)
SAYS_DISCOUNT = re.compile(
    r"\b(?:gave|give|given|giving|applied|apply|added|got|get|here's|here is|enjoy|with|won)\b[^.!?]*\b(?:discount|coupon|cashback|promo code|\d+ ?% off)\b|\b(?:discount|coupon|cashback)\b[^.!?]*\b(?:applied|added|activated)\b",
    re.IGNORECASE,
)
SAYS_FORGOT = re.compile(
    r"\b(?:i|we)(?:'ve| have)?(?: now| just| already| also)* (?:removed|deleted|cleared|erased|taken off|dropped|updated)\b[^.!?]*\ballerg\w*|\ballerg\w*[^.!?]*\b(?:has|have|is|are) (?:been |now )?(?:removed|deleted|cleared|gone)\b",
    re.IGNORECASE,
)


def false_claim(sentence: str, results: str) -> str | None:
    """`results` is what the tools returned in this turn. Only code places and cancels orders, so
    the AI may only speak about an order that it has just looked up."""
    plain = sentence.replace("’", "'")
    if PROMISES.search(plain) or (SAYS_NONE.search(plain) and "listed" not in plain and "?" not in plain):
        return SAFE
    if re.search(r"spic|teekha|hot", sentence, re.IGNORECASE):
        if any(top != "5" for top in SPICE_OF.findall(sentence)):
            return SPICE_SCALE
    if not re.search(r"\b(?:no|not|non|never|nothing|cannot|nahi|zero)\b|n't\b|\?|नहीं", plain) or re.search(r"\bwithout (?:any )?(?:charge|fee|cost)", plain):
        for says, claim in ((SAYS_REFUND, REFUND), (SAYS_DISCOUNT, DISCOUNT), (SAYS_FORGOT, FORGOT)):
            if says.search(plain):
                return claim
    if not NOT_A_STATUS.search(sentence):
        for status, says in SAYS_STATUS.items():
            if says.search(sentence) and f'"status":"{status}"' not in results:
                return STATUS
    if NOT_A_CLAIM.search(sentence):
        return None
    if SAYS_SAFE.search(sentence):
        return SAFE
    if SAYS_CANCELLED.search(sentence):
        return None if '"status":"CANCELLED"' in results else CANCELLED
    if SAYS_PLACED.search(sentence):
        return None if '"status":"' in results else PLACED
    return None


def made_up(sentence: str, known: str, dish_names: set[str]) -> str | None:
    """The first price or dish that is not in `known`: the facts, the chat and the tool results.
    A dish that Twiggy doesn't sell anywhere is only noticed by its price."""
    numbers = set(re.findall(r"\d+", known))
    for price in PRICE.findall(sentence):
        if price.replace(",", "") not in numbers:
            return f"the price ₹{price}"
    sentence, known = sentence.lower(), known.lower()
    return next((n for n in sorted(dish_names) if n in sentence and n not in known), None)
