"""The allergies that the customer told us about other people. "My wife" or "Ravi" is somebody we know, so
theirs count at once. "My friend" or "for two" may be somebody else this time, so then we ask."""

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


# Someone we have no word for: "my fiancée", "me and Aman", "Aman ke liye". Then we aren't sure, and ask.
A_NAME = re.compile(
    r"\b(?:me|i|myself|main) (?:and|&|\+|aur) (?:my )?([^\W\d_]{3,})|\b(?:for|with) (?:my|our) (?:\w+ )??([^\W\d_]{3,})(?=\W*$|\s*[,.!?;]|\s+(?:and|who|under|with|in|please|pls|he|she|you|to|for)\b)"
    r"|\b(?:mere|meri|mera) ([^\W\d_]{3,}) (?:ke liye|ke saath|aur)|\b(?i:for|with|and) (?-i:([A-Z][a-z]{2,}))\b|\b(?-i:([A-Z][a-z]{2,})) ke (?:liye|saath)",
    re.IGNORECASE,
)
NOT_A_NAME = set((
    "dinner lunch breakfast brunch snack snacks meal meals supper dessert birthday party order budget cart evening morning night "
    "today tonight tomorrow weekend diet health stomach taste mood trip office home house self usual address account profile card "
    "monday tuesday wednesday thursday friday saturday sunday diwali holi eid christmas navratri new year delivery free "
    "show get give find need want order add make tell see please have had food something anything some the any all you will would can "
    "like love are was also then not only just too under with veg nonveg vegetarian vegan jain spicy hot sweet cold fresh light quick "
    "north south indian chinese italian mughlai bengali punjabi street healthy seafood rice dosa biryani idli vada paneer chicken "
    "mutton fish egg eggs dal roti naan pizza burger noodles soup salad tea coffee lassi raita chutney curry thali khana kuch"
).split())


def _someone_new(text: str) -> bool:
    words = [w.lower() for found in A_NAME.findall(NOT_PEOPLE.sub(" ", text)) for w in found if w]
    return any(w not in NOT_A_NAME and w not in KIND and not FAMILY.fullmatch(w) and not people.ONLY_ME.search(w) for w in words)


def _kinds(text: str) -> set[str]:
    return {KIND[w] for w in re.findall(r"[\w\u0900-\u097f-]+", NOT_PEOPLE.sub(" ", text.lower())) if w in KIND}


def _named(text: str, saved: who.People) -> set[str]:
    """The people we remember that the message names: "Ravi", "my mom" for "mother", "kids" for "son"."""
    text = NOT_PEOPLE.sub(" ", text)
    exact = {n for n in saved if len(n) > 1 and re.search(rf"(?<!\w){re.escape(n.lower())}(?:'?s)?(?!\w)", text)}
    kinds = _kinds(text)
    # "My younger daughter" is not the elder one. "My daughter" may be either.
    settled = {k for n in exact if " " in n for k in _kinds(n)}
    kinds |= {also for k in kinds for also in ALSO.get(k, ())}
    return exact | {n for n in saved if _kinds(n) & (kinds - settled)}


def _meant(text: str, saved: who.People, someone_new: bool) -> set[str]:
    """Whose allergies this order may be about. If the message says who eats, only theirs. If we aren't
    sure who that is, everyone's: we ask, so the customer decides."""
    named = _named(text, saved)
    if ANYBODY.search(text) or someone_new:
        return set(saved)
    # We don't know if "Ravi" is a friend or family, so he counts for both.
    unknown = {n for n in saved if not _kinds(n)}
    if FAMILY.search(text):
        named |= unknown | {n for n in saved if _kinds(n) - NOT_FAMILY}
    if "friend" in _kinds(text):
        named |= unknown
    return named if named or _kinds(text) or FAMILY.search(text) else set(saved)


def _surely(text: str, saved: who.People) -> set[str]:
    """Those the message names so clearly that we don't have to ask: "Ravi", "my younger daughter", or
    "my wife" if we remember one. Not "my friend", and not "my daughter" if we remember two."""
    sure, kinds = set(), _kinds(text) - NOT_FAMILY
    for name in _named(text, saved):
        exact = re.search(rf"(?<!\w){re.escape(name.lower())}(?:'?s)?(?!\w)", text)
        own = _kinds(name)
        alike = [n for n in saved if _kinds(n) & own]
        if exact and (not own or " " in name) or own & kinds and len(alike) == 1:
            sure.add(name)
    return sure


def sort_out(text: str, saved: who.People, blocked: set[str]) -> tuple[who.People, who.People]:
    """Whose allergies count for this order, and whose we have to ask about. Nobody's, if it is only for the
    customer or if we remember nothing. What the message itself tells us is not asked again."""
    # "My friend is allergic to eggs" tells us something. "Dinner for my friend" is an order for others.
    parts = re.split(r"[,.;!?\n।]+|\b(?:who|but|because|and i'm|and i am)\b", text.replace("’", "'"), flags=re.IGNORECASE)
    written = ", ".join(p.strip() for p in parts if p.strip() and not (arguments.mentions_allergy(p) or arguments.allergies(p)))
    known = "|".join(re.escape(n) for n in saved if n and not _kinds(n))
    # So that "Ravi wants biryani" is read like "my friend wants biryani".
    as_friend = re.sub(rf"(?<!\w)(?:{known})(?!\w)", "my friend", written, flags=re.IGNORECASE) if known else written
    someone_new = _someone_new(as_friend)
    if people.ONLY_ME.search(written) or not (
        someone_new or people.someone_else_eats(as_friend.replace(", ", " and "))
    ):
        return {}, {}
    plain = written.lower()
    sure, meant = _surely(plain, saved), _meant(plain, saved, someone_new)
    told = blocked | arguments.allergies(text)
    left = {n: foods for n, all_ in saved.items() if (foods := sorted(set(all_) - told))}
    return {n: f for n, f in left.items() if n in sure}, {n: f for n, f in left.items() if n in meant - sure}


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
    # They read the names of the allergies in our question, so "only peanut" is an answer too.
    if foods := arguments.named(plain) & who.said(asked):
        no = consent.refuses(plain) or CLEAR_NO.search(plain)
        if EXCEPT.search(plain):
            return _without(asked, foods)
        if ONLY.search(plain) or len(plain.split()) <= 3 and not no:
            return _without(asked, who.said(asked) - foods)
        return asked  # "no peanuts" may mean both
    return {} if CLEAR_NO.search(plain) else asked


def _without(known: who.People, foods: set[str]) -> who.People:
    return {name: left for name, theirs in known.items() if (left := [f for f in theirs if f not in foods])}


def is_only_an_answer(text: str) -> bool:
    """"Yes" or "no, only my wife". Then the request itself is in the message before it."""
    return len(text.split()) <= 6 and not re.search(r"\d", text)


def remember(saved: list[dict] | None, new: who.People) -> list[dict]:
    known = {entry["who"]: entry["foods"] for entry in saved or []}
    for name, foods in new.items():
        same = next((n for n in known if n.lower() == name.lower()), name)
        known[same] = sorted({*known.pop(same, []), *foods})  # the newest last
    return [{"who": name, "foods": foods} for name, foods in known.items()][-MOST:]
