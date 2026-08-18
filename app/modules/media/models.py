from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, TimestampMixin
from app.core.security import new_id


class MediaObject(Base, TimestampMixin):
    """Every uploaded object, so orphans can be swept.

    The client uploads on pick and saves later; anything still unattached after
    an hour is rubbish and gets deleted. A GCS lifecycle rule on tmp/ is the
    backstop if this job ever stops running.
    """

    __tablename__ = "media_objects"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    owner_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    kind: Mapped[str] = mapped_column(String(20), nullable=False)  # avatar | proof
    path: Mapped[str] = mapped_column(Text, nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    blurhash: Mapped[str | None] = mapped_column(String(60))
    width: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    height: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    bytes_size: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    attached: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    attached_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
