from datetime import date

from sqlalchemy import Date, ForeignKey, String, UniqueConstraint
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
