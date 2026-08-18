"""Idempotency keys, stored in Postgres.

The contract requires that replaying a key within 24 hours returns the original
response without re-applying the effect — a flaky subway connection must not
double-charge coins. Postgres rather than Redis because this has to survive a
restart, which makes it the durable choice as well as the free one.
"""

import asyncio
from datetime import datetime, timedelta

from sqlalchemy import JSON, DateTime, Integer, String, UniqueConstraint
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.core.config import settings
from app.core.database import Base, TimestampMixin, utcnow
from app.core.errors import AppError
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


# A row is claimed before the work starts, so a concurrent duplicate finds it
# rather than racing to do the work twice. status_code 0 marks "in progress".
IN_PROGRESS = 0
WAIT_ATTEMPTS = 20
WAIT_SECONDS = 0.05


class RequestInProgress(AppError):
    status_code = 409
    code = "request_in_progress"
    message = "That request is still being processed. Try again in a moment."


class Idempotent:
    """Two-phase idempotency.

    Recording the response only at the end leaves a window: two retries sent
    together both find nothing stored, both do the work, and the loser gets an
    error for something that actually succeeded. Claiming the key first closes
    it — the second request waits for the first to finish and returns its
    response, which is what the client asked for by sending the header.

    Without a key, every method is a no-op.
    """

    def __init__(self, session: AsyncSession, user_id: str, key: str | None, endpoint: str):
        self.session = session
        self.user_id = user_id
        self.key = key
        self.endpoint = endpoint
        self._claimed = False

    async def existing_response(self) -> tuple[dict, int] | None:
        """Returns a finished response, waiting briefly for one in flight."""
        if not self.key:
            return None

        for _ in range(WAIT_ATTEMPTS):
            row = await find_replay(self.session, self.user_id, self.key)
            if row is None:
                return None
            if row.status_code != IN_PROGRESS:
                return row.response, row.status_code
            # Someone else is mid-flight. Their commit will make the answer
            # visible; a new transaction is needed to see it.
            await self.session.rollback()
            await asyncio.sleep(WAIT_SECONDS)

        raise RequestInProgress()

    async def claim(self) -> None:
        """Reserve the key. Raises RequestInProgress if another request won."""
        if not self.key:
            return
        try:
            self.session.add(
                IdempotencyKey(
                    user_id=self.user_id,
                    key=self.key,
                    endpoint=self.endpoint,
                    status_code=IN_PROGRESS,
                    response={},
                    expires_at=utcnow() + timedelta(hours=settings.idempotency_ttl_hours),
                )
            )
            # Committed immediately and on its own: the claim has to be visible
            # to other requests before the work begins.
            await self.session.commit()
            self._claimed = True
        except IntegrityError:
            await self.session.rollback()
            raise RequestInProgress() from None

    async def finish(self, status_code: int, body: dict) -> None:
        if not self._claimed:
            return
        row = await find_replay(self.session, self.user_id, self.key)
        if row is not None:
            row.status_code = status_code
            row.response = body
            await self.session.flush()

    async def abandon(self) -> None:
        """Release the claim so a genuine retry is not stuck behind a failure."""
        if not self._claimed:
            return
        try:
            row = await find_replay(self.session, self.user_id, self.key)
            if row is not None and row.status_code == IN_PROGRESS:
                await self.session.delete(row)
                await self.session.commit()
        except Exception:  # pragma: no cover - best effort during unwinding
            await self.session.rollback()
