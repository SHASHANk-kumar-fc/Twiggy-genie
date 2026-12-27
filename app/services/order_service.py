from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.db import transaction
from app.core.errors import TwiggyError
from app.models import Cart, Order, Preview, User, now
from app.schemas.commerce import CartLine, OrderOut, PlaceOrderOut, PreviewOut
from app.services import rules
from app.services.cart_service import cart_out, forget_limits, lock_cart

CONFIRMATION_LASTS = timedelta(minutes=10)
ASK_AGAIN_ABOVE = 2000
CAN_CANCEL = ("PLACED", "ACCEPTED", "PREPARING")
CANCEL_POLICY = (
    "If you cancel, you still pay the full amount. "
    "You can't cancel once the food is out for delivery."
)

# The simulator: seconds after ordering when each stage starts. The stage is
# worked out from the clock, so a server restart can't leave an order stuck.
STAGES = [
    (360, "DELIVERED"),
    (240, "OUT_FOR_DELIVERY"),
    (120, "PREPARING"),
    (45, "ACCEPTED"),
    (0, "PLACED"),
]


def _snapshot(cart: Cart, user: User) -> dict:
    """Everything the user agrees to. If any of it changes, the yes is void."""
    view = cart_out(cart, user)
    limits = rules.limits_for(user, cart)
    return {
        "restaurant": view.restaurant_name,
        "items": [i.model_dump() for i in view.items],
        "total": view.total,
        "address": f"{user.address}, {user.city}",
        "place": [user.lat, user.lng],
        "limits": [sorted(limits.diets), sorted(limits.allergens), limits.max_total],
    }


def _check_cart(cart: Cart, user: User) -> None:
    view = cart_out(cart, user)
    if not view.items:
        raise TwiggyError("CART_EMPTY", "The cart is empty. Add a dish first.")
    if not cart.items[0].dish.restaurant.is_open:
        raise TwiggyError("RESTAURANT_CLOSED", f"{view.restaurant_name} has closed.")
    # The customer may have moved in their profile after filling the cart.
    rules.check_city(cart.items[0].dish.restaurant, user)
    for item in view.items:
        if item.blocked_because:
            raise TwiggyError(
                "DISH_BLOCKED",
                f"{item.name} {' and '.join(item.blocked_because)}. "
                "Remove it from the cart and choose another dish.",
            )
    if view.max_total and view.total > view.max_total:
        raise TwiggyError(
            "OVER_LIMIT",
            f"The total is ₹{view.total}, above the ₹{view.max_total} limit given in this chat. "
            "Take something out, or say a new limit in the chat.",
        )


def _reasons_to_ask_again(cart: Cart, user: User) -> list[str]:
    total = cart_out(cart, user).total
    reasons = []
    if total > ASK_AGAIN_ABOVE:
        reasons.append(f"The total is ₹{total}, above ₹{ASK_AGAIN_ABOVE:,}.")
    if cart.raised_from and total > cart.raised_from:
        reasons.append(f"The total is ₹{total}, but the first limit was ₹{cart.raised_from}.")
    minutes = cart_out(cart, user).eta_minutes
    if cart.max_eta_minutes and minutes > cart.max_eta_minutes:
        reasons.append(
            f"It takes about {minutes} minutes, more than the {cart.max_eta_minutes} you asked for."
        )
    return reasons


def _warnings(cart: Cart, user: User) -> list[str]:
    """The usual budget is a habit, not a limit, so it needs no second yes. The user reads this before their one yes."""
    total, warnings = cart_out(cart, user).total, []
    if user.budget and total > user.budget:
        warnings.append(f"The total is ₹{total}, above your usual budget of ₹{user.budget}.")
    if cart.replaced:
        warnings.append(f"This replaced what was in your cart: {cart.replaced}.")
    return warnings


def preview(db: Session, user: User, cart: Cart) -> PreviewOut:
    _check_cart(cart, user)
    snapshot = _snapshot(cart, user)
    saved = open_preview(db, user)
    # An unchanged cart keeps its id, so "asked again" is not forgotten.
    if saved is None or saved.snapshot != snapshot:
        saved = Preview(
            user_id=user.id, snapshot=snapshot, expires_at=now() + CONFIRMATION_LASTS
        )
        db.add(saved)
        db.flush()
    view = cart_out(cart, user)
    return PreviewOut(
        confirmation_id=saved.id,
        expires_in_seconds=int((saved.expires_at - now()).total_seconds()),
        restaurant_name=view.restaurant_name,
        items=view.items,
        total=view.total,
        delivery_address=snapshot["address"],
        eta_minutes=view.eta_minutes,
        needs_second_yes=_reasons_to_ask_again(cart, user),
        warnings=_warnings(cart, user),
        avoiding=view.extra_allergens,
        cannot_check=view.cannot_check,
        cancel_policy=CANCEL_POLICY,
    )


def open_preview(db: Session, user: User) -> Preview | None:
    """The user's newest confirmation, if it is still valid and not yet used."""
    newest = db.scalar(
        select(Preview)
        .where(Preview.user_id == user.id)
        .order_by(Preview.created_at.desc())
        .limit(1)
    )
    if newest is None or newest.expires_at <= now() or _order_for(db, newest.id):
        return None
    return newest


