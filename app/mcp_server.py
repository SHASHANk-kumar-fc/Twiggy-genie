from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Annotated, Literal

from mcp.server import MCPServer
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import Field
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.db import transaction
from app.core.errors import TwiggyError
from app.core.security import UserTokenVerifier
from app.models import Cart, User
from app.schemas.commerce import CartOut, MenuResult, OrderOut, PlaceOrderOut, PreviewOut, SearchResult, TrackedOrder
from app.schemas.text import Allergy, ShortText, Text
from app.services import cart_service, catalog_service, order_service, rules
from app.services.recommender import Wishes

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
    list[Allergy],
    Field(max_length=20, description="Every allergy the user mentioned in this chat, for example ['peanut']"),
]
Diet = Annotated[
    Literal["", "veg", "jain", "eggetarian", "nonveg"],
    Field(description="Only if the user says they follow this diet"),
]
MaxTotal = Annotated[
    int, Field(ge=0, le=1_000_000, description="The user's limit in rupees for the whole order. 0 = none")
]

# Lowest and highest spice level, 0 = any. Words, because the AI once mixed up two number fields.
SPICE = {"": (0, 0), "mild": (0, 2), "spicy": (4, 0)}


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


# How many dishes of each restaurant a search returns. An AI gets the best 3, to keep its answer short.
# Our website shows the customer everything that fits, so Genie's code asks for all of them.
most_each: ContextVar[int] = ContextVar("most_each", default=3)


def in_our_app() -> bool:
    return get_access_token().token == ""  # see `call_tool` in app/agent/tools.py


@contextmanager
def user_and_cart() -> Iterator[tuple[Session, User, Cart]]:
    with tool_errors(), transaction() as db:
        user = db.get(User, user_id())
        yield db, user, cart_service.lock_cart(db, user)


# Search and menu count as a change, because they remember a limit or an allergy said in the chat.
# Hints for the assistant's own screens, for example which calls to ask the user about.
# They protect nothing: the real checks are in the services.
READS = ToolAnnotations(read_only_hint=True, open_world_hint=False)
CHANGES = ToolAnnotations(
    read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=False
)
IS_FINAL = ToolAnnotations(
    read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=False
)


@mcp.tool(annotations=CHANGES)
def search_restaurants(
    query: Annotated[Text, Field(max_length=300, description="Only a dish or ingredient, in English letters: dosa, paneer. Everything "
          "else the user said goes in its own field")] = "",
    cuisine: Annotated[
        ShortText,
        Field(
            description="One of: South Indian, North Indian, Chinese, Biryani, Seafood, "
            "Street Food, Healthy, Desserts"
        ),
    ] = "",
    restaurant_name: Annotated[
        ShortText, Field(description="Only if the user names a restaurant: 'from Sweet Corner 85'")
    ] = "",
    dish_names: Annotated[
        list[ShortText], Field(max_length=20, description="Dishes you chose from dishes_here in an earlier result")
    ] = [],
    food_type: Annotated[
        Literal["", "meal", "breakfast", "snack", "dessert", "light"],
        Field(description="meal = lunch or dinner, dessert = anything sweet"),
    ] = "",
    veg_only: bool = False,
    max_price: Annotated[int, Field(
        ge=0, le=1_000_000, description="Only for a price of each dish: 'under 200 each'. For 'under 300' use max_total"
    )] = 0,
    min_price: Annotated[int, Field(ge=0, le=1_000_000, description="Lowest price of one dish. 0 = any")] = 0,
    price_level: Annotated[
        Literal["", "cheap", "expensive"],
        Field(description="Only if the user says cheap or expensive without giving a price"),
    ] = "",
    min_rating: Annotated[float, Field(ge=0, le=5, description="Of the dish. 0 = any")] = 0,
    min_restaurant_rating: Annotated[
        float, Field(ge=0, le=5, description="Of the restaurant. 0 = any")
    ] = 0,
    max_eta_minutes: Annotated[int, Field(ge=0, le=100_000, description="0 = any")] = 0,
    spice: Annotated[
        Literal["", "mild", "spicy"],
        Field(description="spicy = hot, fiery, teekha. mild = not spicy, less spicy"),
    ] = "",
    sort_by: Annotated[
        Literal["best", "rating", "restaurant_rating", "price", "eta"],
        Field(description="best = dish and restaurant rating plus what the user likes"),
    ] = "best",
    limit: Annotated[int, Field(ge=1, le=20)] = 5,
    extra_allergens: Allergens = [],
    diet: Diet = "",
    max_total: MaxTotal = 0,
) -> SearchResult:
    """Find open restaurants in the user's city with dishes that match and that the user can eat."""
    with user_and_cart() as (db, user, cart):
        cart_service.remember_limits(cart, extra_allergens, diet, max_total, max_eta_minutes)
        wishes = Wishes(
            veg_only, max_price, min_price, price_level, min_rating, min_restaurant_rating,
            max_eta_minutes, *SPICE[spice], sort_by,
        )
        limits = rules.limits_for(user, cart)
        return catalog_service.search(db, user, limits, query, cuisine, wishes, limit, restaurant_name, food_type, dish_names, most_each.get())


