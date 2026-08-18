from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, TimestampMixin
from app.core.security import new_id


class Post(Base, TimestampMixin):
    """A completed task shared to the feed.

    Created by task completion in phase 4; read, liked and commented on in
    phase 7. Counters are denormalised because the feed reads them on every
    card and must not aggregate per row.
    """

    __tablename__ = "posts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    author_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    task_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("tasks.id", ondelete="SET NULL"), index=True
    )

    caption: Mapped[str | None] = mapped_column(String(280))
    category: Mapped[str] = mapped_column(String(20), nullable=False)
    audience: Mapped[str] = mapped_column(String(20), default="friends", nullable=False)

    photo_url: Mapped[str | None] = mapped_column(Text)
    photo_blurhash: Mapped[str | None] = mapped_column(String(60))

    # The "Day 41" byline: the streak as it stood when this was posted, not as
    # it stands now. A byline that changes retroactively would be a lie.
    author_streak: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    xp: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    climb_id: Mapped[str | None] = mapped_column(String(36))

    like_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    comment_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
