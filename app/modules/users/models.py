from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base, TimestampMixin
from app.core.security import new_id


class User(Base, TimestampMixin):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)

    email: Mapped[str] = mapped_column(String(320), unique=True, index=True, nullable=False)
    handle: Mapped[str] = mapped_column(String(30), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    password_hash: Mapped[str | None] = mapped_column(String(255))  # null for OAuth-only accounts

    bio: Mapped[str | None] = mapped_column(String(160))
    avatar_url: Mapped[str | None] = mapped_column(Text)
    avatar_blurhash: Mapped[str | None] = mapped_column(String(60))
    avatar_tint: Mapped[str | None] = mapped_column(String(9))
    phone_number: Mapped[str | None] = mapped_column(String(32))

    # Streaks are day-based in the user's own zone; deriving the day from UTC
    # breaks every streak west of Greenwich after local midnight.
    timezone: Mapped[str] = mapped_column(String(64), default="UTC", nullable=False)

    level: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    xp: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    coins: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    streak: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    best_streak: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    goals_completed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    is_private: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    agreed_to_terms_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # DELETE /account soft-deletes now and hard-deletes after 30 days.
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    purge_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)

    settings: Mapped["UserSettings"] = relationship(
        back_populates="user", uselist=False, cascade="all, delete-orphan", lazy="selectin"
    )

    @property
    def is_active(self) -> bool:
        return self.deleted_at is None


class UserSettings(Base, TimestampMixin):
    __tablename__ = "user_settings"

    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )

    # notifications
    push_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    nudges: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    comments_and_reactions: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    friend_activity: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    weekly_recap: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    # privacy
    private_account: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    show_streak_on_profile: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    friends_can_nudge: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    share_proof_to_feed: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    discoverable_by_phone: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    user: Mapped[User] = relationship(back_populates="settings")


class HandleChange(Base, TimestampMixin):
    """Audit trail behind the "twice per 30 days" limit on handle changes.

    A counter on the user row would be simpler and wrong: the limit is a
    rolling window, so we need the timestamps, not a total.
    """

    __tablename__ = "handle_changes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    from_handle: Mapped[str] = mapped_column(String(30), nullable=False)
    to_handle: Mapped[str] = mapped_column(String(30), nullable=False)


class PushToken(Base, TimestampMixin):
    """Registered device tokens. Nothing sends to them yet — PUSH_BACKEND is
    'console' until there is a real device build."""

    __tablename__ = "push_tokens"
    __table_args__ = (UniqueConstraint("token", name="uq_push_tokens_token"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    token: Mapped[str] = mapped_column(String(255), nullable=False)
    platform: Mapped[str] = mapped_column(String(10), nullable=False)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
