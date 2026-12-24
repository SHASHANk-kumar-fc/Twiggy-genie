from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import current_user, current_user_id
from app.models import User
from app.schemas.commerce import (
    CartItemIn,
    CartOut,
    MenuResult,
    OrderOut,
    PlaceOrderIn,
    PlaceOrderOut,
    PreviewOut,
    SearchResult,
)
from app.services import cart_service, catalog_service, order_service, rules
from app.services.catalog_service import Filters

router = APIRouter(prefix="/api")
Db = Annotated[Session, Depends(get_db)]
Me = Annotated[User, Depends(current_user)]


@router.get("/restaurants")
def search(
    db: Db,
    user: Me,
    query: str = "",
    cuisine: str = "",
    veg_only: bool = False,
    max_price: Annotated[int, Query(ge=0)] = 0,
    min_rating: Annotated[float, Query(ge=0, le=5)] = 0,
    max_eta_minutes: Annotated[int, Query(ge=0)] = 0,
    sort_by: Literal["rating", "price", "eta"] = "rating",
    limit: Annotated[int, Query(ge=1, le=20)] = 10,
) -> SearchResult:
    cart = cart_service.lock_cart(db, user)
    filters = Filters(
        query=query, cuisine=cuisine, veg_only=veg_only, max_price=max_price,
        min_rating=min_rating, max_eta_minutes=max_eta_minutes, sort_by=sort_by, limit=limit,
    )
    return catalog_service.search(db, user, rules.limits_for(user, cart), filters)


@router.get("/restaurants/{restaurant_id}/menu")
def menu(restaurant_id: str, db: Db, user: Me) -> MenuResult:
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
def start_over(db: Db, user: Me) -> CartOut:
    return cart_service.start_over(db, user)


@router.post("/orders/preview")
def preview(db: Db, user: Me) -> PreviewOut:
    return order_service.preview(db, user, cart_service.lock_cart(db, user))


@router.post("/orders")
def place(data: PlaceOrderIn, user_id: Annotated[str, Depends(current_user_id)]) -> PlaceOrderOut:
    return order_service.place_order(user_id, data.confirmation_id, data.second_yes)


@router.get("/orders")
def orders(db: Db, user: Me) -> list[OrderOut]:
    return [order_service.order_out(o) for o in order_service.recent_orders(db, user)]


@router.get("/orders/{order_id}")
def track(order_id: str, db: Db, user: Me) -> OrderOut:
    return order_service.order_out(order_service.get_order(db, user, order_id))


@router.post("/orders/{order_id}/cancel")
def cancel(order_id: str, db: Db, user: Me) -> OrderOut:
    return order_service.cancel_order(db, user, order_id)
