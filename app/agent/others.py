"""The allergies that the customer told us about other people. "My wife" or "Ravi" is somebody we know, so
theirs count at once. "My friend" or "for two" may be somebody else this time, so then we ask."""

import re
from collections.abc import Iterable

from app.agent import arguments, consent, people, who

MOST = 12  # people we remember, the newest ones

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


def named(text: str, saved: who.People) -> set[str]:
    return _named(text.lower().replace("’", "'"), saved)


def names_somebody(text: str) -> bool:
    return bool(_kinds(text))


# Words after which "it is only his allergy" isn't certain any more.
MAYBE_BOTH = re.compile(
    r"\b(?:me too|same|also|as well|too|bhi|both|either|we|us|our|i am|i'm|i do|i have|mine|myself|and me|and i|me and|like me|hum|dono|everyone|all of)\b|भी|दोनों|हम", re.IGNORECASE)
ME_TOO = re.compile(
    r"(?<!not )\b(?:me too|so am i|so do i|as am i|same (?:for|with) me|same here|i (?:am|do|have it) too|i(?:'m| am| have it| do)? (?:also|as well)|and me(?: too)?(?=\s*(?:$|[,.!]))"
    r"|mujhe bhi|like me)\b|मुझे भी", re.IGNORECASE)
OF_AGE = r"(?:younger|elder|older|eldest|youngest|little|big|small|best|chhoti|chhota|badi|bada)"


def whose(text: str, typed: list[str] | None = None) -> dict[str, str]:
    """{"peanut": "friend"} for "my friend is allergic to peanuts", {"peanut": "me"} for "I'm allergic to
    peanuts". Only where the words leave no doubt: it corrects the AI, which sometimes mixes the two up.
    `typed` is everything the customer wrote before: "he" is the friend, if the friend is the only one there."""
    text = text.replace("’", "'")
    found: dict[str, set[str]] = {}
    parts = [p for p in re.split(r"[,.;!?\n।]+|\b(?:but|while|whereas|lekin)\b|\band (?=(?:my|i|i'm|he|she)\b)", text, flags=re.IGNORECASE) if p and p.strip()]
    for part in parts:
        foods = arguments.allergies(part)
        first = re.search(r"\b(?:i|i'm|im|me|mujhe|main|mujhko)\b|मुझे|मैं", part, re.IGNORECASE)
        kinds = _kinds(part)
        a_name = re.search(r"^\W*(?:and |so |ki )?([A-Z][a-z]{2,}) (?:is|has|can't|cannot|gets|ko)\b", part)
        if a_name and (a_name[1].lower() in NOT_A_NAME or a_name[1].lower() in KIND):
            a_name = None
        owner = "?"
        if re.search(r"\b(?:was|were|used to|as an?)\b", part, re.IGNORECASE):
            pass  # "he was allergic as a baby"
        elif first and not kinds and not a_name:
            owner = who.ME
        elif not first and len(kinds) == 1 and not a_name:
            word = re.search(rf"(?:\b({OF_AGE}) )?(?<![\w\u0900-\u097f])({'|'.join(w for w in KIND if KIND[w] in kinds)})(?![\w\u0900-\u097f])", part.lower())
            owner = " ".join(w for w in word.groups() if w) if word else "?"
        elif a_name and not first and not kinds:
            owner = a_name[1]
        elif not first and not kinds and (pronoun := re.search(r"\b(?:he|she|him|her)\b", part, re.IGNORECASE)):
            owner = meant_by(pronoun[0], [*(typed or []), text]) or "?"
        for food in foods:
            found.setdefault(food, set()).add(owner)
    sure = {food: next(iter(names)) for food, names in found.items() if len(names) == 1 and "?" not in names}
    if any(name != who.ME for name in sure.values()) and re.search(r"\b(?:me|i|myself|main) (?:and|&|\+|aur|or)\b", text, re.IGNORECASE):
        return {food: name for food, name in sure.items() if name == who.ME}
    if any(name != who.ME for name in sure.values()) and MAYBE_BOTH.search(" , ".join(p for p in parts if not arguments.allergies(p) or _kinds(p))):
        return {food: name for food, name in sure.items() if name == who.ME}
    return sure


