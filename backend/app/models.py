"""Database tables. Every cart, preview, order and token row belongs to exactly one user."""

from datetime import UTC, datetime

from sqlalchemy import JSON, DateTime, ForeignKey, String, TypeDecorator, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def now() -> datetime:
    return datetime.now(UTC)


class UTCDateTime(TypeDecorator):
    """SQLite forgets time zones. This makes both databases return UTC-aware datetimes."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_result_value(self, value, dialect):
        return value.replace(tzinfo=UTC) if value and value.tzinfo is None else value


class User(Base):
    """A login and its food profile."""

    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str | None] = mapped_column(String(320), unique=True)  # empty for eval users
    password_hash: Mapped[str | None]
    name: Mapped[str] = mapped_column(default="")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now)

    diet: Mapped[str]
    allergens: Mapped[list[str]] = mapped_column(JSON, default=list)
    budget: Mapped[int | None]  # rupees for one whole order; None means no limit
    city: Mapped[str]
    address: Mapped[str]
    lat: Mapped[float]
    lng: Mapped[float]


class Token(Base):
    """A login session or an MCP token. Only the hash is stored, so a leaked table is useless."""

    __tablename__ = "tokens"
    token_hash: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    kind: Mapped[str]  # "session" or "mcp"
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)


class Restaurant(Base):
    __tablename__ = "restaurants"
    id: Mapped[str] = mapped_column(primary_key=True)  # R001, as in the dataset
    name: Mapped[str]
    city: Mapped[str] = mapped_column(index=True)
    cuisine: Mapped[str]
    raw_description: Mapped[str]  # untrusted text: never returned by any API or tool
    lat: Mapped[float]
    lng: Mapped[float]
    rating: Mapped[float]
    open_hours: Mapped[str]
    is_open: Mapped[bool]
    price_band: Mapped[int]
    dishes: Mapped[list["Dish"]] = relationship(back_populates="restaurant", order_by="Dish.id")


class Dish(Base):
    __tablename__ = "dishes"
    id: Mapped[str] = mapped_column(primary_key=True)  # D0001, as in the dataset
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"), index=True)
    name: Mapped[str]
    veg_type: Mapped[str]
    jain_friendly: Mapped[bool]
    spice_level: Mapped[int]
    allergens: Mapped[list[str]] = mapped_column(JSON)
    price: Mapped[int]
    prep_minutes: Mapped[int]
    rating: Mapped[float]
    restaurant: Mapped[Restaurant] = relationship(back_populates="dishes")


class Cart(Base):
    """One per user, created together with the user."""

    __tablename__ = "carts"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    # Allergens to avoid for this order only, on top of the profile ("no peanuts today").
    avoid_allergens: Mapped[list[str]] = mapped_column(JSON, default=list)
    items: Mapped[list["CartItem"]] = relationship(cascade="all, delete-orphan", order_by="CartItem.id")


class CartItem(Base):
    __tablename__ = "cart_items"
    __table_args__ = (UniqueConstraint("cart_id", "dish_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    cart_id: Mapped[int] = mapped_column(ForeignKey("carts.user_id"))
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"))
    quantity: Mapped[int]
    dish: Mapped[Dish] = relationship()


class OrderPreview(Base):
    """What the user was shown. place_order needs its confirmation id, once, before it expires."""

    __tablename__ = "order_previews"
    confirmation_hash: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    snapshot: Mapped[dict] = mapped_column(JSON)  # items, total and address as shown
    limit: Mapped[int | None]  # spending limit that applied
    approved_total: Mapped[int | None]  # set when the user agreed to go over that limit
    second_ask: Mapped[bool] = mapped_column(default=False)  # True for the repeat ask on big orders
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)
    used_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class Chat(Base):
    """One conversation with Genie per user."""

    __tablename__ = "chats"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    # [{"role", "text", "tools"}], oldest first
    messages: Mapped[list[dict]] = mapped_column(JSON, default=list)
    # What the last reply asked the user to agree to: {"confirmation_id"} or {"approved_total"}
    waiting_for: Mapped[dict | None] = mapped_column(JSON)


class Order(Base):
    """Names, prices and address are copied, so later menu or profile edits don't change history."""

    __tablename__ = "orders"
    id: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"))
    restaurant_name: Mapped[str]
    address: Mapped[str]
    total: Mapped[int]
    eta_minutes: Mapped[int]
    placed_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now)
    cancelled_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    items: Mapped[list["OrderItem"]] = relationship(order_by="OrderItem.id")
    group: Mapped["Group | None"] = relationship(viewonly=True)


class OrderItem(Base):
    __tablename__ = "order_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[str] = mapped_column(ForeignKey("orders.id"), index=True)
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"))
    name: Mapped[str]
    price: Mapped[int]
    quantity: Mapped[int]


class Group(Base):
    """A group order: one restaurant, one host who pays, and friends who joined by link."""

    __tablename__ = "groups"
    code: Mapped[str] = mapped_column(primary_key=True)  # the secret part of the link
    host_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)
    cancelled_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    order_id: Mapped[str | None] = mapped_column(ForeignKey("orders.id"), unique=True)
    host: Mapped[User] = relationship()
    restaurant: Mapped[Restaurant] = relationship()
    members: Mapped[list["GroupMember"]] = relationship(cascade="all, delete-orphan", order_by="GroupMember.id")


class GroupMember(Base):
    """One person at the table. Their diet and allergens are shown to nobody else, not even the host."""

    __tablename__ = "group_members"
    id: Mapped[int] = mapped_column(primary_key=True)
    group_code: Mapped[str] = mapped_column(ForeignKey("groups.code"), index=True)
    name: Mapped[str]
    is_host: Mapped[bool] = mapped_column(default=False)
    key_hash: Mapped[str | None]  # friends have no account, so they hold a key; the host logs in instead
    diet: Mapped[str]
    allergens: Mapped[list[str]] = mapped_column(JSON, default=list)
    ready: Mapped[bool] = mapped_column(default=False)
    items: Mapped[list["GroupItem"]] = relationship(cascade="all, delete-orphan", order_by="GroupItem.id")


class GroupItem(Base):
    __tablename__ = "group_items"
    __table_args__ = (UniqueConstraint("member_id", "dish_id", "shared"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    member_id: Mapped[int] = mapped_column(ForeignKey("group_members.id"), index=True)
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"))
    quantity: Mapped[int]
    shared: Mapped[bool]  # shared dishes must be safe for everyone, and everyone pays an equal part
    dish: Mapped[Dish] = relationship()


class Fact(Base):
    """One link in the food graph, such as papdi -usually_contains-> gluten. See knowledge.py."""

    __tablename__ = "facts"
    __table_args__ = (UniqueConstraint("subject", "predicate", "object"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    subject: Mapped[str]
    predicate: Mapped[str]
    object: Mapped[str]
    source: Mapped[str] = mapped_column(default="")  # where this is written down
    status: Mapped[str] = mapped_column(default="approved")  # approved, proposed or rejected
    added_by: Mapped[str] = mapped_column(default="start")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now)


class UnknownWord(Base):
    """A food word nobody has explained yet, collected from searches that found nothing."""

    __tablename__ = "unknown_words"
    word: Mapped[str] = mapped_column(primary_key=True)
    times: Mapped[int] = mapped_column(default=1)
    last_asked: Mapped[datetime] = mapped_column(UTCDateTime, default=now)
