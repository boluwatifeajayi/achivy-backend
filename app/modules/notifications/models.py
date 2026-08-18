from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, TimestampMixin
from app.core.security import new_id


class Notification(Base, TimestampMixin):
    """Structured, never pre-rendered.

    The server owns the facts — who did what, to which thing — and the client
    owns the sentence, the icon and the colour. Sending rendered strings means
    shipping a server release to fix a typo, and makes translation impossible.
    """

    __tablename__ = "notifications"
    __table_args__ = (
        Index("ix_notifications_user_id_latest_at", "user_id", "latest_at"),
        # The collapse key: five likes on one post is one row, not five.
        UniqueConstraint(
            "user_id",
            "type",
            "target_type",
            "target_id",
            "collapse_bucket",
            name="uq_notifications_collapse",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    type: Mapped[str] = mapped_column(String(40), nullable=False)

    target_type: Mapped[str] = mapped_column(String(20), nullable=False)
    target_id: Mapped[str] = mapped_column(String(60), nullable=False)
    target_title: Mapped[str | None] = mapped_column(String(160))

    # Collapsing forever would merge today's likes into last month's row, so
    # the bucket bounds it to a day.
    collapse_bucket: Mapped[str] = mapped_column(String(20), nullable=False)

    actor_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    latest_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class NotificationActor(Base, TimestampMixin):
    __tablename__ = "notification_actors"
    __table_args__ = (
        UniqueConstraint(
            "notification_id", "user_id", name="uq_notification_actors_notification_id_user_id"
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    notification_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("notifications.id", ondelete="CASCADE"), index=True, nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
