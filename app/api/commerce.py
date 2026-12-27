from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query

from app.agent import genie
from app.core.db import Db
from app.core.security import current_user, current_user_id
from app.models import Chat, User
from app.schemas.commerce import (
    CartItemIn,
    CartOut,
    MenuResult,
    OrderOut,
    PlaceOrderIn,
    PlaceOrderOut,
    SearchResult,
    WebPreviewOut,
)
from app.schemas.text import ShortText, Text
from app.services import cart_service, catalog_service, order_service, rules
from app.services.recommender import Wishes

router = APIRouter(prefix="/api")
Me = Annotated[User, Depends(current_user)]


@router.get("/restaurants")
def search(
    db: Db,
    user: Me,
    query: Text = "",
    cuisine: ShortText = "",
    veg_only: bool = False,
    max_price: Annotated[int, Query(ge=0)] = 0,
    min_price: Annotated[int, Query(ge=0)] = 0,
    price_level: Literal["", "cheap", "expensive"] = "",
    min_rating: Annotated[float, Query(ge=0, le=5)] = 0,
    min_restaurant_rating: Annotated[float, Query(ge=0, le=5)] = 0,
    max_eta_minutes: Annotated[int, Query(ge=0)] = 0,
    sort_by: Literal["best", "rating", "restaurant_rating", "price", "eta"] = "best",
    limit: Annotated[int, Query(ge=1, le=20)] = 10,
    every_dish: bool = False,
) -> SearchResult:
    cart = cart_service.lock_cart(db, user)
    wishes = Wishes(
        veg_only=veg_only, max_price=max_price, min_price=min_price, price_level=price_level,
        min_rating=min_rating, min_restaurant_rating=min_restaurant_rating,
        max_eta_minutes=max_eta_minutes, sort_by=sort_by,
    )
    limits = rules.limits_for(user, cart)
    return catalog_service.search(db, user, limits, query, cuisine, wishes, limit, most_each=1000 if every_dish else 3)


@router.get("/restaurants/{restaurant_id}/menu")
def menu(restaurant_id: ShortText, db: Db, user: Me) -> MenuResult:
    cart = cart_service.lock_cart(db, user)
    return catalog_service.menu(db, user, rules.limits_for(user, cart), restaurant_id)


@router.get("/cart")
def view_cart(db: Db, user: Me) -> CartOut:
    return cart_service.cart_out(cart_service.lock_cart(db, user), user)


@router.put("/cart/items")
def set_item(item: CartItemIn, db: Db, user: Me) -> CartOut:
    cart = cart_service.lock_cart(db, user)
    return cart_service.set_item(db, user, cart, item.dish_id, item.quantity, item.replace_cart)


@router.delete("/cart")
def start_over(db: Db, user: Me, clear_allergies: bool = False) -> CartOut:
    return cart_service.start_over(db, user, clear_allergies)


@router.delete("/cart/allergies/{name}")
def remove_allergy(name: ShortText, db: Db, user: Me) -> CartOut:
    return cart_service.remove_allergy(db, user, name)


@router.post("/orders/preview")
def preview(db: Db, user: Me, chat_id: ShortText = "", renewed: bool = False) -> WebPreviewOut:
    """`renewed`: the customer pressed + or - below a preview. A "yes" in the chat then still answers whatever
    Genie asked last, which may be something else."""
    genie.block_for_chat(db, user, chat_id)
    cart = cart_service.lock_cart(db, user)
    cart_service.over_the_limit_by_hand(cart, user)
    shown = order_service.preview(db, user, cart)
    if chat_id == "new":  # ordered from the menu, before the first message
        chat = Chat(user_id=user.id, title="Order from the menu")
        db.add(chat)
        db.flush()
        chat_id = chat.id
    genie.wait_for_yes(db, user.id, chat_id, shown.confirmation_id, renewed)
    return WebPreviewOut(**shown.model_dump(), chat_id=chat_id)


@router.post("/orders")
def place(data: PlaceOrderIn, user_id: Annotated[str, Depends(current_user_id)]) -> PlaceOrderOut:
    placed = order_service.place_order(user_id, data.confirmation_id, data.second_yes)
    if placed.result == "placed":
        genie.ordered_with_the_button(user_id)
    return placed


@router.get("/orders")
def orders(db: Db, user: Me) -> list[OrderOut]:
    return [order_service.order_out(o) for o in order_service.recent_orders(db, user, 50)]


@router.get("/orders/{order_id}")
def track(order_id: ShortText, db: Db, user: Me) -> OrderOut:
    return order_service.order_out(order_service.get_order(db, user, order_id))


@router.post("/orders/{order_id}/cancel")
def cancel(order_id: ShortText, db: Db, user: Me) -> OrderOut:
    return order_service.cancel_order(db, user, order_id)
