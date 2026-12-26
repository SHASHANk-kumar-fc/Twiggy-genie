"""The allergies that the customer told us about other people. They are remembered, but never used on our
own: "my friend" may be somebody else this time. When the customer orders for others again, we ask."""

import re

from app.agent import arguments, consent, people, who

MOST = 12  # people we remember, the newest ones

CLEAR_NO = re.compile(
    r"^\W*(?:no|nope|nah|nahi|nahin|नहीं|मत)\b(?=\W*$|\s*[,.!;।]|\s+(?:need|thanks|thank|it|it's|its|they|this|that|don't|dont|he|she|consider"
    r"|ignore|karo|karna|chahiye|ji|zarurat|different|another|someone|not)\b)"
    r"|\b(?:ignore|skip|forget) (?:them|it|that|those|this|all|his|her|their)\b"
    r"|\bnot (?:this time|needed|today|now|necessary|required|the same|for them|for him|for her|relevant)\b"
    r"|\b(?:don't|dont|do not) (?:consider|avoid|need|use|include|worry|leave)\b"
    r"|\b(?:different|another|new|other) (?:friend|person|people|guests?|group|one)\b|\bsomeone else\b"
    r"|\bzaroorat nahi\b|\bzarurat nahi\b|\brehne do\b|\bmat karo\b|नहीं|ज़रूरत नहीं|रहने दो",
    re.IGNORECASE,
)
UNSURE = re.compile(r"\b(?:not sure|don't know|dont know|no idea|maybe|pata nahi)\b|पता नहीं", re.IGNORECASE)
ONLY = re.compile(r"\b(?:only|just|sirf|bas)\b|सिर्फ|बस", re.IGNORECASE)
EXCEPT = re.compile(r"\b(?:except|but not|other than|apart from|chhod ke|chhodkar|ke alawa)\b", re.IGNORECASE)


# Words for the same person, and who may be meant by each: "my kid" may be the daughter we remember.
PEOPLE = {
    "wife": "wife biwi patni पत्नी", "husband": "husband pati पति", "partner": "partner girlfriend boyfriend",
    "daughter": "daughter daughters beti betiyan betiyon बेटी बेटियों", "son": "son sons beta bete बेटा बेटे",
    "kid": "kid kids child children baby toddler bacha bache bachha bachhe baccha bacche bachche bachchon बच्चा बच्चे बच्चों",
    "mother": "mother mom mum mommy mummy maa mumma मां माँ मम्मी", "father": "father dad daddy papa पापा पिता",
    "parent": "parent parents", "brother": "brother brothers bhai भाई", "sister": "sister sisters behen behan bahen बहन",
    "sibling": "sibling siblings", "cousin": "cousin cousins", "uncle": "uncle", "aunt": "aunt aunty auntie",
    "grandparent": "grandmother grandfather grandma grandpa granny grandparents dadi dada nani nana दादी दादा नानी नाना",
    "relative": "relative relatives in-laws", "friend": "friend friends dost dosto doston दोस्त दोस्तों",
    "colleague": "colleague colleagues coworker coworkers boss", "roommate": "roommate roommates flatmate flatmates",
    "neighbour": "neighbour neighbours neighbor neighbors", "guest": "guest guests visitor visitors mehmaan mehman मेहमान मेहमानों",
}
KIND = {word: kind for kind, words in PEOPLE.items() for word in words.split()}
NOT_FAMILY = {"friend", "colleague", "roommate", "neighbour", "guest"}
ALSO = {
    "kid": {"daughter", "son"}, "daughter": {"kid"}, "son": {"kid"}, "parent": {"mother", "father"}, "mother": {"parent"},
    "father": {"parent"}, "sibling": {"brother", "sister"}, "brother": {"sibling"}, "sister": {"sibling"},
}
FAMILY = re.compile(r"\b(?:family|families|parivaa?r)\b|परिवार", re.IGNORECASE)
# These may be anybody. "For two" and "us" don't count if the message also says who: "for two, me and my wife".
ANYBODY = re.compile(r"\b(?:guests?|visitors?|people|everyone|everybody|others|party|office|team|staff|class|gathering|log)\b|मेहमान|लोग", re.IGNORECASE)
NOT_PEOPLE = re.compile(r"\bmother dairy\b|\bbaby corn\b|\bkids?'? meals?\b", re.IGNORECASE)


