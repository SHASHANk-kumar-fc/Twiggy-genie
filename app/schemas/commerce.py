from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.text import ShortText


class DishOut(BaseModel):
    dish_id: str
    name: str
    price: int
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str] | None
    rating: float
    eta_minutes: int
    allowed: bool = True
    blocked_because: list[str] = []
    your_taste: str = ""
    over_usual_budget: bool = False
    rank: int = Field(default=0, description="1 = best match in this search")


class RestaurantOut(BaseModel):
    """There is no description field on purpose: some descriptions in the
    dataset hide instructions for the AI."""

    restaurant_id: str
    name: str
    city: str
    cuisine: str
    rating: float
    price_band: int = Field(description="1 = cheap, 2 = normal, 3 = expensive")
    is_open: bool


class RestaurantMatch(RestaurantOut):
    dishes: list[DishOut]


class SearchResult(BaseModel):
    restaurants: list[RestaurantMatch]
    dishes_found: int
    dishes_hidden: dict[str, int] = Field(
        description="Matching dishes left out, by reason: diet, allergies or a stated limit"
    )
    cannot_check: list[str] = Field(
        description="Allergens our data does not track. Tell the user we can't confirm these."
    )
    based_on: list[str] = Field(description="What we used to choose and rank these dishes")
    unknown_words: list[str] = Field(default=[], description="Words we ignored. See note")
    dishes_here: list[str] = Field(
        default=[], description="When a search goes wrong: every dish this user can order now"
    )
    note: str = Field(default="", description="What went wrong with this search, and what to do next")


class MenuResult(BaseModel):
    restaurant: RestaurantOut
    dishes: list[DishOut]
    cannot_check: list[str]


class CartLine(BaseModel):
    dish_id: str
    name: str
    price: int
    quantity: int
    line_total: int
    blocked_because: list[str] = []


class CartOut(BaseModel):
    restaurant_id: str | None
    restaurant_name: str | None
    items: list[CartLine]
    total: int
    eta_minutes: int | None
    max_total: int | None
    extra_allergens: list[str]
    extra_diets: list[str]
    cannot_check: list[str]


class PreviewOut(BaseModel):
    confirmation_id: str
    expires_in_seconds: int
    restaurant_name: str
    items: list[CartLine]
    total: int
    delivery_address: str
    eta_minutes: int
    avoiding: list[str] = Field(description="Foods blocked because the user said so in a chat")
    warnings: list[str] = Field(description="Tell the user this before asking for their yes")
    needs_second_yes: list[str] = Field(
        description="Why we will ask the user a second time, for example a total above ₹2,000"
    )
    cannot_check: list[str]
    cancel_policy: str


class WebPreviewOut(PreviewOut):
    chat_id: str  # where the next message answers this preview


OrderStatus = Literal[
    "PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED", "CANCELLED"
]


class OrderOut(BaseModel):
    order_id: str
    status: OrderStatus
    restaurant_name: str
    items: list[CartLine]
    total: int
    delivery_address: str
    eta_minutes: int
    placed_at: str
    can_cancel: bool
    cancel_fee_charged: int


class TrackedOrder(OrderOut):
    other_active_orders: list[str]  # "Sweet Co 111, OUT_FOR_DELIVERY, order_id ..."


class PlaceOrderOut(BaseModel):
    result: Literal["placed", "already_placed", "needs_second_yes"]
    message: str
    order: OrderOut | None = None


class CartItemIn(BaseModel):
    dish_id: ShortText
    quantity: int
    replace_cart: bool = False


class PlaceOrderIn(BaseModel):
    confirmation_id: ShortText
    second_yes: bool = False
