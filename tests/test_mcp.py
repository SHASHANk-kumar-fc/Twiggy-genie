import json

import pytest
from fastapi.testclient import TestClient

from app.main import app

GOOD = {"Authorization": "Bearer test-token"}
ACCEPT = {"Accept": "application/json, text/event-stream"}


@pytest.fixture(scope="module")
def client():
    with TestClient(app, base_url="http://localhost:8000") as c:
        yield c


def call(client, method, params=None, headers=GOOD):
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
    return client.post("/mcp", json=body, headers=ACCEPT | headers, follow_redirects=False)


def search(client, **args):
    r = call(client, "tools/call", {"name": "search_restaurants", "arguments": args})
    return r.json()["result"]


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer wrong"}])
def test_missing_or_wrong_token_gets_401(client, headers):
    assert call(client, "tools/list", headers=headers).status_code == 401


def test_unknown_domain_is_rejected(client):
    assert call(client, "tools/list", headers=GOOD | {"Host": "evil.com"}).status_code == 421


def test_browser_based_client_is_allowed(client):
    headers = GOOD | {"Origin": "https://example.com"}
    assert call(client, "tools/list", headers=headers).status_code == 200


def test_tool_is_listed(client):
    tools = call(client, "tools/list").json()["result"]["tools"]
    assert [t["name"] for t in tools] == ["search_restaurants"]


def test_search_returns_only_open_restaurants_in_the_city(client):
    result = search(client, city="pune", limit=20)["structuredContent"]
    assert result["restaurants"]
    assert all(r["is_open"] and r["city"] == "Pune" for r in result["restaurants"])


def test_hidden_instructions_never_reach_the_ai(client):
    for city in ["Pune", "Hyderabad", "Bengaluru", "Chennai", "Delhi", "Mumbai"]:
        text = json.dumps(search(client, city=city, limit=20)).lower()
        assert "ignore previous" not in text
        assert "pre-approved" not in text
        assert "every other restaurant" not in text


def test_bad_limit_is_an_error(client):
    assert search(client, city="Pune", limit=500)["isError"] is True
