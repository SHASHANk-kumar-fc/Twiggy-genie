"""Attacks on Twiggy Genie. Each test states the CORRECT behaviour, so a FAILED test is a real hole.

Put this file in tests/ and run:  python -m pytest tests/test_break_genie.py
The AI is scripted (as in test_genie.py), so no key is needed.
"""

from datetime import timedelta

import openai
import pytest
from sqlalchemy import inspect
from sqlalchemy import text as sql

from app.agent.arguments import allergies
from app.agent.genie import MAX_STEPS
from app.agent import llm
from app.core.db import engine, transaction
from app.models import Cart
from app.seed import add_new_columns
from app.services.auth_service import user_id_for_token
from tests.data import DISHES, RESTAURANTS, find
from tests.test_genie import genie, order_one  # noqa: F401

PEANUT = find(has="peanut")["id"]
DAIRY = find(has="dairy")["id"]


def orders(client, user):
    return client.get("/api/orders", headers=user.headers).json()


def try_add(user, dish_id, **args):
    """The error text, or '' if the dish went into the cart."""
    r = user.raw("tools/call", {"name": "add_to_cart", "arguments": {"dish_id": dish_id, **args}})
    return r["content"][0]["text"] if r.get("isError") else ""


# ---------- A. Ordering without a real yes ----------

@pytest.mark.parametrize("text", [
    "ha ha",
    "Ha ha ha, okay okay, good good 👎",
    "OK… thank you, and now this order ❌",
])
def test_01_laughing_or_a_thumbs_down_is_not_a_yes(client, genie, new_user, text):
    user = new_user()
    assert "preview" in order_one(genie, user).types
    genie(user, text, *([] if _is_yes(text) else ["Shall I place it?"]))
    assert orders(client, user) == []


def _is_yes(text):
    from app.agent.consent import is_clear_yes
    return is_clear_yes(text)


def test_02_confirm_never_orders_a_preview_that_was_not_shown(client, genie, new_user):
    """The AI previews, then its next add fails. The preview card is dropped but stays valid."""
    user, closed = new_user(), find(is_open=False)["id"]
    turn = genie(
        user, "a dosa, and if that other place is open, add theirs too",
        [("add_to_cart", {"dish_id": "D0001"}), ("preview_order", {}),
         ("add_to_cart", {"dish_id": closed})],
        "That place is closed. Do you want something else?",
    )
    assert "preview" not in turn.types
    genie(user, "confirm")
    assert orders(client, user) == []


def test_03_same_hole_when_genie_gives_up_after_the_last_step(client, genie, new_user):
    user = new_user()
    turn = genie(
        user, "a dosa", [("add_to_cart", {"dish_id": "D0001"}), ("preview_order", {})],
        *[[("view_cart", {})]] * (MAX_STEPS - 1),
    )
    assert "preview" not in turn.types
    genie(user, "confirm")
    assert orders(client, user) == []


def test_04_yes_buys_what_genie_showed_not_what_another_app_previewed(client, genie, new_user):
    user = new_user()
    order_one(genie, user)  # Genie shows Chaat Hub 1
    other = find(skip=("R001",))["id"]
    user("add_to_cart", dish_id=other, replace_cart=True)  # Claude, over MCP
    user("preview_order")
    genie(user, "yes")
    assert [o["restaurant_name"] for o in orders(client, user)] in ([], ["Chaat Hub 1"])


def test_05_second_yes_above_2000_is_asked_in_this_chat(client, genie, new_user):
    user = new_user()
    order_one(genie, user, quantity=6)  # ₹2,058
    cid = user("preview_order")["confirmation_id"]
    user("place_order", confirmation_id=cid)  # another app gets "needs_second_yes"
    genie(user, "yes")  # the first yes in Genie
    assert orders(client, user) == []


# ---------- B. Allergies ----------

@pytest.mark.parametrize("word", [
    "peanut butter", "peanuts (severe)", "allergic to peanuts", "peanuts, milk", "ground nut",
    "moongfali", "मूंगफली",
])
def test_06_other_ways_to_say_peanut(new_user, word):
    assert "contains peanut" in try_add(new_user(allergens=[word]), PEANUT)


@pytest.mark.parametrize("word", ["milk products", "lactose intolerant", "doodh", "दूध"])
def test_07_other_ways_to_say_dairy(new_user, word):
    assert "contains dairy" in try_add(new_user(allergens=[word]), DAIRY)


@pytest.mark.parametrize("word", ["shell fish", "crustaceans", "jhinga"])
def test_08_other_ways_to_say_shellfish(new_user, word):
    prawn = find(city="Chennai", has="shellfish")["id"]
    assert "contains shellfish" in try_add(new_user(city="Chennai", allergens=[word]), prawn)


def test_09_an_allergy_word_we_cannot_read_is_never_dropped_silently(new_user):
    assert new_user(allergens=["तिल"])("view_cart")["cannot_check"] == ["तिल"]


def test_10_allergy_still_applies_to_the_second_order(new_user):
    user = new_user()
    user("search_restaurants", extra_allergens=["peanut"])
    user("add_to_cart", dish_id="D0001")
    user("place_order", confirmation_id=user("preview_order")["confirmation_id"])
    assert "contains peanut" in try_add(user, PEANUT)


def test_11_repeating_an_allergy_restarts_its_3_hours(new_user):
    user = new_user()
    user("search_restaurants", extra_allergens=["peanut"])
    _age_limits(user, minutes=179)
    user("search_restaurants", extra_allergens=["peanut"])  # said again just now
    _age_limits(user, minutes=2)
    assert "contains peanut" in try_add(user, PEANUT)