PRONOUNS = {"he", "she", "him", "her", "his", "hers", "they", "them", "their", "someone", "somebody", "person", "uske", "usko", "use", "unko", "woh", "wo"}


WOMEN = {"wife", "daughter", "mother", "sister", "aunt"}
MEN = {"husband", "son", "father", "brother", "uncle"}
ONLY_HER = {"girlfriend", "grandmother", "grandma", "granny", "dadi", "nani", "दादी", "नानी"}
ONLY_HIM = {"boyfriend", "grandfather", "grandpa", "dada", "nana", "दादा", "नाना"}


def _can_be(name: str, pronoun: str) -> bool:
    """"She" isn't the brother. "Friend" and "Ravi" may be either."""
    words = set(name.lower().split())
    kinds = {KIND[w] for w in words if w in KIND}
    if pronoun in ("she", "her", "hers"):
        return not (kinds & MEN or words & ONLY_HIM)
    if pronoun in ("he", "him", "his"):
        return not (kinds & WOMEN or words & ONLY_HER)
    return True


def meant_by(pronoun: str, typed: list[str], known: Iterable[str] = ()) -> str | None:
    """The only one that "he" or "she" can be, of all the people named in this chat. None if it isn't clear."""
    people_ = {n for n in known if n != who.ME and n.lower() not in PRONOUNS | who.IS_ALL}
    in_names = {w for n in people_ for w in n.lower().split()}
    for text in typed:
        people_ |= {w for w in re.findall(r"[a-z\u0900-\u097f]+", NOT_PEOPLE.sub(" ", text.lower())) if w in KIND and w not in in_names}
        if _someone_new(text):  # "Dinner for Priya": we don't know who that is
            people_.add("?")
    fits = [n for n in people_ if n == "?" or _can_be(n, pronoun.lower())]
    return fits[0] if len(fits) == 1 and fits[0] != "?" else None


def without_pronouns(heard: who.People, typed: list[str], known: who.People) -> who.People:
    """"He can't have milk", and the AI sends "he" as a name. If it isn't clear who that is, it is a guest,
    and we ask next time."""
    result: who.People = {}
    for name, foods in heard.items():
        real = (meant_by(name, typed, known) or "guest") if name.lower() in PRONOUNS else name
        who.merge(result, {real: foods})
    return result


def sort_by_words(text: str, heard: who.People, typed: list[str] | None = None) -> who.People:
    """The AI's list, corrected where the words are clear about who has the allergy."""
    result = {name: list(foods) for name, foods in heard.items()}
    for food, owner in whose(text, typed).items():
        has_it = [n for n in result if food in result[n]]
        if not has_it:
            continue
        others_ = [n for n in has_it if n != who.ME]
        if owner == who.ME and who.ME not in has_it:
            result.setdefault(who.ME, []).append(food)
            for n in others_:
                result[n].remove(food)
        elif owner != who.ME and who.ME in has_it:
            result[who.ME].remove(food)
            if not others_:
                result.setdefault(owner, []).append(food)
    return {name: foods for name, foods in result.items() if foods}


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


