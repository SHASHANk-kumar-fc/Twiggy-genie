from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import TwiggyError
from app.models import Cart, CartItem, Dish, User, now
from app.schemas.commerce import CartLine, CartOut
from app.services import rules
from app.services.geo import eta

MAX_IN_CART = 50  # one kind of dish or mixed
MAX_ALLERGIES = 40
LIMITS_LAST = timedelta(hours=3)  # about one meal. Allergies never expire


def lock_cart(db: Session, user: User) -> Cart:
    """Two requests for the same user now take turns instead of clashing."""
    cart = db.scalar(select(Cart).where(Cart.user_id == user.id).with_for_update())
    if cart.limits_set_at and cart.limits_set_at < now() - LIMITS_LAST:
        forget_limits(cart)
    return cart


def limits_after_emptying(cart: Cart) -> None:
    """Another app emptied the cart to start again. The diet and price limit no longer block, but
    going above the old price or time needs a second yes, or this would be a way around them."""
    if cart.max_total:
        cart.raised_from = min(cart.raised_from or cart.max_total, cart.max_total)
    cart.diets, cart.max_total = [], None


def contents(cart: Cart) -> str:
    items = ", ".join(f"{i.quantity} x {i.dish.name}" for i in cart.items)
    return f"{items} from {cart.items[0].dish.restaurant.name}" if items else ""


def forget_limits(cart: Cart) -> None:
    """The price, time and diet were for one meal. Allergies have no time limit: the user's own stay until
    they remove them, and what the chat avoids stays until a new chat starts, see `set_chat_foods`."""
    cart.diets = []
    cart.replaced = cart.max_total = cart.raised_from = cart.max_eta_minutes = cart.limits_set_at = None


def remember_limits(
    cart: Cart, extra_allergens: list[str], diet: str = "", max_total: int = 0,
    max_eta_minutes: int = 0, typed_by_user: bool = False,
) -> None:
    """Saves limits said in chat, so they still apply if the AI forgets them."""
    said = rules.clean_allergens(extra_allergens)
    if not (said or diet or max_total or max_eta_minutes):
        return
    allergens = sorted({*cart.allergens, *said})
    if len(allergens) > MAX_ALLERGIES:
        raise TwiggyError("TOO_MANY_ALLERGIES", f"At most {MAX_ALLERGIES} allergies.", 422)
    cart.allergens = allergens
    # Said again, so it counts again.
    cart.removed = sorted({*(cart.removed or [])} - {*said}) or None
    cart.diets = sorted({*cart.diets, rules.clean_diet(diet)}) if diet else cart.diets
    if typed_by_user and max_total:
        cart.raised_from = None
    elif cart.max_total and max_total > cart.max_total:
        cart.raised_from = min(cart.raised_from or cart.max_total, cart.max_total)
    cart.max_total = max_total or cart.max_total
    if max_eta_minutes:  # only the customer's own words can allow more time
        old = max_eta_minutes if typed_by_user else cart.max_eta_minutes or max_eta_minutes
        cart.max_eta_minutes = min(old, max_eta_minutes)
    cart.limits_set_at = now()  # also when it is only repeated, so the 3 hours start again


def cart_out(cart: Cart, user: User) -> CartOut:
    """The only place where a cart total is calculated."""
    limits = rules.limits_for(user, cart)
    items = [
        CartLine(
            dish_id=i.dish_id, name=i.dish.name, price=i.dish.price, quantity=i.quantity,
            line_total=i.dish.price * i.quantity,
            blocked_because=rules.why_blocked(i.dish, limits),
        )
        for i in cart.items
    ]
    restaurant = cart.items[0].dish.restaurant if cart.items else None
    return CartOut(
        restaurant_id=restaurant.id if restaurant else None,
        restaurant_name=restaurant.name if restaurant else None,
        items=items,
        total=sum(i.line_total for i in items),
        eta_minutes=max((eta(i.dish, user) for i in cart.items), default=None),
        max_total=cart.max_total,
        extra_allergens=sorted({*cart.allergens, *(cart.avoid or [])}),
        extra_diets=cart.diets,
        cannot_check=limits.untracked,
    )


