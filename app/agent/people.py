"""Notices that a customer orders for someone else too, so that we ask for that person's allergies.
We never ask when nobody else was mentioned. A mistake here only shows or hides one line of text: it
can't unblock a food."""

import re

PERSON = (
    r"(?:daughters?|sons?|kids?|child(?:ren)?|baby(?! corn)|toddler|wife|husband|partner|girlfriend|boyfriend"
    r"|m[ou]mm?y?|mother(?! dairy)|dad(?:dy)?|father|parents?|brothers?|sisters?|siblings?|friends?|family|families"
    r"|cousins?|uncle|aunt(?:y|ie)?|grand\w+|relatives?|in-laws|room ?mates?|flat ?mates?|neighbou?rs?|guests?"
    r"|visitors?|colleagues?|co-?workers?|team|staff|boss|class|party|office|gathering|everyone|everybody|someone"
    r"|somebody|others|them|him|her|us|all of us|both of us"
    r"|beti|beta|bete|betiyon|bachch?[aeo]n?|bachch?on|biwi|patni|pati|maa|mummy|papa|bhai|behen|behan|dost\w*"
    r"|parivaar|parivar|mehmaan\w*|sab|sabhi|dono)"
)
NUMBER = r"(?:[2-9]|[1-4]\d|50|two|three|four|five|six|seven|eight|nine|ten|twelve|twenty|do|teen|char|chaar|paanch)"
SOMEONE_ELSE = re.compile(
    # "for my little daughter", "for two", "for 5 people". Not "for 30 minutes" or "for 200 rupees".
    rf"\bfor (?:(?:my|our|the|a|an|some|her|his|all|both|me and|myself and|\w+ and) )*(?:\w+ )?{PERSON}\b"
    rf"|\bfor {NUMBER}(?= (?:people|persons?|guests?|adults|kids|of us)|\s*(?:$|[.,;!]|and\b|please\b|under\b|with\b|you\b))"
    rf"|\b{NUMBER} (?:people|persons|guests|adults|kids|friends|of us)\b|\b(?:people|guests|friends|family) (?:are )?coming\b"
    # They eat too: "my friend is coming", "me and my wife", "with my family".
    rf"|\b(?:my|our) (?!office|party|class)(?:\w+ )?{PERSON} (?:is|are|will|also|too|wants?|likes?|loves?|needs?|eats?|can't|has|have|and (?:i|me)\b)"
    rf"|\b(?:me|i|myself) (?:and|\+|&) (?:my |a |the )?(?:\w+ )?{PERSON}\b|\bwith (?:my|our|some|a|an) (?:\w+ )?{PERSON}\b"
    rf"|\bwe(?:'re| are) {NUMBER}\b|\bwe are hungry\b|\bevery(?:one|body) is\b|\b(?:have|having) (?:some )?(?:guests|friends|people) ?(?:over|today|tonight|$)"
    rf"|\bparty of {NUMBER}\b"
    rf"|\b{PERSON} (?:ke liye|k liye|ke saath|ko|aa rahe|aa rahi|bhi)\b|\b{NUMBER} log(?:on)?\b|\bhum {NUMBER}\b|\bhum (?:dono|sab)\b"
    r"|(?:बेटी|बेटे|बेटा|बच्चे|बच्चों|पत्नी|पति|माँ|मां|मम्मी|पापा|भाई|बहन|दोस्त|दोस्तों|परिवार|मेहमान\S*|सब|सबके|दोनों) (?:के लिए|को|के साथ|भी|आ रहे)"
    r"|(?:दो|तीन|चार|पाँच|पांच|\d+) (?:लोग|लोगों|जन)",
    re.IGNORECASE,
)
ONLY_ME = re.compile(r"\b(?:not|isn't|nahi) for\b|\b(?:just|only) (?:for )?me\b|\bsirf mere liye\b", re.IGNORECASE)


def someone_else_eats(text: str) -> bool:
    text = text.replace("’", "'")
    return bool(SOMEONE_ELSE.search(text)) and not ONLY_ME.search(text)
