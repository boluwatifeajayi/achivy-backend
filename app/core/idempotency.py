"""Idempotency keys, stored in Postgres.

The contract requires that replaying a key within 24 hours returns the original
response without re-applying the effect — a flaky subway connection must not
double-charge coins. Postgres rather than Redis because this has to survive a
restart, which makes it the durable choice as well as the free one.
"""

from datetime import datetime, timedelta

from sqlalchemy import JSON, DateTime, Integer, String, UniqueConstraint
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.core.config import settings
from app.core.database import Base, TimestampMixin, utcnow
from app.core.security import new_id


class IdempotencyKey(Base, TimestampMixin):
    __tablename__ = "idempotency_keys"
    __table_args__ = (UniqueConstraint("user_id", "key", name="uq_idempotency_keys_user_id_key"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(String(36), index=True, nullable=False)
    key: Mapped[str] = mapped_column(String(255), nullable=False)
    endpoint: Mapped[str] = mapped_column(String(120), nullable=False)
    status_code: Mapped[int] = mapped_column(Integer, nullable=False)
    response: Mapped[dict] = mapped_column(JSON, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), index=True, nullable=False
    )


async def find_replay(session: AsyncSession, user_id: str, key: str) -> IdempotencyKey | None:
    from sqlalchemy import select

    result = await session.execute(
        select(IdempotencyKey).where(
            IdempotencyKey.user_id == user_id,
            IdempotencyKey.key == key,
            IdempotencyKey.expires_at > utcnow(),
        )
    )
    return result.scalar_one_or_none()


async def record(
    session: AsyncSession, user_id: str, key: str, endpoint: str, status_code: int, response: dict
) -> None:
    session.add(
        IdempotencyKey(
            user_id=user_id,
            key=key,
            endpoint=endpoint,
            status_code=status_code,
            response=response,
            expires_at=utcnow() + timedelta(hours=settings.idempotency_ttl_hours),
        )
    )
    await session.flush()
