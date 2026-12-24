import json

import pytest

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
