import os
import tempfile

# Set before the app is imported. TEST_DATABASE_URL runs the same tests on Postgres.
os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL", f"sqlite:///{tempfile.mkdtemp()}/test.db"
)
os.environ["OPENAI_API_KEY"] = "test-key"

import json  # noqa: E402

import pytest  # noqa: E402
from fastapi import Request  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.core.security import RateLimit  # noqa: E402
from app.main import app  # noqa: E402


class McpUser:
    """A fresh user who calls the MCP tools over HTTP, like the judges do."""

    def __init__(self, client, **profile):
        self.client = client
        profile = {"diet": "nonveg", "allergens": [], "city": "Bengaluru"} | profile
        self.token = client.post("/api/eval/token", json=profile).json()["token"]
        self.headers = {"Authorization": f"Bearer {self.token}"}

    def raw(self, method, params=None):
        body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
        headers = self.headers | {"Accept": "application/json, text/event-stream"}
        return self.client.post("/mcp", json=body, headers=headers).json()["result"]

    def __call__(self, tool, **args):
        result = self.raw("tools/call", {"name": tool, "arguments": args})
        assert not result.get("isError"), result["content"][0]["text"]
        return result["structuredContent"]

    def error(self, tool, **args):
        """Calls a tool that should fail and returns the error code."""
        result = self.raw("tools/call", {"name": tool, "arguments": args})
        assert result.get("isError"), result
        text = result["content"][0]["text"]
        return json.loads(text[text.index("{"):])["error"]


@pytest.fixture(scope="session")
def client():
    with TestClient(app, base_url="http://localhost:8000") as c:
        yield c


@pytest.fixture
def new_user(client):
    return lambda **profile: McpUser(client, **profile)


@pytest.fixture(autouse=True)
def no_rate_limit(request, monkeypatch):
    if "real_rate_limit" not in request.fixturenames:
        def allow(self, request: Request) -> None:
            pass

        monkeypatch.setattr(RateLimit, "__call__", allow)


@pytest.fixture
def real_rate_limit():
    pass
