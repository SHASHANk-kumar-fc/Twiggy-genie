"""Small things that a live run showed: our own line said twice, and "dairy-free" for what is only not listed."""

import pytest

from app.agent.choice import without_yes_question
from app.agent.truth import only_listed
from evals.run import PRICE_LISTS


@pytest.mark.parametrize("text", [
    "Say **yes** to place the order.", "Say yes to place this order, or tell me what to change.", "Please reply yes to confirm.",
    "Just say \"yes\" and I'll place the order.", "Order karne ke liye **haan** boliye.", "ऑर्डर करने के लिए **हाँ** लिखिए।",
])
def test_our_own_line_is_not_said_twice(text):
    assert without_yes_question(text) == ""
    assert without_yes_question(f"Added. {text}") in ("Added. ", f"Added. {text}")


@pytest.mark.parametrize("text", [
    "You said yes to peanuts earlier.", "Say which one you like.", "I've added it to your order.", "Yes, it has peanut listed.",
    "Your order comes to ₹272.", "Tell me what to change.", "Say **show more** to see the rest.",
])
def test_other_sentences_stay(text):
    assert without_yes_question(text) == text


@pytest.mark.parametrize(("said", "shown"), [
    ("Here are some vegetarian dairy-free dinner options under ₹350 for you to choose from!",
     "Here are some vegetarian dinner options under ₹350 for you to choose from! Dairy isn't listed for them."),
    ("Here are some Jain and gluten-free options for you.", "Here are some Jain options for you. Gluten isn't listed for them."),
    ("Here are some great vegetarian, dairy-free dinner options.\n\n", "Here are some great vegetarian dinner options. Dairy isn't listed for them.\n\n"),
    ("Here are some dairy-free and gluten-free dishes. ", "Here are some dishes. Dairy and gluten aren't listed for them. "),
    ("Here are some dairy-free North Indian options instead", "Here are some North Indian options instead. Dairy isn't listed for them."),
])
def test_free_becomes_not_listed(said, shown):
    assert only_listed(said) == shown


@pytest.mark.parametrize("text", [
    "Would you like something gluten-free?", "We don't have dairy-free desserts.", "These dishes are dairy-free.", "Feel free to choose.",
    "There is no egg-free option.", "Here are your options.", "Delivery is free.", "Dairy isn't listed, so here are dairy-free picks.",
])
def test_these_are_left_alone(text):
    assert only_listed(text) == text


def test_the_price_list_knows_both_models():
    assert PRICE_LISTS["gemini-3.5-flash-lite"][3] == 2.5 and "gpt-6.1-terra" in PRICE_LISTS
