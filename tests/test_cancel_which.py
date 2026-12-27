"""Two orders on their way, and the customer asks about the older one."""

from datetime import timedelta

import pytest
from sqlalchemy import update

from app.agent.consent import place_to_cancel
from app.core.db import transaction
from app.models import Order, now
from tests.data import DISHES, RESTAURANTS
from tests.test_genie import genie  # noqa: F401

PLACES = {"Sweet Co 111", "Spice Kitchen 15", "Dosa Hub 1"}


@pytest.mark.parametrize(("text", "place"), [
    ("can i cancel my order from sweet co 1111", "Sweet Co 111"), ("cancel the order from Spice Kitchen", "Spice Kitchen 15"), ("sweet co 111 ka order cancel karo", "Sweet Co 111"),
    ("cancel my order", None), ("don't cancel my sweet co order", None), ("what if I cancel my order from sweet co", None), ("cancel sweet co and spice kitchen", None),
    ("cancel the sweet dish", None), ("is the sweet co order here", None), ("cancel my sweet co order and get a pizza", None), ("cancel my order from Urban Co", None),
])
def test_which_order(text, place):
    assert place_to_cancel(text, PLACES) == place


def test_same_words_need_the_number():
    two = {"Dosa Hub 1", "Dosa Hub 7"}
    assert place_to_cancel("cancel my order from dosa hub", two) is None and place_to_cancel("cancel my order from dosa hub 7", two) == "Dosa Hub 7"


@pytest.fixture
def two(new_user):
    """An older order that is out for delivery, and a new one."""
    user, made = new_user(city="Bengaluru"), []
    open_here = [r for r in RESTAURANTS.values() if r["city"] == "Bengaluru" and r["is_open"]][:2]
    for place in open_here:
        user("add_to_cart", dish_id=next(d["id"] for d in DISHES if d["restaurant_id"] == place["id"]))
        made.append(user("place_order", confirmation_id=user("preview_order")["confirmation_id"])["order"])
    with transaction() as db:
        db.execute(update(Order).where(Order.id == made[0]["order_id"]).values(placed_at=now() - timedelta(seconds=280)))
    return user, *made


def test_the_older_order_is_found_and_the_reason_is_true(genie, two):  # noqa: F811
    user, old, new = two
    text = genie(user, f"can i cancel my order from {old['restaurant_name']}1").text  # no script: the AI isn't asked
    assert old["restaurant_name"] in text and "already out for delivery" in text and "can't be cancelled" in text
    assert "order" not in genie(user, "yes", "Yes to what?").types
    assert user("track_order", order_id=new["order_id"])["status"] == "PLACED"


def test_the_named_order_is_cancelled_after_a_yes(genie, two):  # noqa: F811
    user, old, new = two
    assert f"Cancel your order from {new['restaurant_name']}" in genie(user, f"cancel my order from {new['restaurant_name']}").text
    assert user("track_order", order_id=new["order_id"])["status"] == "PLACED"
    genie(user, "yes")
    assert user("track_order", order_id=new["order_id"])["status"] == "CANCELLED"
    assert user("track_order", order_id=old["order_id"])["status"] == "OUT_FOR_DELIVERY"
    assert "already cancelled" in genie(user, f"cancel my order from {new['restaurant_name']}").text


def test_the_ai_and_other_apps_know_both(genie, two):  # noqa: F811
    user, old, new = two
    genie(user, "where are my orders", "Let me see.")
    facts = str(genie.requests[-1].messages)
    assert old["order_id"] in facts and new["order_id"] in facts
    others = user("track_order")["other_active_orders"]
    assert len(others) == 1 and old["order_id"] in others[0] and "OUT_FOR_DELIVERY" in others[0]
