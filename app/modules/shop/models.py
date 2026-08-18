from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, TimestampMixin
from app.core.security import new_id


class UserBadge(Base, TimestampMixin):
    """Badges a user has earned.

    The contract returns badgesEarned from task completion but never defines a
    Badge entity — contract gap. The shape here is the minimum the client can
    render: a key it maps to a glyph, a label, and when it happened.
    """

    __tablename__ = "user_badges"
    __table_args__ = (
        UniqueConstraint("user_id", "badge_key", name="uq_user_badges_user_id_badge_key"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    badge_key: Mapped[str] = mapped_column(String(40), nullable=False)
    earned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    progress_current: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class ShopItem(Base, TimestampMixin):
    __tablename__ = "shop_items"

    key: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(60), nullable=False)
    description: Mapped[str | None] = mapped_column(String(200))
    price: Mapped[int] = mapped_column(Integer, nullable=False)
    consumable: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    position: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class Purchase(Base, TimestampMixin):
    """An audit row per purchase. Balances live on the user; this is the trail."""

    __tablename__ = "purchases"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    item_key: Mapped[str] = mapped_column(String(40), nullable=False)
    price_paid: Mapped[int] = mapped_column(Integer, nullable=False)


class InventoryItem(Base, TimestampMixin):
    """What a user currently holds.

    A count for consumables, 0/1 for permanent items — which is exactly what
    the contract's `owned` field means.
    """

    __tablename__ = "inventory_items"
    __table_args__ = (
        UniqueConstraint("user_id", "item_key", name="uq_inventory_items_user_id_item_key"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    item_key: Mapped[str] = mapped_column(String(40), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
