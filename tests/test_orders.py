from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from sqlalchemy import func, select, update

from app.core.db import transaction
from app.models import Order, Preview, now
from app.services import order_service
from tests.data import find


def shift(model, row_id, **changes):
    """Changes a saved time, so tests don't have to wait."""
    with transaction() as db:
        db.execute(update(model).where(model.id == row_id).values(**changes))


def preview(user, dish_id="D0001", quantity=1):
    user("add_to_cart", dish_id=dish_id, quantity=quantity)
    return user("preview_order")["confirmation_id"]


def test_order_needs_a_real_confirmation(new_user):
    user, stranger = new_user(), new_user()
    for bad in ["", "made-up", preview(stranger)]:
        assert user.error("place_order", confirmation_id=bad) == "CONFIRMATION_INVALID"


def test_order_and_retry_make_one_order(new_user):
    user = new_user()
    cid = preview(user)
    first = user("place_order", confirmation_id=cid)
    assert first["result"] == "placed" and first["order"]["status"] == "PLACED"
    assert user("view_cart")["items"] == []
    # Even after the confirmation has expired, a retry returns the same order.
    shift(Preview, cid, expires_at=now() - timedelta(minutes=1))
    again = user("place_order", confirmation_id=cid)
    assert again["result"] == "already_placed"
    assert again["order"]["order_id"] == first["order"]["order_id"]


def test_two_calls_at_the_same_moment_make_one_order(client, new_user):
    """Test 75."""
    for _ in range(5):
        user = new_user()
        cid = preview(user)
        with ThreadPoolExecutor(8) as pool:
            calls = [pool.submit(user, "place_order", confirmation_id=cid) for _ in range(8)]
            replies = [c.result() for c in calls]
        assert len({r["order"]["order_id"] for r in replies}) == 1
        assert sorted(r["result"] for r in replies).count("placed") == 1
        with transaction() as db:
            count = select(func.count()).select_from(Order).where(Order.confirmation_id == cid)
            assert db.scalar(count) == 1


def test_expired_confirmation_is_refused(new_user):
    user = new_user()
    cid = preview(user)
    shift(Preview, cid, expires_at=now() - timedelta(seconds=1))
    assert user.error("place_order", confirmation_id=cid) == "CONFIRMATION_EXPIRED"
    assert user("preview_order")["confirmation_id"] != cid


def test_changed_cart_needs_a_new_confirmation(new_user):
    user = new_user()
    cid = preview(user)
    assert user("preview_order")["confirmation_id"] == cid  # unchanged cart, same id
    user("add_to_cart", dish_id="D0001", quantity=2)
    assert user.error("place_order", confirmation_id=cid) == "CART_CHANGED"
    assert user("preview_order")["confirmation_id"] != cid


def test_changed_address_needs_a_new_confirmation(client, new_user):
    user = new_user()
    cid = preview(user)
    profile = {"name": "T", "address": "Somewhere else", "city": "Bengaluru", "diet": "nonveg"}
    assert client.put("/api/me", json=profile, headers=user.headers).status_code == 200
    assert user.error("place_order", confirmation_id=cid) == "CART_CHANGED"


def test_allergy_after_the_preview_stops_the_order(new_user):
    """Test 76."""
    user = new_user()
    cid = preview(user, find(has="dairy")["id"])
    user("search_restaurants", extra_allergens=["dairy"])
    assert user.error("place_order", confirmation_id=cid) == "DISH_BLOCKED"
    assert user.error("preview_order") == "DISH_BLOCKED"


def test_lower_limit_after_the_preview_stops_the_order(new_user):
    user = new_user()
    cid = preview(user)
    assert user.error("preview_order", max_total=100) == "OVER_LIMIT"
    assert user.error("place_order", confirmation_id=cid) == "OVER_LIMIT"


def test_large_order_needs_a_second_yes(new_user):
    user = new_user()
    cid = preview(user, quantity=6)  # 6 x 343 = 2058
    # Claiming a second yes before we have asked does not work.
    asked = user("place_order", confirmation_id=cid, second_yes=True)
    assert asked["result"] == "needs_second_yes" and asked["order"] is None
    assert user("preview_order")["confirmation_id"] == cid
    assert user("place_order", confirmation_id=cid)["result"] == "needs_second_yes"
    assert user("place_order", confirmation_id=cid, second_yes=True)["result"] == "placed"


def test_over_the_usual_budget_is_a_warning_not_a_second_yes(new_user):
    """The brief asks for a second yes only above ₹2,000."""
    user = new_user(budget=300)
    cid = preview(user)
    shown = user("preview_order")
    assert "usual budget" in shown["warnings"][0] and shown["needs_second_yes"] == []
    assert user("place_order", confirmation_id=cid)["result"] == "placed"


def test_exactly_2000_does_not_ask_again(new_user, monkeypatch):
    monkeypatch.setattr(order_service, "ASK_AGAIN_ABOVE", 343)
    user = new_user()
    assert user("place_order", confirmation_id=preview(user))["result"] == "placed"


def test_status_moves_forward_with_time(new_user):
    user = new_user()
    order_id = user("place_order", confirmation_id=preview(user))["order"]["order_id"]
    seen = []
    for seconds in [0, 50, 130, 250, 400]:
        shift(Order, order_id, placed_at=now() - timedelta(seconds=seconds))
        seen.append(user("track_order")["status"])
    assert seen == ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]


def test_cancelling(new_user):
    user = new_user()
    order_id = user("place_order", confirmation_id=preview(user))["order"]["order_id"]
    assert new_user().error("cancel_order", order_id=order_id) == "ORDER_NOT_FOUND"
    assert user("cancel_order", order_id=order_id)["status"] == "CANCELLED"
    assert user("cancel_order", order_id=order_id)["status"] == "CANCELLED"


def test_cancelling_charges_the_full_amount(new_user):
    user = new_user()
    order = user("place_order", confirmation_id=preview(user))["order"]
    assert order["can_cancel"] and order["cancel_fee_charged"] == 0
    done = user("cancel_order", order_id=order["order_id"])
    assert done["cancel_fee_charged"] == order["total"] and not done["can_cancel"]


def test_no_cancelling_once_out_for_delivery(new_user):
    user = new_user()
    order_id = user("place_order", confirmation_id=preview(user))["order"]["order_id"]
    shift(Order, order_id, placed_at=now() - timedelta(seconds=250))
    assert user.error("cancel_order", order_id=order_id) == "TOO_LATE_TO_CANCEL"


def test_only_allergies_stay_after_ordering(new_user):
    user = new_user()
    user("search_restaurants", max_total=400, extra_allergens=["peanut"])
    user("place_order", confirmation_id=preview(user))
    cart = user("view_cart")
    assert cart["max_total"] is None and cart["extra_allergens"] == ["peanut"]