def _kinds(text: str) -> set[str]:
    return {KIND[w] for w in re.findall(r"[\w\u0900-\u097f-]+", NOT_PEOPLE.sub(" ", text)) if w in KIND}


def _named(text: str, saved: who.People) -> set[str]:
    """The people we remember that the message names: "Ravi", "my mom" for "mother", "kids" for "son"."""
    text = NOT_PEOPLE.sub(" ", text)
    exact = {n for n in saved if len(n) > 1 and re.search(rf"(?<!\w){re.escape(n)}(?:'?s)?(?!\w)", text)}
    kinds = _kinds(text)
    # "My younger daughter" is not the elder one. "My daughter" may be either.
    settled = {k for n in exact if " " in n for k in _kinds(n)}
    kinds |= {also for k in kinds for also in ALSO.get(k, ())}
    return exact | {n for n in saved if _kinds(n) & (kinds - settled)}


def _meant(text: str, saved: who.People) -> set[str]:
    """Whose allergies this order may be about. If the message says who eats, only theirs."""
    named = _named(text, saved)
    if ANYBODY.search(text):
        return set(saved)
    # We don't know if "Ravi" is a friend or family, so he counts for both.
    unknown = {n for n in saved if not _kinds(n)}
    if FAMILY.search(text):
        named |= unknown | {n for n in saved if _kinds(n) - NOT_FAMILY}
    if "friend" in _kinds(text):
        named |= unknown
    return named if named or _kinds(text) or FAMILY.search(text) else set(saved)


def to_ask(text: str, saved: who.People, blocked: set[str]) -> who.People:
    """Whose allergies to ask about before this order. Nobody, if it is only for the customer or if we
    remember nothing. What the message itself tells us is not asked again."""
    # "My friend is allergic to eggs" tells us something. "Dinner for my friend" is an order for others.
    parts = re.split(r"[,.;!?\n।]+|\b(?:who|but|because|and i'm|and i am)\b", text.lower().replace("’", "'"))
    plain = ", ".join(p for p in parts if not (arguments.mentions_allergy(p) or arguments.allergies(p)))
    if people.ONLY_ME.search(plain) or not (_named(plain, saved) or people.someone_else_eats(plain)):
        return {}
    meant = _meant(plain, saved)
    told = blocked | arguments.allergies(text)
    return {n: left for n, foods in saved.items() if n in meant and (left := sorted(set(foods) - told))}


def answered(text: str, asked: who.People) -> who.People:
    """Whose allergies count this time. If the answer isn't clear, everyone's do: that only hides food."""
    plain = text.lower().replace("’", "'")
    named = _named(plain, asked)
    rest = {name: foods for name, foods in asked.items() if name not in named}
    if UNSURE.search(plain):
        return asked
    if named:
        if EXCEPT.search(plain):
            return rest
        if ONLY.search(plain) or len(plain.split()) <= 3 and not consent.refuses(plain):
            return {name: foods for name, foods in asked.items() if name in named}
        return rest if CLEAR_NO.search(plain) or re.search(r"\bnot\b", plain) else asked
    return {} if CLEAR_NO.search(plain) else asked


def is_only_an_answer(text: str) -> bool:
    """"Yes" or "no, only my wife". Then the request itself is in the message before it."""
    return len(text.split()) <= 6 and not re.search(r"\d", text)


def remember(saved: list[dict] | None, new: who.People) -> list[dict]:
    known = {entry["who"]: entry["foods"] for entry in saved or []}
    for name, foods in new.items():
        merged = sorted({*known.pop(name, []), *foods})
        known[name] = merged  # the newest last
    return [{"who": name, "foods": foods} for name, foods in known.items()][-MOST:]