def _order_for(db: Session, confirmation_id: str) -> Order | None:
    return db.scalar(select(Order).where(Order.confirmation_id == confirmation_id))


def place_order(user_id: str, confirmation_id: str, second_yes: bool = False) -> PlaceOrderOut:
    """One confirmation id makes at most one order, however often it is sent."""
    try:
        with transaction() as db:
            return _place(db, user_id, confirmation_id.strip(), second_yes)
    except IntegrityError:
        # Another request with the same id won the race. Return its order.
        with transaction() as db:
            return _already_placed(_order_for(db, confirmation_id.strip()))


def _already_placed(order: Order) -> PlaceOrderOut:
    return PlaceOrderOut(
        result="already_placed",
        message="This order was already placed. No second order was made.",
        order=order_out(order),
    )


def _place(db: Session, user_id: str, confirmation_id: str, second_yes: bool) -> PlaceOrderOut:
    # 1. Is it this user's confirmation? The lock makes a second request wait.
    saved = db.scalar(
        select(Preview)
        .where(Preview.id == confirmation_id, Preview.user_id == user_id)
        .with_for_update()
    )
    if saved is None:
        raise TwiggyError(
            "CONFIRMATION_INVALID",
            "This confirmation id is not valid. Call preview_order and show it to the user.",
        )
    # 2. Already used? Return the same order. This comes before the checks
    #    below because the cart is empty once an order is placed.
    if order := _order_for(db, saved.id):
        return _already_placed(order)
    # 3. Expired?
    if saved.expires_at <= now():
        raise TwiggyError(
            "CONFIRMATION_EXPIRED", "The preview has expired. Show a new one and ask again."
        )
    # 4. Is everything still allowed, and exactly what the user saw?
    user = db.get(User, user_id)
    cart = lock_cart(db, user)
    _check_cart(cart, user)
    if _snapshot(cart, user) != saved.snapshot:
        raise TwiggyError(
            "CART_CHANGED", "The cart, price or address changed. Show a new preview and ask again."
        )
    # 5. Large orders need a second yes, and only after we have asked for it.
    reasons = _reasons_to_ask_again(cart, user)
    if reasons and not (second_yes and saved.asked_again_at):
        saved.asked_again_at = saved.asked_again_at or now()
        return PlaceOrderOut(
            result="needs_second_yes",
            message=" ".join(reasons) + " Nothing was ordered. Ask the user again. Only if they "
            "say yes, call place_order with the same confirmation_id and second_yes=true.",
        )
    # 6. Create the order and empty the cart, together or not at all.
    view = cart_out(cart, user)
    order = Order(
        user_id=user.id, confirmation_id=saved.id, restaurant_name=view.restaurant_name,
        items=[i.model_dump() for i in view.items], total=view.total,
        delivery_address=saved.snapshot["address"], eta_minutes=view.eta_minutes,
    )
    db.add(order)
    cart.items.clear()
    forget_limits(cart)
    db.flush()
    return PlaceOrderOut(result="placed", message="Order placed.", order=order_out(order))


def status_of(order: Order) -> str:
    if order.cancelled_at:
        return "CANCELLED"
    age = (now() - order.placed_at).total_seconds()
    return next((name for start, name in STAGES if age >= start), "PLACED")


def is_active(order: Order) -> bool:
    return status_of(order) not in ("DELIVERED", "CANCELLED")


def order_out(order: Order) -> OrderOut:
    status = status_of(order)
    return OrderOut(
        order_id=order.id, status=status, restaurant_name=order.restaurant_name,
        items=[CartLine(**i) for i in order.items], total=order.total,
        delivery_address=order.delivery_address, eta_minutes=order.eta_minutes,
        placed_at=order.placed_at.isoformat(timespec="seconds"),
        can_cancel=status in CAN_CANCEL,
        cancel_fee_charged=order.total if order.cancelled_at else 0,
    )


def recent_orders(db: Session, user: User, limit: int = 10) -> list[Order]:
    return list(
        db.scalars(
            select(Order)
            .where(Order.user_id == user.id)
            .order_by(Order.placed_at.desc())
            .limit(limit)
        )
    )


def get_order(db: Session, user: User, order_id: str = "", lock: bool = False) -> Order:
    """An empty id means the newest order. Someone else's order is 'not found'."""
    query = select(Order).where(Order.user_id == user.id).order_by(Order.placed_at.desc()).limit(1)
    if order_id.strip():
        query = query.where(Order.id == order_id.strip())
    order = db.scalar(query.with_for_update() if lock else query)
    if order is None:
        raise TwiggyError("ORDER_NOT_FOUND", "No such order.", 404)
    return order


def cancel_order(db: Session, user: User, order_id: str) -> OrderOut:
    """Stops the order. The full amount is still charged, as every preview says."""
    if not order_id.strip():
        raise TwiggyError(
            "ORDER_ID_NEEDED",
            "Say which order. track_order without an id shows the newest one: ask the user if "
            "that is the one to cancel.", 422,
        )
    order = get_order(db, user, order_id, lock=True)
    if order.cancelled_at:
        return order_out(order)
    if status_of(order) not in CAN_CANCEL:
        raise TwiggyError(
            "TOO_LATE_TO_CANCEL", f"The order is {status_of(order)}, so it can't be cancelled."
        )
    order.cancelled_at = now()
    return order_out(order)
