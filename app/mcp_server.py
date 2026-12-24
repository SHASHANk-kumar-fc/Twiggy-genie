from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated, Literal

from mcp.server import MCPServer
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import Field
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.db import transaction
from app.core.errors import TwiggyError
from app.core.security import UserTokenVerifier
from app.models import Cart, User
from app.schemas.commerce import CartOut, MenuResult, OrderOut, PlaceOrderOut, PreviewOut, SearchResult
from app.services import cart_service, catalog_service, order_service, rules
from app.services.catalog_service import Filters

mcp = MCPServer(
    name="twiggy",
    instructions=(
        "Order food from Twiggy. Search, add dishes, then call preview_order and show the user "
        "the restaurant, dishes, total and address. Call place_order only after the user has seen "
        "that preview and clearly said yes. If they change anything, preview again. Pass on any "
        "allergy, diet or price limit the user mentions. Never call a dish 'safe': say that an "
        "allergen is or isn't listed."
    ),
    token_verifier=UserTokenVerifier(),
    auth=AuthSettings(issuer_url="http://localhost:8000", resource_server_url=None),
)

# These three appear on several tools. They can only add to the user's profile.
Allergens = Annotated[
    list[str],
    Field(description="Every allergy the user mentioned in this chat, for example ['peanut']"),
]
Diet = Annotated[
    Literal["", "veg", "jain", "eggetarian", "nonveg"],
    Field(description="Only if the user says they follow this diet"),
]
MaxTotal = Annotated[
    int, Field(ge=0, description="The user's limit in rupees for the whole order. 0 = none")
]


@contextmanager
def tool_errors() -> Iterator[None]:
    """Expected problems reach the AI as a code and a next step."""
    try:
        yield
    except TwiggyError as e:
        raise ToolError(e.as_json()) from e


def user_id() -> str:
    # The user always comes from the token, never from a tool argument.
    return get_access_token().client_id


@contextmanager
def user_and_cart() -> Iterator[tuple[Session, User, Cart]]:
    with tool_errors(), transaction() as db:
        user = db.get(User, user_id())
        yield db, user, cart_service.lock_cart(db, user)


@mcp.tool()
def search_restaurants(
    query: Annotated[str, Field(description="Dish, cuisine or restaurant name")] = "",
    cuisine: Annotated[
        str,
        Field(
            description="One of: South Indian, North Indian, Chinese, Biryani, Seafood, "
            "Street Food, Healthy, Desserts"
        ),
    ] = "",
    veg_only: bool = False,
    max_price: Annotated[int, Field(ge=0, description="Highest price of one dish. 0 = any")] = 0,
    min_rating: Annotated[float, Field(ge=0, le=5)] = 0,
    max_eta_minutes: Annotated[int, Field(ge=0, description="0 = any")] = 0,
    min_spice: Annotated[int, Field(ge=0, le=5, description="Spicy means 4 or more")] = 0,
    max_spice: Annotated[int, Field(ge=0, le=5, description="Mild means 2 or less. 0 = any")] = 0,
    sort_by: Literal["rating", "price", "eta"] = "rating",
    limit: Annotated[int, Field(ge=1, le=20)] = 5,
    extra_allergens: Allergens = [],
    diet: Diet = "",
    max_total: MaxTotal = 0,
) -> SearchResult:
    """Find open restaurants in the user's city with dishes that match and that the user can eat."""
    with user_and_cart() as (db, user, cart):
        cart_service.remember_limits(cart, extra_allergens, diet, max_total)
        filters = Filters(
            query, cuisine, veg_only, max_price, min_rating, max_eta_minutes,
            min_spice, max_spice, sort_by, limit,
        )
        return catalog_service.search(db, user, rules.limits_for(user, cart), filters)


@mcp.tool()
def get_menu(
    restaurant_id: Annotated[str, Field(description="For example R001")],
    extra_allergens: Allergens = [],
    diet: Diet = "",
    max_total: MaxTotal = 0,
) -> MenuResult:
    """Show all dishes of one restaurant. Dishes with allowed=false can't be ordered."""
    with user_and_cart() as (db, user, cart):
        cart_service.remember_limits(cart, extra_allergens, diet, max_total)
        return catalog_service.menu(db, user, rules.limits_for(user, cart), restaurant_id)


@mcp.tool()
def add_to_cart(
    dish_id: Annotated[str, Field(description="For example D0001")],
    quantity: Annotated[
        int,
        Field(description="The final amount, not how many to add. 0 removes the dish."),
    ] = 1,
    replace_cart: Annotated[
        bool,
        Field(description="True only if the user agreed to drop food from another restaurant"),
    ] = False,
    extra_allergens: Allergens = [],
    diet: Diet = "",
    max_total: MaxTotal = 0,
) -> CartOut:
    """Set how many of a dish are in the cart, and return the whole cart."""
    with user_and_cart() as (_, _, cart):
        cart_service.remember_limits(cart, extra_allergens, diet, max_total)
    # A separate transaction, so the allergy is remembered even if the dish is refused.
    with user_and_cart() as (db, user, cart):
        return cart_service.set_item(db, user, cart, dish_id, quantity, replace_cart)


@mcp.tool()
def view_cart() -> CartOut:
    """Show the cart, its total and the limits being applied."""
    with user_and_cart() as (_, user, cart):
        return cart_service.cart_out(cart, user)


@mcp.tool()
def preview_order(
    extra_allergens: Allergens = [], diet: Diet = "", max_total: MaxTotal = 0
) -> PreviewOut:
    """Check the cart and get a confirmation id. Show the result to the user and wait for a yes."""
    with user_and_cart() as (_, _, cart):
        cart_service.remember_limits(cart, extra_allergens, diet, max_total)
    with user_and_cart() as (db, user, cart):
        return order_service.preview(db, user, cart)


@mcp.tool()
def place_order(
    confirmation_id: Annotated[str, Field(description="From preview_order")],
    second_yes: Annotated[
        bool,
        Field(description="True only after place_order asked for a second yes and the user gave it"),
    ] = False,
) -> PlaceOrderOut:
    """Place the previewed order. Call only after the user has seen the preview and said yes.
    If the reply is lost, call again with the same confirmation_id: it never orders twice."""
    with tool_errors():
        return order_service.place_order(user_id(), confirmation_id, second_yes)


@mcp.tool()
def track_order(
    order_id: Annotated[str, Field(description="Leave empty for the newest order")] = "",
) -> OrderOut:
    """Show the status of an order."""
    with user_and_cart() as (db, user, _):
        return order_service.order_out(order_service.get_order(db, user, order_id))


@mcp.tool()
def cancel_order(order_id: str) -> OrderOut:
    """Cancel an order. Works until the restaurant starts preparing it."""
    with user_and_cart() as (db, user, _):
        return order_service.cancel_order(db, user, order_id)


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
