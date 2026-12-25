"""Learns what a user likes from their past orders."""

from collections import Counter
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Dish, Order, User

ORDERS_TO_LEARN_FROM = 20


@dataclass(frozen=True)
class Taste:
    cuisines: Counter = field(default_factory=Counter)
    spice: float = 0
    orders: int = 0

    @property
    def confidence(self) -> float:
        """One order says little about someone (0.17), 5 say more (0.5), 20 a lot (0.8)."""
        return self.orders / (self.orders + 5)

    def match(self, dish: Dish) -> float:
        """0 to 1: how close the dish is to what they usually order."""
        if not self.orders:
            return 0
        cuisine = self.cuisines[dish.restaurant.cuisine] / self.cuisines.total()
        return 0.6 * cuisine + 0.4 * (abs(dish.spice_level - self.spice) <= 1)

    def reason(self, dish: Dish) -> str:
        cuisine = dish.restaurant.cuisine
        return f"You have ordered {cuisine} before" if self.cuisines[cuisine] else ""


def learn(db: Session, user: User) -> Taste:
    # A cancelled order says nothing about what they enjoyed.
    orders = db.scalars(
        select(Order).where(Order.user_id == user.id, Order.cancelled_at.is_(None))
        .order_by(Order.placed_at.desc()).limit(ORDERS_TO_LEARN_FROM)
    ).all()
    ids = [item["dish_id"] for order in orders for item in order.items]
    dishes = {d.id: d for d in db.scalars(select(Dish).where(Dish.id.in_(ids)))} if ids else {}
    eaten = [dishes[i] for i in ids if i in dishes]
    if not eaten:
        return Taste()
    return Taste(
        Counter(d.restaurant.cuisine for d in eaten),
        sum(d.spice_level for d in eaten) / len(eaten),
        len(orders),
    )
