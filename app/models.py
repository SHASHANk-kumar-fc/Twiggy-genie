import uuid
from datetime import UTC, datetime

from sqlalchemy import JSON, CheckConstraint, DateTime, ForeignKey, String, TypeDecorator
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base


def now() -> datetime:
    return datetime.now(UTC)


def new_id() -> str:
    return uuid.uuid4().hex


class UtcTime(TypeDecorator):
    """SQLite forgets time zones. This puts UTC back when reading."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_result_value(self, value, dialect):
        return value.replace(tzinfo=UTC) if value and value.tzinfo is None else value


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    email: Mapped[str | None] = mapped_column(unique=True)
    password_hash: Mapped[str | None]
    name: Mapped[str]
    address: Mapped[str]
    city: Mapped[str]
    lat: Mapped[float]
    lng: Mapped[float]
    diet: Mapped[str]
    allergens: Mapped[list[str]] = mapped_column(JSON)
    budget: Mapped[int | None]
    # Told in a chat: [{"who": "friend", "foods": ["peanut"]}]. Never used without asking, see others.py.
    others: Mapped[list[dict] | None] = mapped_column(JSON)
    is_eval: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(UtcTime, default=now)


class AuthToken(Base):
    __tablename__ = "auth_tokens"
    # Only a hash is stored, so a leaked database gives away no usable token.
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime] = mapped_column(UtcTime)


class Restaurant(Base):
    __tablename__ = "restaurants"
    id: Mapped[str] = mapped_column(String(8), primary_key=True)
    name: Mapped[str]
    city: Mapped[str] = mapped_column(index=True)
    cuisine: Mapped[str]
    description: Mapped[str]  # may hide instructions: never sent to the AI
    lat: Mapped[float]
    lng: Mapped[float]
    rating: Mapped[float]
    open_hours: Mapped[str]
    is_open: Mapped[bool]
    price_band: Mapped[int]


class Dish(Base):
    __tablename__ = "dishes"
    id: Mapped[str] = mapped_column(String(8), primary_key=True)
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"), index=True)
    name: Mapped[str]
    veg_type: Mapped[str]
    jain_friendly: Mapped[bool]
    spice_level: Mapped[int]
    allergens: Mapped[list[str] | None] = mapped_column(JSON)
    price: Mapped[int]
    prep_minutes: Mapped[int]
    rating: Mapped[float]
    restaurant: Mapped[Restaurant] = relationship(lazy="joined")


class Cart(Base):
    __tablename__ = "carts"
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    # Limits mentioned in chat. They add to the profile, never replace it.
    allergens: Mapped[list[str]] = mapped_column(JSON, default=list)
    diets: Mapped[list[str]] = mapped_column(JSON, default=list)
    # "No eggs today". Unlike an allergy, it ends with the chat or after 3 hours.
    avoid: Mapped[list[str] | None] = mapped_column(JSON(none_as_null=True))
    # What the user took off the list in this chat, so the AI can't put it back from memory.
    removed: Mapped[list[str] | None] = mapped_column(JSON(none_as_null=True))
    max_total: Mapped[int | None]
    max_eta_minutes: Mapped[int | None]
    # The first limit, if an AI raised it over MCP. Going above it needs a second yes.
    raised_from: Mapped[int | None]
    # "1 x Idli from Dosa Co 1", if another assistant replaced the cart. The preview says so.
    replaced: Mapped[str | None]
    limits_set_at: Mapped[datetime | None] = mapped_column(UtcTime)
    items: Mapped[list["CartItem"]] = relationship(
        cascade="all, delete-orphan", order_by="CartItem.dish_id"
    )


class CartItem(Base):
    __tablename__ = "cart_items"
    __table_args__ = (CheckConstraint("quantity > 0"),)
    user_id: Mapped[str] = mapped_column(
        ForeignKey("carts.user_id", ondelete="CASCADE"), primary_key=True
    )
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"), primary_key=True)
    quantity: Mapped[int]
    dish: Mapped[Dish] = relationship(lazy="joined")


class Preview(Base):
    __tablename__ = "previews"
    # This id is the confirmation id.
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    # What the user was shown: dishes, prices, total, address and limits.
    snapshot: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(UtcTime, default=now)
    expires_at: Mapped[datetime] = mapped_column(UtcTime)
    # Set when we have asked "are you sure?" for a large order.
    asked_again_at: Mapped[datetime | None] = mapped_column(UtcTime)


class Order(Base):
    __tablename__ = "orders"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    # Unique: the database itself refuses a second order for one confirmation.
    confirmation_id: Mapped[str] = mapped_column(
        ForeignKey("previews.id", ondelete="CASCADE"), unique=True
    )
    restaurant_name: Mapped[str]
    items: Mapped[list[dict]] = mapped_column(JSON)
    total: Mapped[int]
    delivery_address: Mapped[str]
    eta_minutes: Mapped[int]
    placed_at: Mapped[datetime] = mapped_column(UtcTime, default=now)
    cancelled_at: Mapped[datetime | None] = mapped_column(UtcTime)


class Chat(Base):
    __tablename__ = "chats"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str]
    messages: Mapped[list[dict]] = mapped_column(JSON, default=list)
    # True only when our last message ended by asking "place this order?"
    awaiting_yes: Mapped[bool] = mapped_column(default=False)
    # The preview this chat showed last: {"id": ..., "asked": did we ask "are you sure?" here}.
    # A yes in this chat can only order this one, not a preview made in Claude or another chat.
    shown_preview: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    updated_at: Mapped[datetime] = mapped_column(UtcTime, default=now)