@mcp.tool(annotations=CHANGES)
def get_menu(
    restaurant_id: Annotated[ShortText, Field(description="For example R001")],
    extra_allergens: Allergens = [],
    diet: Diet = "",
    max_total: MaxTotal = 0,
) -> MenuResult:
    """Show all dishes of one restaurant. Dishes with allowed=false can't be ordered."""
    with user_and_cart() as (db, user, cart):
        cart_service.remember_limits(cart, extra_allergens, diet, max_total)
        return catalog_service.menu(db, user, rules.limits_for(user, cart), restaurant_id)


@mcp.tool(annotations=CHANGES)
def add_to_cart(
    dish_id: Annotated[ShortText, Field(description="For example D0001")],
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
        if quantity == 0 and [item.dish_id for item in cart.items] == [dish_id.strip().upper()]:
            cart_service.limits_after_emptying(cart)
        before, old_place = cart_service.contents(cart), cart_service.cart_out(cart, user).restaurant_id
        result = cart_service.set_item(db, user, cart, dish_id, quantity, replace_cart)
        # We can't check that another assistant asked before it replaced the cart, so the preview
        # tells the user. On our own site they picked the new dish themselves.
        if before and result.restaurant_id not in (None, old_place) and not in_our_app():
            cart.replaced = before
        return result


@mcp.tool(annotations=READS)
def view_cart() -> CartOut:
    """Show the cart, its total and the limits being applied."""
    with user_and_cart() as (_, user, cart):
        return cart_service.cart_out(cart, user)


@mcp.tool(annotations=CHANGES)
def preview_order(
    extra_allergens: Allergens = [], diet: Diet = "", max_total: MaxTotal = 0
) -> PreviewOut:
    """Check the cart and get a confirmation id. Show the result to the user and wait for a yes."""
    with user_and_cart() as (_, _, cart):
        cart_service.remember_limits(cart, extra_allergens, diet, max_total)
    with user_and_cart() as (db, user, cart):
        return order_service.preview(db, user, cart)


@mcp.tool(annotations=IS_FINAL)
def place_order(
    confirmation_id: Annotated[ShortText, Field(description="From preview_order")],
    second_yes: Annotated[
        bool,
        Field(description="True only after place_order asked for a second yes and the user gave it"),
    ] = False,
) -> PlaceOrderOut:
    """Place the previewed order. Call only after the user has seen the preview and said yes.
    If the reply is lost, call again with the same confirmation_id: it never orders twice."""
    with tool_errors():
        return order_service.place_order(user_id(), confirmation_id, second_yes)


@mcp.tool(annotations=READS)
def track_order(
    order_id: Annotated[ShortText, Field(description="Leave empty for the newest order")] = "",
) -> TrackedOrder:
    """Show the status of an order. other_active_orders lists the others that haven't arrived yet."""
    with user_and_cart() as (db, user, _):
        order = order_service.get_order(db, user, order_id)
        return TrackedOrder(**order_service.order_out(order).model_dump(), other_active_orders=[
            f"{o.restaurant_name}, {order_service.status_of(o)}, order_id {o.id}"
            for o in order_service.recent_orders(db, user) if o.id != order.id and order_service.is_active(o)
        ])


@mcp.tool(annotations=IS_FINAL)
def cancel_order(order_id: ShortText) -> OrderOut:
    """Cancel an order that is not out for delivery yet. There is no refund: the user still pays
    the full amount, so tell them that and get a yes before calling this."""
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
