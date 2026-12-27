"""What Genie's code says itself, in the customer's language: English, Hinglish or Hindi.
The AI writes the rest. For any other language, these lines are in English."""

import re
from collections.abc import Iterable

ENGLISH, HINGLISH, HINDI = range(3)

SAY = {
    "place": (
        "Say **yes** to place this order, or tell me what to change.",
        "Order karne ke liye **haan** boliye, ya bataiye kya badalna hai.",
        "ऑर्डर करने के लिए **हाँ** लिखिए, या बताइए क्या बदलना है।",
    ),
    "saved": (
        "Saved **{foods}** as your allergy.",
        "**{foods}** aapki allergy mein save kar liya hai.",
        "**{foods}** आपकी एलर्जी में सेव कर लिया है।",
    ),
    "to be safe": (
        "To be safe, I'm leaving out **{foods}** in this chat. If it's an allergy, say **I'm allergic** with its name.",
        "Safe rehne ke liye is chat mein **{foods}** nahi dikhaunga. Agar allergy hai to uske naam ke saath **mujhe allergy hai** boliye.",
        "सुरक्षित रहने के लिए इस चैट में **{foods}** नहीं दिखाऊँगा। अगर एलर्जी है तो उसके नाम के साथ **मुझे एलर्जी है** लिखिए।",
    ),
    "only today?": (
        "If it's only for today, say **just today**.",
        "Agar yeh sirf aaj ke liye hai to **sirf aaj** boliye.",
        "अगर यह सिर्फ आज के लिए है तो **सिर्फ आज** लिखिए।",
    ),
    "fine again?": (
        "Show dishes with **{foods}** again in this chat? Say **yes**.",
        "Is chat mein **{foods}** wale dishes phir se dikhaoon? **Haan** boliye.",
        "इस चैट में **{foods}** वाली डिश फिर से दिखाऊँ? **हाँ** लिखिए।",
    ),
    "shown again": (
        "Okay, dishes with **{foods}** are back in this chat.",
        "Theek hai, is chat mein **{foods}** wale dishes phir se dikhenge.",
        "ठीक है, इस चैट में **{foods}** वाली डिश फिर से दिखेंगी।",
    ),
    "not added": (
        "Nothing is in your cart yet. Tell me which one to add.",
        "Abhi aapke cart mein kuch nahi hai. Bataiye kaunsa add karoon.",
        "अभी आपके कार्ट में कुछ नहीं है। बताइए कौन सा जोड़ूँ।",
    ),
    "just today": (
        "Okay, I'm leaving out {foods} in this chat only. It isn't saved as an allergy.",
        "Theek hai, {foods} sirf is chat mein nahi dikhaunga. Allergy mein save nahi hai.",
        "ठीक है, {foods} सिर्फ इस चैट में नहीं दिखाऊँगा। एलर्जी में सेव नहीं है।",
    ),
    "stays": (
        "Okay, {foods} stays saved until you ask me to remove it.",
        "Theek hai, {foods} save rahega, jab tak aap hatane ko na kahein.",
        "ठीक है, {foods} सेव रहेगा, जब तक आप हटाने को न कहें।",
    ),
    "forget?": (
        "Remove this allergy?\n• {foods}\n\nThen I may show dishes with it again. Say **yes** to remove it.",
        "Yeh allergy hata doon?\n• {foods}\n\nPhir iske dishes dikh sakte hain. Hatane ke liye **haan** boliye.",
        "यह एलर्जी हटा दूँ?\n• {foods}\n\nफिर इसकी डिश दिख सकती हैं। हटाने के लिए **हाँ** लिखिए।",
    ),
    "whose?": (
        "Whose allergy should I remove?\n• {foods}\n\nSay for example **remove my allergy** or **remove my {name}'s allergy**.",
        "Kiski allergy hataun?\n• {foods}\n\nJaise boliye **remove my allergy** ya **remove my {name}'s allergy**.",
        "किसकी एलर्जी हटाऊँ?\n• {foods}\n\nजैसे लिखिए **remove my allergy** या **remove my {name}'s allergy**।",
    ),
    "forgotten": (
        "Done. I removed {foods}.",
        "Ho gaya. {foods} hata diya.",
        "हो गया। {foods} हटा दिया।",
    ),
    "ask others": (
        "You told me about these allergies before:\n• {foods}\n\nShould I consider them for this order? "
        "Say **yes** or **no**{which}.",
        "Aapne pehle yeh allergies batayi thi:\n• {foods}\n\nKya is order mein inka dhyan rakhoon? "
        "**Haan** ya **nahi** boliye{which}.",
        "आपने पहले ये एलर्जी बताई थीं:\n• {foods}\n\nक्या इस ऑर्डर में इनका ध्यान रखूँ? "
        "**हाँ** या **नहीं** लिखिए{which}।",
    ),
    "which": (", or which ones, like **only {food}**", ", ya kaunsi, jaise **sirf {food}**", ", या कौन सी, जैसे **सिर्फ {food}**"),
    "not this time": (
        "As you said, I'm not leaving out {foods} this time.",
        "Jaisa aapne kaha, is baar {foods} nahi hata raha hoon.",
        "जैसा आपने कहा, इस बार {foods} नहीं हटा रहा हूँ।",
    ),
    "leaving out": (
        "Leaving out dishes with {foods}…",
        "Inke bina dishes dekh raha hoon: {foods}…",
        "इनके बिना डिश देख रहा हूँ: {foods}…",
    ),
    "you": ("you", "aap", "आप"),
    "today": ("today", "aaj", "आज"),
    "avoiding": (
        "In this chat I'm avoiding {foods}.",
        "Is chat mein main yeh avoid kar raha hoon: {foods}.",
        "इस चैट में मैं इनसे बच रहा हूँ: {foods}।",
    ),
    "cannot": (
        "Our menus don't list **{foods}**, so I can't check for that.",
        "Hamare menu mein **{foods}** likha nahi hota, isliye main check nahi kar sakta.",
        "हमारे मेन्यू में **{foods}** लिखा नहीं होता, इसलिए मैं जाँच नहीं कर सकता।",
    ),
    "wrong": (
        "If that's wrong, say **remove the allergy**, or press Remove in the cart.",
        "Agar yeh galat hai to **allergy hata do** boliye, ya cart mein Remove dabaiye.",
        "अगर यह गलत है तो **एलर्जी हटा दो** लिखिए, या कार्ट में Remove दबाइए।",
    ),
    "latest": (
        "Here is the latest version of your order.",
        "Yeh raha aapka latest order.",
        "यह रहा आपका अभी का ऑर्डर।",
    ),
    "sure": (
        "{reasons} Are you sure? Say **yes** again to place this order.",
        "{reasons} Pakka? Order karne ke liye phir se **haan** boliye.",
        "{reasons} पक्का? ऑर्डर करने के लिए फिर से **हाँ** लिखिए।",
    ),
    "done": (
        "Done! {restaurant} has your order for ₹{total}. It should arrive in about {minutes} minutes.",
        "Ho gaya! {restaurant} ko aapka ₹{total} ka order mil gaya hai. Yeh lagbhag {minutes} minute mein pahunchega.",
        "हो गया! {restaurant} को आपका ₹{total} का ऑर्डर मिल गया है। यह लगभग {minutes} मिनट में पहुँचेगा।",
    ),
    "cancel?": (
        "Cancel your order from {restaurant} ({food})? There is no refund: you still pay the full "
        "₹{total}. Say **yes** to cancel it.",
        "{restaurant} ka order ({food}) cancel karein? Refund nahi milega: poore ₹{total} dene honge. "
        "Cancel karne ke liye **haan** boliye.",
        "{restaurant} का ऑर्डर ({food}) कैंसल करें? रिफ़ंड नहीं मिलेगा: पूरे ₹{total} देने होंगे। "
        "कैंसल करने के लिए **हाँ** लिखिए।",
    ),
    "cancelled": (
        "Your order from {restaurant} is cancelled. You are still charged ₹{fee}.",
        "{restaurant} ka aapka order cancel ho gaya hai. ₹{fee} phir bhi dene honge.",
        "{restaurant} का आपका ऑर्डर कैंसल हो गया है। ₹{fee} फिर भी देने होंगे।",
    ),
    "more": (
        "These are the best {shown} of {count} that fit. Say **show more** to see the rest.",
        "{count} mein se yeh best {shown} hain. Baaki dekhne ke liye **aur dikhao** boliye.",
        "{count} में से ये सबसे अच्छे {shown} हैं। बाकी देखने के लिए **और दिखाओ** लिखिए।",
    ),
    "places": (
        "The best {shown} of {count} restaurants that are open now and have food for you{order}:",
        "{count} khule restaurants mein se {shown}, jinme aapke liye khana hai{order}:",
        "{count} खुले रेस्टोरेंट में से {shown}, जिनमें आपके लिए खाना है{order}:",
    ),
    "all places": (
        "These are all {count} restaurants that are open now and have food for you{order}:",
        "Abhi yeh {count} hi restaurants khule hain jinme aapke liye khana hai{order}:",
        "अभी यही {count} रेस्टोरेंट खुले हैं जिनमें आपके लिए खाना है{order}:",
    ),
    "nearest": (", fastest delivery first", ", sabse jaldi delivery pehle", ", सबसे जल्दी डिलीवरी पहले"),
    "which place": (
        "Say a name to see its menu.",
        "Menu dekhne ke liye naam boliye.",
        "मेन्यू देखने के लिए नाम लिखिए।",
    ),
    "show all?": (
        "There are {count} dishes from {places} restaurants that fit you. Do you want to see all {count}?",
        "Aapke liye {places} restaurants mein {count} dishes hain. Kya sabhi {count} dekhni hain?",
        "आपके लिए {places} रेस्टोरेंट में {count} डिश हैं। क्या सभी {count} देखनी हैं?",
    ),
    "or the last list": (
        "For the rest of the last list, say **show more**.",
        "Pichli list ki baaki dishes ke liye **aur dikhao** boliye.",
        "पिछली लिस्ट की बाकी डिश के लिए **और दिखाओ** लिखिए।",
    ),
    "all of them": (
        "Here are all {count} dishes.",
        "Yeh rahi sabhi {count} dishes.",
        "ये रहीं सभी {count} डिश।",
    ),
    "not all": (
        "OK. Tell me what you feel like eating, and I'll find it.",
        "Theek hai. Bataiye kya khane ka mann hai, main dhoondh deta hoon.",
        "ठीक है। बताइए क्या खाने का मन है, मैं ढूँढ देता हूँ।",
    ),
    "which dish": (
        "{places} restaurants have {dish}, {count} dishes in all. Which one, and from where?",
        "{dish} {places} restaurants mein hai, kul {count}. Kaunsa wala, aur kahan se?",
        "{dish} {places} रेस्टोरेंट में है, कुल {count}। कौन सा वाला, और कहाँ से?",
    ),
    "which size": (
        "{place} has {count} kinds of {dish}. Which one?",
        "{place} mein {dish} {count} tarah ka hai. Kaunsa wala?",
        "{place} में {dish} {count} तरह का है। कौन सा वाला?",
    ),
    "which of them": (
        "{count} open restaurants have that name. Which one do you mean?",
        "Is naam ke {count} restaurants khule hain. Kaunsa wala?",
        "इस नाम के {count} रेस्टोरेंट खुले हैं। कौन सा वाला?",
    ),
    "too dear together": (
        "{many} of these cost at least ₹{least} together, which is above your ₹{limit}. Raise the limit, or ask for fewer.",
        "{many} ka kam se kam ₹{least} hoga, jo aapke ₹{limit} se zyada hai. Limit badhaiye ya kam mangaiye.",
        "{many} का कम से कम ₹{least} होगा, जो आपके ₹{limit} से ज़्यादा है। लिमिट बढ़ाइए या कम मँगाइए।",
    ),
    "again": (
        "Here is the list again.",
        "Yeh rahi list phir se.",
        "यह रही लिस्ट फिर से।",
    ),
    "fewer": (
        "Only {count} fit, so these are all of them.",
        "Sirf {count} hi mile, yeh sab yahin hain.",
        "सिर्फ़ {count} ही मिले, ये सब यहीं हैं।",
    ),
    "rest": (
        "Here is everything else that fits.",
        "Yeh rahe baaki sab.",
        "ये रहे बाकी सब।",
    ),
    "next": (
        "Here are the next {count}. **{left}** more fit, so say **show more** to go on.",
        "Yeh rahe agle {count}. **{left}** aur hain, aage dekhne ke liye **show more** boliye.",
        "ये रहे अगले {count}। **{left}** और हैं, आगे देखने के लिए **show more** बोलिए।",
    ),
    "also asked": (
        "You also asked for **{dishes}**. Type the name to add it.",
        "Aapne **{dishes}** bhi manga tha. Add karne ke liye naam likhiye.",
        "आपने **{dishes}** भी माँगा था। जोड़ने के लिए नाम लिखिए।",
    ),
    "not in it": (
        "**{dish}** is not in this order: it {why}.",
        "**{dish}** is order mein nahi hai: it {why}.",
        "**{dish}** इस ऑर्डर में नहीं है: it {why}.",
    ),
    "no more": (
        "That was everything that fits. Tell me what to change, and I'll search again.",
        "Bas itne hi hain. Kya badalna hai bataiye, main phir se dhoondhta hoon.",
        "बस इतने ही हैं। क्या बदलना है बताइए, मैं फिर से ढूँढता हूँ।",
    ),
    "cancel all?": (
        "Cancel these {count} orders?\n{lines}\n\nThere is no refund: you still pay the full ₹{total}. Say **yes** to cancel all of them.",
        "Yeh {count} orders cancel karein?\n{lines}\n\nRefund nahi milega: poore ₹{total} dene honge. Sab cancel karne ke liye **haan** boliye.",
        "ये {count} ऑर्डर कैंसल करें?\n{lines}\n\nरिफ़ंड नहीं मिलेगा: पूरे ₹{total} देने होंगे। सब कैंसल करने के लिए **हाँ** लिखिए।",
    ),
    "clear yes": (
        "Cancelling can't be undone, so I need a clear yes.",
        "Cancel hone ke baad wapas nahi hoga, isliye saaf haan chahiye.",
        "कैंसल होने के बाद वापस नहीं होगा, इसलिए साफ़ हाँ चाहिए।",
    ),
    "too late": (
        "Your order from {restaurant} ({food}) {status}, so it can't be cancelled any more.",
        "{restaurant} ka order ({food}) ab cancel nahi ho sakta: {status}.",
        "{restaurant} का ऑर्डर ({food}) अब कैंसल नहीं हो सकता: {status}।",
    ),
    "OUT_FOR_DELIVERY": ("is already out for delivery", "woh delivery ke liye nikal chuka hai", "वह डिलीवरी के लिए निकल चुका है"),
    "DELIVERED": ("was already delivered", "woh deliver ho chuka hai", "वह डिलीवर हो चुका है"),
    "CANCELLED": ("is already cancelled", "woh pehle hi cancel ho chuka hai", "वह पहले ही कैंसल हो चुका है"),
    "kept": (
        "I kept your order. Nothing was cancelled. If you do want to cancel it, say **cancel my order**.",
        "Aapka order waisa hi hai, kuch cancel nahi hua. Cancel karna ho to **mera order cancel karo** boliye.",
        "आपका ऑर्डर वैसा ही है, कुछ कैंसल नहीं हुआ। कैंसल करना हो तो **मेरा ऑर्डर कैंसल करो** लिखिए।",
    ),
    "added": (
        "Added {dish} from {place}.",
        "{place} se {dish} add kar diya.",
        "{place} से {dish} जोड़ दिया।",
    ),
    "empty": (
        "Your cart is empty. What would you like to eat?",
        "Aapka cart khaali hai. Aap kya khana chahenge?",
        "आपका कार्ट खाली है। आप क्या खाना चाहेंगे?",
    ),
    "used up": (
        "I've used up today's AI messages, so I can't chat until tomorrow. Your cart is saved, and you can still order with **Browse** and the cart.",
        "Aaj ke AI messages khatam ho gaye, isliye main kal tak chat nahi kar sakta. Aapka cart saved hai, aur aap **Browse** aur cart se order kar sakte hain.",
        "आज के AI मैसेज ख़त्म हो गए, इसलिए मैं कल तक चैट नहीं कर सकता। आपका कार्ट सुरक्षित है, और आप **Browse** और कार्ट से ऑर्डर कर सकते हैं।",
    ),
    "busy": (
        "I'm getting too many requests right now. Please try again in a minute. Your cart is saved.",
        "Abhi bahut zyada requests aa rahi hain. Ek minute baad phir try kijiye. Aapka cart saved hai.",
        "अभी बहुत ज़्यादा रिक्वेस्ट आ रही हैं। एक मिनट बाद फिर कोशिश कीजिए। आपका कार्ट सुरक्षित है।",
    ),
}