def set_item(
    db: Session, user: User, cart: Cart, dish_id: str, quantity: int, replace_cart: bool = False
) -> CartOut:
    """Quantity is the final amount, so sending the same call twice is harmless."""
    dish_id = dish_id.strip().upper()
    if not 0 <= quantity <= MAX_IN_CART:
        raise TwiggyError(
            "BAD_QUANTITY", f"Quantity must be 0 to {MAX_IN_CART}, the most that one order can hold. 0 removes the dish.", 422
        )
    line = next((i for i in cart.items if i.dish_id == dish_id), None)
    if quantity == 0:
        if line:
            cart.items.remove(line)
            db.flush()
        return cart_out(cart, user)

    dish = db.get(Dish, dish_id)
    if dish is None:
        raise TwiggyError(
            "DISH_NOT_FOUND", "No dish has this id. Use search_restaurants or get_menu.", 404
        )
    rules.check_city(dish.restaurant, user)
    if not dish.restaurant.is_open:
        raise TwiggyError(
            "RESTAURANT_CLOSED", f"{dish.restaurant.name} is closed. Suggest another restaurant."
        )
    reasons = rules.why_blocked(dish, rules.limits_for(user, cart))
    if reasons:
        raise TwiggyError(
            "DISH_BLOCKED",
            f"{dish.name} {' and '.join(reasons)}. It can't be added. To offer "
            "something else, search again without this dish's name. If the user says an allergy from "
            "this or an earlier chat is wrong, they can remove it in the cart on the Twiggy website.",
        )
    if cart.items and cart.items[0].dish.restaurant_id != dish.restaurant_id:
        if not replace_cart:
            raise TwiggyError(
                "DIFFERENT_RESTAURANT",
                f"The cart has food from {cart.items[0].dish.restaurant.name}. One order is from "
                "one restaurant. Ask the user, then send replace_cart=true to start again.",
            )
        cart.items.clear()
        cart.replaced = None
        db.flush()
        line = None
    others = sum(i.quantity for i in cart.items if i is not line)
    if others + quantity > MAX_IN_CART:
        raise TwiggyError(
            "CART_FULL",
            f"One order can hold at most {MAX_IN_CART} dishes, so at most {max(0, MAX_IN_CART - others)} of this one fit. Tell the user, "
            "and don't change the amount of any other dish to make room.", 422,
        )
    if line:
        line.quantity = quantity
    else:
        cart.items.append(CartItem(dish_id=dish.id, dish=dish, quantity=quantity))
    db.flush()
    return cart_out(cart, user)


def over_the_limit_by_hand(cart: Cart, user: User) -> None:
    """The limit is there to stop the AI. If the customers press + or pick a dish themselves, it only asks:
    going above it then needs a second yes."""
    if cart.max_total and cart_out(cart, user).total > cart.max_total:
        cart.raised_from = min(cart.raised_from or cart.max_total, cart.max_total)
        cart.max_total = None


def set_chat_foods(cart: Cart, foods: set[str]) -> None:
    """What this chat avoids: other people's allergies and "no eggs today". Nothing comes from another
    chat, even with food in the cart: we can't know if the same people are eating."""
    foods = foods - set(cart.allergens) - set(cart.removed or [])
    cart.avoid = sorted(foods) or None


def set_chat_diets(cart: Cart, diets: set[str], ended: bool = False) -> None:
    """The diet said in this chat. It is set again in every turn, so it lasts as long as the chat does."""
    if diets or ended:
        cart.diets = sorted(diets)
        cart.limits_set_at = cart.limits_set_at or now()


def remove_allergy(db: Session, user: User, name: str) -> CartOut:
    """The Remove button on the website. In a chat, only "remove my peanut allergy" and a yes do the same, see
    agent/forget.py. "Peanuts are fine" can mean "for me, not for my daughter", so it unblocks nothing."""
    cart = lock_cart(db, user)
    cart.allergens = [a for a in cart.allergens if a != name]
    cart.avoid = [a for a in cart.avoid or [] if a != name] or None
    cart.removed = sorted({*(cart.removed or []), name})
    db.flush()
    return cart_out(cart, user)


def start_over(db: Session, user: User, clear_allergies: bool) -> CartOut:
    cart = lock_cart(db, user)
    cart.items.clear()
    if clear_allergies:
        cart.removed = sorted({*(cart.removed or []), *(cart.avoid or [])})
        cart.avoid = None
    forget_limits(cart)
    if clear_allergies:
        cart.removed = sorted({*(cart.removed or []), *cart.allergens})
        cart.allergens = []
    db.flush()
    return cart_out(cart, user)
