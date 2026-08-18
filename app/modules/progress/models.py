from datetime import date, datetime

from sqlalchemy import (
    JSON,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, TimestampMixin
from app.core.security import new_id


class StreakDay(Base, TimestampMixin):
    """One row per local day the user kept their streak.

    Deriving the streak from completions alone would work until freezes exist:
    a frozen day has no completion but must still count. Storing the day with
    its source keeps both cases in one place, and makes GET /streak's week grid
    a single query.
    """

    __tablename__ = "streak_days"
    __table_args__ = (
        UniqueConstraint("user_id", "local_date", name="uq_streak_days_user_id_local_date"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    local_date: Mapped[date] = mapped_column(Date, nullable=False)
    source: Mapped[str] = mapped_column(String(20), default="completion", nullable=False)


class LeagueSeason(Base, TimestampMixin):
    """One week of one tier's leaderboard."""

    __tablename__ = "league_seasons"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tier: Mapped[int] = mapped_column(Integer, default=0, nullable=False, index=True)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    member_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class LeagueEntry(Base, TimestampMixin):
    __tablename__ = "league_entries"
    __table_args__ = (
        UniqueConstraint("season_id", "user_id", name="uq_league_entries_season_id_user_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    season_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("league_seasons.id", ondelete="CASCADE"), index=True, nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    # Filled in at rollover. XP is summed from completions on read, so a
    # reversed completion cannot leave a stale total behind.
    final_rank: Mapped[int | None] = mapped_column(Integer)
    outcome: Mapped[str | None] = mapped_column(String(20))


class WeeklyRecap(Base, TimestampMixin):
    """The Sunday wrap. Memoised once the week is over, since a finished week
    cannot change."""

    __tablename__ = "weekly_recaps"
    __table_args__ = (UniqueConstraint("user_id", "week", name="uq_weekly_recaps_user_id_week"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    week: Mapped[str] = mapped_column(String(10), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)


class StreakFreeze(Base, TimestampMixin):
    """An armed protection for one upcoming missed day.

    Armed rather than automatic: a protection that spends itself silently reads
    as a bug the first time a user notices, and the shop sells it as a
    deliberate act.
    """

    __tablename__ = "streak_freezes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    armed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    consumed_for: Mapped[date | None] = mapped_column(Date)