FOODS = {
    "peanut": ("peanut", "moongfali", "मूंगफली"), "tree_nut": ("tree nuts", "kaju-badam", "काजू-बादाम"),
    "dairy": ("dairy", "doodh ki cheezein", "दूध की चीज़ें"), "soy": ("soy", "soya", "सोया"),
    "gluten": ("gluten", "gluten (gehu)", "ग्लूटेन (गेहूँ)"), "egg": ("egg", "anda", "अंडा"),
    "shellfish": ("shellfish", "jhinga", "झींगा"),
}


def foods(names: Iterable[str], lang: int) -> str:
    return ", ".join(FOODS[n][lang] if n in FOODS else n.replace("_", " ") for n in sorted(names))


# Reasons and warnings come from the services, which also serve other apps, so they are in English.
FROM_SERVICES = [
    (r"The total is ₹(\d+), above ₹([\d,]+)\.",
     r"Total ₹\1 hai, ₹\2 se zyada.", r"कुल ₹\1 है, ₹\2 से ज़्यादा।"),
    (r"The total is ₹(\d+), above your usual budget of ₹(\d+)\.",
     r"Total ₹\1 hai, aapke usual budget ₹\2 se zyada.", r"कुल ₹\1 है, आपके आम बजट ₹\2 से ज़्यादा।"),
    (r"The total is ₹(\d+), but the first limit was ₹(\d+)\.",
     r"Total ₹\1 hai, par pehli limit ₹\2 thi.", r"कुल ₹\1 है, पर पहली सीमा ₹\2 थी।"),
    (r"It takes about (\d+) minutes, more than the (\d+) you asked for\.",
     r"Ismein lagbhag \1 minute lagenge, aapke bataye \2 se zyada.",
     r"इसमें लगभग \1 मिनट लगेंगे, आपके बताए \2 से ज़्यादा।"),
    (r"This replaced what was in your cart: (.+?)\.(?=\s|$)",
     r"Isne aapke cart ki purani cheezein hata di: \1.", r"इसने आपके कार्ट की पुरानी चीज़ें हटा दीं: \1।"),
]


def language(messages: list[str], reply_in: str) -> int:
    """`reply_in` is what `language.of` found. Only Hindi has lines in its own script here."""
    if reply_in == "Hinglish":
        return HINGLISH
    newest = next((m for m in reversed(messages) if re.search(r"[^\W\d_a-zA-ZÀ-ÿ]", m)), "")
    return HINDI if reply_in != "English" and re.search(r"[\u0900-\u097f]", newest) else ENGLISH


def say(key: str, lang: int, **values: object) -> str:
    return SAY[key][lang].format(**values)


def translate(text: str, lang: int) -> str:
    """A sentence we don't know stays in English, which is better than losing it."""
    if lang != ENGLISH:
        for pattern, *others in FROM_SERVICES:
            text = re.sub(pattern, others[lang - 1], text)
    return text
