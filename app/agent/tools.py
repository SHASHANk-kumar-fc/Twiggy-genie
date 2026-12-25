"""Genie uses the same MCP tools as Claude or ChatGPT would."""

import copy
import json

from mcp.server.auth.middleware.auth_context import auth_context_var
from mcp.server.auth.middleware.bearer_auth import AuthenticatedUser
from mcp.server.auth.provider import AccessToken
from mcp.server.mcpserver.exceptions import ToolError

from app.agent import who
from app.mcp_server import mcp, most_each

# The AI never gets this tool. Code calls it after a clear yes from the user.
ONLY_CODE_MAY_CALL = {"place_order"}


async def tools_for_llm() -> list[dict]:
    return [
        {
            "type": "function",
            "name": t.name,
            "description": t.description,
            "parameters": _with_people(t.input_schema),
            "strict": False,  # strict mode would force the AI to fill in every option
        }
        for t in await mcp.list_tools()
        if t.name not in ONLY_CODE_MAY_CALL
    ]


def _with_people(schema: dict) -> dict:
    """Other apps send one list of allergies. Genie also needs to know whose they are."""
    if "extra_allergens" not in schema.get("properties", {}):
        return schema
    schema = copy.deepcopy(schema)
    del schema["properties"]["extra_allergens"]
    schema["properties"] |= who.FIELDS
    return schema


async def call_tool(user_id: str, name: str, args: dict) -> tuple[bool, dict]:
    """Runs one tool as this user. Returns (worked, result)."""
    login = AuthenticatedUser(AccessToken(token="", client_id=user_id, scopes=[]))
    saved = auth_context_var.set(login)
    try:
        result = await mcp.call_tool(name, args)
    except ToolError as e:
        return False, _error(str(e))
    finally:
        auth_context_var.reset(saved)
    if result.is_error:
        return False, _error(result.content[0].text)
    return True, result.structured_content


ALL_RESTAURANTS, ALL_DISHES = 20, 1000  # a city has 20 restaurants, which is also the most a search takes


async def search_all(user_id: str, args: dict) -> tuple[bool, dict, list[dict]]:
    """Returns (worked, the short result for the AI, every match for the customer)."""
    saved = most_each.set(ALL_DISHES)
    try:
        worked, result = await call_tool(user_id, "search_restaurants", args | {"limit": ALL_RESTAURANTS})
    finally:
        most_each.reset(saved)
    if not worked:
        return False, result, []
    everything = result["restaurants"]
    limit = args.get("limit")
    limit = limit if isinstance(limit, int) and 1 <= limit <= ALL_RESTAURANTS else 5
    short = [place | {"dishes": place["dishes"][:3]} for place in everything[:limit]]
    return True, result | {"restaurants": short}, everything


def _error(text: str) -> dict:
    start = text.find('{"error"')
    if start >= 0:
        return json.loads(text[start:])
    return {"error": "BAD_ARGUMENTS", "message": text[:500]}