KEEP = re.compile(
    r"\b(?:consider|include|remember|keep|avoid|careful|serious\w*|severe\w*|die|dies|dead|kill\w*|danger\w*|sick|still|must|important|always|of course|definitely|same|has it|allergic"
    r"|dhyan|yaad|zaroor|yes|yeah|yep|haan|sure)\b|हाँ|हां|ध्यान|ज़रूर|जरूर", re.IGNORECASE,
)
# "Don't forget them", "never ignore that", "don't leave them out": the "don't" is about forgetting.
DONT_DROP = re.compile(r"\b(?:don't|dont|do not|never|not to|mat|didn't|can't|cannot|no need to) (?:\w+ ){0,2}?(?:forget|ignore|skip|drop|remove|miss|leave|worry|bhool\w*)\b|\bbhool\w* mat\b|\bmat bhool\w*", re.IGNORECASE)
NOT_NEEDED = re.compile(
    r"\b(?:no need|not (?:this time|needed|today|now|necessary|required|the same|for (?:them|him|her)|relevant|coming|eating|with (?:us|me))|zaroorat nahi|zarurat nahi|rehne do|mat karo)\b"
    r"|\b(?:different|another|new|other) (?:friend|person|people|guests?|group|one)\b|\bsomeone else\b|\b(?:ignore|skip|forget|drop|remove) (?:them|it|that|those|this|all|his|her|their)\b"
    r"|\b(?:don't|dont|do not) (?:consider|avoid|need|use|include|leave out)\b|\b(?:isn't|aren't|not) (?:coming|eating|joining)\b|ज़रूरत नहीं|रहने दो", re.IGNORECASE,
)
NO = re.compile(r"^\W*(?:no|nope|nah|nahi|nahin|नहीं|मत)(?!\w)[\s,.!;।]*", re.IGNORECASE)
AFTER_NO = re.compile(
    r"\W*(?:(?:thanks|thank|you|please|pls|ji|need|it's|its|it|is|fine|ok|okay|they|he|she|that's|all|chahiye|karo|not|this|time|no|nope|nah|nahi|bhai|yaar|don't|for|today)\b\W*)*"
    r"(?:(?:just |now |go ahead and |then |i want |i'd like |let's )*(?:show|get|give|order|add|find|search|bring|make|continue|go|proceed|i want|i'd like|dikhao|mangao|lao)\b.*)?", re.IGNORECASE | re.DOTALL,
)


# "It's not a different friend" is the same one.
SAME_ONE = re.compile(r"\b(?:not|isn't|aren't|never) (?:a |an |any |the |some )?(?:different|another|new|other)\b|\bno (?:different|other|new)\b|\bnot (?:fine|ok|okay|good)\b|\bnot someone else\b", re.IGNORECASE)


def _refuses(plain: str) -> bool:
    """Only a plain "no" or a clear reason drops an allergy. "No! he'll die" keeps it, and so does
    everything that we don't understand."""
    if DONT_DROP.search(plain) or SAME_ONE.search(plain):
        return False
    if NOT_NEEDED.search(plain):
        return not re.search(r"\b(?:yes|yeah|haan|die|danger\w*|careful|serious\w*)\b", plain)
    return bool((no := NO.match(plain)) and not KEEP.search(plain) and AFTER_NO.fullmatch(plain[no.end() :]))


def answered(text: str, asked: who.People) -> who.People:
    """Whose allergies count this time. If the answer isn't clear, everyone's do: that only hides food."""
    plain = text.lower().replace("’", "'")
    named = _named(plain, asked)
    rest = {name: foods for name, foods in asked.items() if name not in named}
    if UNSURE.search(plain) or DONT_DROP.search(plain):
        return asked
    if re.search(r"\b(?:different|another|new|other) (?:friend|person|people|guests?|group|one)\b", plain) and _refuses(plain):
        return rest
    if named:
        if EXCEPT.search(plain):
            return rest
        if ONLY.search(plain) or len(plain.split()) <= 3 and not consent.refuses(plain):
            return {name: foods for name, foods in asked.items() if name in named}
        words = "|".join(re.escape(w) for w in sorted({*(n.lower() for n in named), *KIND}, key=len, reverse=True))
        about = NO.sub("", re.sub(rf"(?<!\w)(?:my |the )?(?:{words})(?:'?s)?(?!\w)", "them", plain))
        if DONT_DROP.search(plain) or KEEP.search(about):
            return asked
        return rest if _refuses(about) or _refuses(plain) or re.search(r"\bnot them\b", about) else asked
    # They read the names of the allergies in our question, so "only peanut" is an answer too.
    if foods := arguments.named(plain) & who.said(asked):
        if DONT_DROP.search(plain):
            return asked
        no = consent.refuses(plain)
        if EXCEPT.search(plain):
            return _without(asked, foods)
        if ONLY.search(plain) or len(plain.split()) <= 3 and not no:
            return _without(asked, who.said(asked) - foods)
        return asked  # "no peanuts" may mean both
    return {} if _refuses(plain) else asked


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
