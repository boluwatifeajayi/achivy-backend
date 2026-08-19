from datetime import date

from sqlalchemy import Boolean, Date, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, TimestampMixin
from app.core.security import new_id


class Group(Base, TimestampMixin):
    """Editorial groups. The id is a stable slug the client already deep-links
    to (morning-club), not a generated uuid."""

    __tablename__ = "groups"

    id: Mapped[str] = mapped_column(String(60), primary_key=True)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    icon_key: Mapped[str] = mapped_column(String(30), default="circle", nullable=False)
    # Denormalised: every discover row shows it, and counting members per row
    # would make the list quadratic.
    member_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_public: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # Null for the editorial seed groups. SET NULL (not CASCADE) on delete —
    # a user-created group outlives its creator's account, same as a post.
    owner_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), index=True, nullable=True
    )


class GroupMember(Base, TimestampMixin):
    __tablename__ = "group_members"
    __table_args__ = (
        UniqueConstraint("group_id", "user_id", name="uq_group_members_group_id_user_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    group_id: Mapped[str] = mapped_column(
        String(60), ForeignKey("groups.id", ondelete="CASCADE"), index=True, nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    role: Mapped[str] = mapped_column(String(20), default="member", nullable=False)


class GroupGoal(Base, TimestampMixin):
    """This week's shared target.

    `metric` is how `done` is counted. The mock's "tasks before 9am" needs a
    predicate, not just a count, so `metric_param` carries the hour — the rest
    of the vocabulary is a product decision.
    """

    __tablename__ = "group_goals"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    group_id: Mapped[str] = mapped_column(
        String(60), ForeignKey("groups.id", ondelete="CASCADE"), index=True, nullable=False
    )
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    target: Mapped[int] = mapped_column(Integer, nullable=False)
    metric: Mapped[str] = mapped_column(String(40), default="completions", nullable=False)
    metric_param: Mapped[int | None] = mapped_column(Integer)
    week_start: Mapped[date | None] = mapped_column(Date)
