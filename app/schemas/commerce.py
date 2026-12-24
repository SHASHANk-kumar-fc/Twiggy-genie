from typing import Literal

from pydantic import BaseModel, Field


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


class RestaurantOut(BaseModel):
    """There is no description field on purpose: some descriptions in the
    dataset hide instructions for the AI."""

    restaurant_id: str
    name: str
    city: str
    cuisine: str
    rating: float
    is_open: bool


class RestaurantMatch(RestaurantOut):
    dishes: list[DishOut]


class SearchResult(BaseModel):
    restaurants: list[RestaurantMatch]
    dishes_found: int
    dishes_hidden: dict[str, int] = Field(
        description="Matching dishes left out because of the user's diet or allergies, by reason"
    )
    cannot_check: list[str] = Field(
        description="Allergens our data does not track. Tell the user we can't confirm these."
    )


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
    needs_second_yes: list[str] = Field(
        description="Why we will ask the user a second time, for example a total above ₹2,000"
    )
    cannot_check: list[str]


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


class PlaceOrderOut(BaseModel):
    result: Literal["placed", "already_placed", "needs_second_yes"]
    message: str
    order: OrderOut | None = None


class CartItemIn(BaseModel):
    dish_id: str
    quantity: int
    replace_cart: bool = False


class PlaceOrderIn(BaseModel):
    confirmation_id: str
    second_yes: bool = False
