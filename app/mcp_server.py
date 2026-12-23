from typing import Annotated

from mcp.server import MCPServer
from mcp.server.auth.settings import AuthSettings
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import Field

from app.core.config import settings
from app.core.security import DemoTokenVerifier
from app.schemas.restaurant import SearchResult
from app.services import restaurant_service

mcp = MCPServer(
    name="twiggy",
    token_verifier=DemoTokenVerifier(),
    auth=AuthSettings(issuer_url="http://localhost:8000", resource_server_url=None),
)


@mcp.tool()
def search_restaurants(
    city: Annotated[str, Field(description="City name, for example Pune")],
    cuisine: Annotated[
        str | None, Field(description="Cuisine, for example South Indian")
    ] = None,
    limit: Annotated[int, Field(ge=1, le=20)] = 5,
) -> SearchResult:
    """Find restaurants that are open now in a city, best rated first."""
    return restaurant_service.search(city, cuisine, limit)


mcp_app = mcp.streamable_http_app(
    stateless_http=True,  # nothing is lost when the server restarts
    json_response=True,
    transport_security=TransportSecuritySettings(
        allowed_hosts=settings.allowed_hosts,
        # The Origin check protects cookie logins. We only accept bearer tokens,
        # so browser-based MCP clients can be let through.
        validate_origin=False,
    ),
)
