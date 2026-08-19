from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, TimestampMixin
from app.core.security import new_id


class Climb(Base, TimestampMixin):
    """A long-running goal that tasks feed into."""

    __tablename__ = "climbs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    owner_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )

    title: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(20), nullable=False)

    measure: Mapped[str] = mapped_column(String(20), default="count", nullable=False)
    # Denormalised sum of every session. Kept in step on write so a list of
    # climbs does not aggregate per row.
    current: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    target: Mapped[int] = mapped_column(Integer, nullable=False)
    unit: Mapped[str] = mapped_column(String(30), default="sessions", nullable=False)

    visibility: Mapped[str] = mapped_column(String(20), default="friends", nullable=False)
    finish_by: Mapped[date | None] = mapped_column(Date)

    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # Set only when visibility == "group". Membership is read live from
    # group_members at request time (same as the group's own weekly goal),
    # not copied into climb_partners — so who can contribute always matches
    # who is currently in the group, with no separate invite/accept step.
    group_id: Mapped[str | None] = mapped_column(String(60), index=True)


class ClimbMilestone(Base, TimestampMixin):
    __tablename__ = "climb_milestones"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    climb_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("climbs.id", ondelete="CASCADE"), index=True, nullable=False
    )
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    position: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    at_value: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    done: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ClimbSession(Base, TimestampMixin):
    """Every increment, whether logged directly or produced by a task.

    One source of truth: `mine` and `theirs` on a shared climb are sums over
    this table, so they cannot drift from `current`.
    """

    __tablename__ = "climb_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    climb_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("climbs.id", ondelete="CASCADE"), index=True, nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    amount: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    note: Mapped[str | None] = mapped_column(String(280))
    media_id: Mapped[str | None] = mapped_column(String(36))
    source: Mapped[str] = mapped_column(String(20), default="session", nullable=False)
    task_id: Mapped[str | None] = mapped_column(String(36), index=True)
    logged_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ClimbPartner(Base, TimestampMixin):
    """A partner climb is an invitation, not a fait accompli.

    The climb exists for its creator immediately with theirs = 0; the partner's
    contributions only count once they accept.
    """

    __tablename__ = "climb_partners"
    __table_args__ = (
        UniqueConstraint("climb_id", "user_id", name="uq_climb_partners_climb_id_user_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    climb_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("climbs.id", ondelete="CASCADE"), index=True, nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    status: Mapped[str] = mapped_column(String(20), default="invited", nullable=False)
    responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ClimbWatcher(Base, TimestampMixin):
    """People notified when you log — and when you go quiet."""

    __tablename__ = "climb_watchers"
    __table_args__ = (
        UniqueConstraint("climb_id", "user_id", name="uq_climb_watchers_climb_id_user_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    climb_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("climbs.id", ondelete="CASCADE"), index=True, nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
