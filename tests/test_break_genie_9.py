"""Round nine: replies in the customer's language, one question instead of two, and waiting for Google."""

import asyncio
import re

import httpx
import openai
import pytest

from app.agent import llm, phrases
from app.agent.choice import without_yes_question
from app.agent.consent import asks_to_cancel_order, is_clear_yes, is_yes_to_cancel
from tests.test_break_genie import orders
from tests.test_genie import genie  # noqa: F401

ADD = [("add_to_cart", {"dish_id": "D0001"})], [("preview_order", {})]


@pytest.mark.parametrize(("hello", "yes", "cancel", "words"), [
    ("ek dosa chahiye, aap chuno", "haan", "mera order cancel karo", ("haan", "Ho gaya!", "cancel karein?", "cancel ho gaya")),
    ("एक डोसा चाहिए, you choose", "हाँ", "मेरा ऑर्डर कैंसल करो", ("हाँ", "हो गया!", "कैंसल करें?", "कैंसल हो गया")),
    ("a dosa, you choose", "yes", "cancel my order", ("yes", "Done!", "Cancel your order", "is cancelled")),
])
def test_a_whole_order_in_one_language(client, genie, new_user, hello, yes, cancel, words):  # noqa: F811
    user = new_user()
    assert f"**{words[0]}**" in genie(user, hello, *ADD, "OK.").text
    assert words[1] in genie(user, yes).text and orders(client, user)[0]["status"] == "PLACED"
    assert words[2] in genie(user, cancel).text  # the AI is not asked
    assert words[3] in genie(user, yes).text and orders(client, user)[0]["status"] == "CANCELLED"


@pytest.mark.parametrize("lang", [phrases.ENGLISH, phrases.HINGLISH, phrases.HINDI])
def test_the_word_we_ask_for_is_understood(lang):
    """If a line says "answer X", X must work."""
    word = phrases.say("place", lang).split("**")[1]
    assert is_clear_yes(word) and is_yes_to_cancel(word)
    assert word in phrases.SAY["sure"][lang] and word in phrases.SAY["cancel?"][lang]
    assert asks_to_cancel_order(phrases.say("kept", lang).split("**")[1])


def test_every_line_has_the_same_values_in_every_language():
    for key, lines in phrases.SAY.items():
        assert len(lines) == 3 and len({tuple(sorted(set(re.findall(r"{(\w+)}", x)))) for x in lines}) == 1, key


@pytest.mark.parametrize("text", [
    "The total is ₹2720, above ₹2,000.", "The total is ₹700, above your usual budget of ₹500.",
    "The total is ₹700, but the first limit was ₹300.", "It takes about 51 minutes, more than the 30 you asked for.",
    "This replaced what was in your cart: 1 x Idli (Large) from Dosa Co. 7.",
])
def test_warnings_keep_their_numbers(text):
    for lang in (phrases.HINGLISH, phrases.HINDI):
        other = phrases.translate(text, lang)
        assert other != text and re.findall(r"\d+", other) == re.findall(r"\d+", text)
    assert phrases.translate(text, phrases.ENGLISH) == text
    assert phrases.translate("Something new.", phrases.HINDI) == "Something new."


def test_large_order_in_hindi_still_needs_two_yeses(client, genie, new_user):  # noqa: F811
    user = new_user()
    genie(user, "छह डोसा, you choose", [("add_to_cart", {"dish_id": "D0001", "quantity": 6})], [("preview_order", {})], "ठीक।")
    assert "फिर से **हाँ**" in genie(user, "हाँ").text and orders(client, user) == []
    genie(user, "हाँ")
    assert len(orders(client, user)) == 1


def test_another_script_gets_english_lines(genie, new_user):  # noqa: F811
    assert "Say **yes**" in genie(new_user(), "ஒரு தோசை, you choose", *ADD, "சரி.").text


