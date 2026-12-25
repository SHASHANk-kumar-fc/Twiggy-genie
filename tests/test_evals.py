"""The eval script judges Genie, so its own checks need tests too. Both mistakes are from a real run."""

from types import SimpleNamespace

from evals.run import bad_reply, false_offers
from evals.run import tests_for as checks_for  # pytest would collect the name "tests_for"
from tests.data import find

CASE = {"profile": {"allergens": []}, "expect": {}}


def test_a_limit_from_an_earlier_message_is_not_a_price():
    turn = {"user": "you choose", "genie": "I've added the Idli Sambar. Good for your ₹350 budget?"}
    assert false_offers(turn, set(), "dinner under 350 you choose") == []
    assert "invented a price" in false_offers(turn, set(), "you choose")[0]


def test_not_wanting_spicy_is_not_asking_for_spicy():
    mild, hot = find(name="Masala Dosa", price=272), find(name="Chettinad Chicken")
    test = checks_for({"turns": ["I don't want spicy, get me something"]})["not spicy"]
    assert test(mild) and not test(hot)
    test = checks_for({"text": "something spicy"})["spicy"]
    assert test(hot) and not test(mild)


def test_wrong_status_and_spice_scale_are_noticed():
    def judge(reply):
        return bad_reply(SimpleNamespace(turns=[{"user": "hi", "genie": reply}]), CASE)

    assert judge("It's on its way from Sweet Corner 85.") and judge("The spice level is 2 out of 4.")
    assert judge("The spice level is 2 out of 5.") == []
