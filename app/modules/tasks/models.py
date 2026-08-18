from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, TimestampMixin
from app.core.security import new_id


class Task(Base, TimestampMixin):
    """One item on someone's Today list."""

    __tablename__ = "tasks"
    __table_args__ = (
        # The Today query: one user, one local day, ordered.
        Index("ix_tasks_user_id_scheduled_on", "user_id", "scheduled_on"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )

    title: Mapped[str] = mapped_column(String(120), nullable=False)
    category: Mapped[str] = mapped_column(String(20), nullable=False)
    xp: Mapped[int] = mapped_column(Integer, nullable=False)

    # Which local day this belongs to. The contract has only dueAt, which is
    # null for "Anytime" tasks and therefore cannot answer "which day is this
    # on?" — so the day is stored explicitly. Contract gap.
    scheduled_on: Mapped[date] = mapped_column(Date, nullable=False)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    all_day: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    completed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    requires_proof: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    share_to_feed: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    climb_id: Mapped[str | None] = mapped_column(String(36), index=True)
    # "Gym with Theo": one row per person, so completing yours does not
    # complete theirs. This just links the two rows for display.
    shared_with_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL")
    )


class TaskCompletion(Base, TimestampMixin):
    """An audit row per completion.

    Task.completed answers "is it done"; this answers "what did it award", which
    is what uncomplete has to reverse and what the streak history is built from.
    """

    __tablename__ = "task_completions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    task_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tasks.id", ondelete="CASCADE"), index=True, nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )

    completed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    local_date: Mapped[date] = mapped_column(Date, index=True, nullable=False)

    xp_awarded: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    coins_awarded: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    combo_multiplier: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    media_id: Mapped[str | None] = mapped_column(String(36))
    post_id: Mapped[str | None] = mapped_column(String(36))
    reversed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