@pytest.mark.parametrize(("text", "left"), [
    ("Shall I place the order?", ""), ("Does everything look good?", ""), ("Kya order confirm karein?", ""),
    ("Added it for ₹286. Shall I place the order?", "Added it for ₹286. "),
    ("Dosa cart mein add kar diya hai, kya hum order confirm karein?", None), ("Would you like to order a drink too?", None),
    ("Would you like to place this order without the dosa?", None), ("Should I confirm this order for tomorrow?", None),
    ("Shall I place this order with extra chutney?", None), ("Shall I go ahead and place this order for you?", ""),
    ("Kya aap order confirm karna chahte hain?", ""), ("क्या आप इस ऑर्डर की पुष्टि करना चाहते हैं?", ""),
    ("Does this look good, or shall I change it?", None), ("Is it for two people?", None), ("Shall I make it less spicy?", None),
    ("मैने डोसा जोड़ दिया है, क्या आप इस ऑर्डर की पुष्टि करना चाहते हैं?", None), ("I placed nothing yet.", None),
])
def test_only_the_question_for_the_yes_goes(text, left):
    assert without_yes_question(text) == (text if left is None else left)


def test_one_question_not_two(genie, new_user):  # noqa: F811
    turn = genie(new_user(), "a dosa, you choose", *ADD, "I picked a dosa. Does this look good to place the order?")
    assert "I picked a dosa." in turn.text and turn.text.count("place") == 1
    # Without a preview nothing asks for the yes, so the AI's question stays.
    assert "look good?" in genie(new_user(), "hi", "Does this look good?").text


def busy(text):
    return openai.RateLimitError(text, response=httpx.Response(429, request=httpx.Request("POST", "http://x")), body=text)


def run(monkeypatch, *answers):
    """Each answer is an error to raise, or a text. Returns what came out, and how long it slept."""
    answers, slept = list(answers), []

    async def provider(_i, _m, _t, _c, _usage, reply):
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        reply.text = answer
        yield answer

    async def sleep(seconds):
        slept.append(seconds)

    monkeypatch.setattr(llm, "_openai", provider)
    monkeypatch.setattr(llm, "_gemini", provider)
    monkeypatch.setattr(llm.asyncio, "sleep", sleep)

    async def collect():
        return [p async for p in llm.stream("", [], [], llm.Usage(), llm.Reply())]

    return asyncio.run(collect()), slept, answers


def test_it_waits_as_long_as_google_asks(monkeypatch):
    out, slept, _ = run(monkeypatch, busy("limit: 15. Please retry in 12.4s."), "Hello")
    assert isinstance(out[0], llm.Waiting) and out[1] == "Hello" and 12.4 < slept[0] < 14


@pytest.mark.parametrize("text", ["Please retry in 48.2s.", "GenerateRequestsPerDayPerProject. Please retry in 5s", "insufficient_quota"])
def test_it_does_not_wait_when_that_is_useless(monkeypatch, text):
    with pytest.raises(openai.RateLimitError):
        run(monkeypatch, busy(text), "Hello")


def test_waiting_has_an_end(monkeypatch):
    with pytest.raises(openai.RateLimitError):
        run(monkeypatch, busy("retry in 15s"), busy("retry in 15s"), "Hello")


def test_the_customer_sees_that_we_wait(client, new_user, monkeypatch):
    async def slow(_i, _m, _t, _usage, reply, must_answer=False):
        yield llm.Waiting(12.4)
        reply.text = "Hello!"
        yield "Hello!"

    monkeypatch.setattr(llm, "stream", slow)
    text = client.post("/api/chat", json={"message": "hi"}, headers=new_user().headers).text
    assert '"type": "waiting", "seconds": 12' in text and "Hello!" in text


def test_a_reply_that_is_only_the_question(client, genie, new_user):  # noqa: F811
    user = new_user()
    turn = genie(user, "a dosa, you choose", *ADD, "Shall I place the order?")
    assert "preview" in turn.types and turn.text.strip().startswith("Say **yes**")
    genie(user, "is it spicy?", "It is 3 of 5.")  # the saved chat is still readable for the AI
    genie(user, "confirm my order")
    assert len(orders(client, user)) == 1