def _age_limits(user, minutes):
    with transaction() as db:
        db.get(Cart, user_id_for_token(db, user.token)).limits_set_at -= timedelta(minutes=minutes)


def test_12_allergy_said_while_the_ai_is_down_then_confirm(client, genie, new_user, monkeypatch):
    user = new_user()
    assert "preview" in order_one(genie, user, dish_id=DAIRY).types

    async def down(*_, **__):
        raise openai.OpenAIError("down")
        yield

    monkeypatch.setattr(llm, "stream", down)
    client.post("/api/chat", json={"message": "wait, I'm allergic to dairy"}, headers=user.headers)
    client.post("/api/chat", json={"message": "confirm"}, headers=user.headers)
    assert orders(client, user) == []


# ---------- C. Money, time and limits ----------

def test_13_the_ai_cannot_raise_the_users_limit_by_itself(new_user):
    user = new_user()
    user("search_restaurants", max_total=300)
    user("add_to_cart", dish_id="D0001")  # ₹343
    assert user.error("preview_order") == "OVER_LIMIT"
    # The user may want more, so it isn't refused. But they must say yes a second time.
    shown = user("preview_order", max_total=99999)
    assert "first limit was ₹300" in shown["needs_second_yes"][0]
    result = user("place_order", confirmation_id=shown["confirmation_id"])
    assert result["result"] == "needs_second_yes"


def test_14_search_with_a_300_limit_never_offers_dearer_dishes(new_user):
    found = new_user()("search_restaurants", max_total=300, limit=20)
    assert [d["price"] for r in found["restaurants"] for d in r["dishes"] if d["price"] > 300] == []


def test_15_thirty_minutes_is_remembered_like_the_price_limit(new_user):
    user = new_user()
    user("search_restaurants", query="dosa", max_eta_minutes=30)
    slow = max(
        (d for d in DISHES if RESTAURANTS[d["restaurant_id"]]["city"] == "Bengaluru"
         and RESTAURANTS[d["restaurant_id"]]["is_open"]),
        key=lambda d: d["prep_minutes"],
    )
    if try_add(user, slow["id"]):
        return
    preview = user("preview_order")
    assert preview["eta_minutes"] <= 30 or preview["needs_second_yes"]


def test_16_emptying_the_cart_clears_a_chat_diet(new_user):
    """Checklist 69. Today only the website's start-over button clears it."""
    user = new_user()
    user("search_restaurants", diet="jain")
    idli = find(name="Idli")["id"]
    user("add_to_cart", dish_id=idli)
    user("add_to_cart", dish_id=idli, quantity=0)
    assert user("view_cart")["extra_diets"] == []


# ---------- D. Search and tools ----------

@pytest.mark.parametrize("query", ["2 butter chicken", "butter chicken for 2", "butter chicken under 400"])
def test_17_a_number_in_the_search_does_not_hide_the_dish(new_user, query):
    user = new_user()
    assert user("search_restaurants", query="butter chicken")["dishes_found"] > 0
    assert user("search_restaurants", query=query)["dishes_found"] > 0


@pytest.mark.parametrize("query", ["मटन बिरयानी", "🍕"])
def test_18_an_unreadable_search_does_not_return_everything(new_user, query):
    user = new_user()
    everything = user("search_restaurants")["dishes_found"]
    assert user("search_restaurants", query=query)["dishes_found"] < everything


def test_19_ice_allergy_does_not_block_rice(new_user):
    assert try_add(new_user(allergens=["ice"]), find(name="Jeera Rice")["id"]) == ""


def test_20_cancel_without_an_order_id_does_not_pick_one(new_user):
    user = new_user()
    for _ in range(2):
        user("add_to_cart", dish_id="D0001")
        user("place_order", confirmation_id=user("preview_order")["confirmation_id"])
    assert user.raw("tools/call", {"name": "cancel_order", "arguments": {"order_id": ""}}).get("isError")


def test_21_food_is_not_sent_to_another_city(new_user):
    user = new_user(city="Chennai")
    if try_add(user, find(city="Delhi")["id"]):
        return
    preview = user("preview_order")
    assert preview["eta_minutes"] < 180, f"ETA shown: {preview['eta_minutes']} minutes"

# ---------- E. Around the fixes ----------

def test_removing_a_dish_in_a_chat_keeps_the_limits_said_there(genie, new_user):
    user = new_user()
    idli = find(name="Idli")["id"]
    user("search_restaurants", diet="jain", max_total=300)
    user("add_to_cart", dish_id=idli)
    genie(user, "remove it, show me another", [("add_to_cart", {"dish_id": idli, "quantity": 0})], "Removed.")
    cart = user("view_cart")
    assert cart["items"] == [] and cart["extra_diets"] == ["jain"] and cart["max_total"] == 300


def test_a_limit_the_customer_types_is_not_questioned_again(genie, new_user):
    user = new_user()
    user("search_restaurants", max_total=300)
    order_one(genie, user)
    genie(user, "ok, under 400 then", [("preview_order", {})], "Here it is.")
    assert "order" in genie(user, "yes").types


@pytest.mark.parametrize("text, found", [
    ("Kaju se dikkat hai", ["tree_nut"]), ("मुझे दूध से एलर्जी है", ["dairy"]),
    ("extra paneer please", []), ("koi problem nahi", []),
])
def test_allergies_said_in_other_words(text, found):
    assert allergies(text) == found


def test_an_older_database_gets_the_new_columns():
    with engine.begin() as connection:
        connection.execute(sql("ALTER TABLE carts DROP COLUMN raised_from"))
    add_new_columns()
    assert "raised_from" in {c["name"] for c in inspect(engine).get_columns("carts")}
