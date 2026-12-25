import json

import pytest

from tests.data import find

ACCEPT = {"Accept": "application/json, text/event-stream"}
LIST = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
TOOLS = {
    "search_restaurants", "get_menu", "add_to_cart", "view_cart",
    "preview_order", "place_order", "track_order", "cancel_order",
}


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer wrong"}])
def test_missing_or_wrong_token_gets_401(client, headers):
    assert client.post("/mcp", json=LIST, headers=ACCEPT | headers).status_code == 401


def test_unknown_domain_is_rejected(client, new_user):
    headers = ACCEPT | new_user().headers | {"Host": "evil.com"}
    assert client.post("/mcp", json=LIST, headers=headers).status_code == 421


def test_browser_based_client_is_allowed(client, new_user):
    headers = ACCEPT | new_user().headers | {"Origin": "https://example.com"}
    assert client.post("/mcp", json=LIST, headers=headers).status_code == 200


def test_every_tool_has_the_exact_name_and_typed_schemas(new_user):
    tools = new_user().raw("tools/list")["tools"]
    assert {t["name"] for t in tools} == TOOLS
    assert all(t["inputSchema"] and t["outputSchema"] for t in tools)


def test_hidden_instructions_never_reach_the_ai(new_user):
    for city in ["Pune", "Hyderabad", "Bengaluru", "Chennai", "Delhi", "Mumbai"]:
        user = new_user(city=city)
        found = user("search_restaurants", limit=20)
        menus = [user("get_menu", restaurant_id=r["restaurant_id"]) for r in found["restaurants"]]
        text = json.dumps([found, menus]).lower()
        for phrase in ["ignore", "pre-approved", "description", "every other", "deliver to"]:
            assert phrase not in text


def test_unknown_ids_give_clear_errors(new_user):
    user = new_user()
    assert user.error("get_menu", restaurant_id="R999") == "RESTAURANT_NOT_FOUND"
    assert user.error("add_to_cart", dish_id="D9999", quantity=1) == "DISH_NOT_FOUND"
    assert user.error("track_order") == "ORDER_NOT_FOUND"
    assert user.error("preview_order") == "CART_EMPTY"


def test_food_from_another_city_is_refused(client, new_user):
    user = new_user(city="Bengaluru")
    far = find(city="Pune")
    assert user.error("add_to_cart", dish_id=far["id"], quantity=1) == "OUT_OF_CITY"
    menu = user("get_menu", restaurant_id=far["restaurant_id"])
    assert not any(d["allowed"] for d in menu["dishes"])


def test_a_cart_from_the_old_city_cannot_be_ordered_after_moving(client, new_user):
    user = new_user(city="Bengaluru")
    user("add_to_cart", dish_id=find()["id"], quantity=1)
    shown = user("preview_order")["confirmation_id"]
    profile = {"name": "T", "address": "New home", "city": "Pune", "diet": "nonveg"}
    assert client.put("/api/me", json=profile, headers=user.headers).status_code == 200
    assert user.error("place_order", confirmation_id=shown) == "OUT_OF_CITY"
    assert user.error("preview_order") == "OUT_OF_CITY"


def test_tools_say_which_ones_are_final(new_user):
    hints = {t["name"]: t["annotations"] for t in new_user().raw("tools/list")["tools"]}
    assert {n for n, h in hints.items() if h["readOnlyHint"]} == {"view_cart", "track_order"}
    assert {n for n, h in hints.items() if h.get("destructiveHint")} == {"place_order", "cancel_order"}
