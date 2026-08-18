"""Shared FastAPI dependencies."""

from typing import Annotated

from fastapi import Depends, Header, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.errors import RateLimited, TokenInvalid
from app.core.security import decode_access_token
from app.modules.users.models import User

DbSession = Annotated[AsyncSession, Depends(get_session)]


async def get_current_user(
    session: DbSession,
    authorization: Annotated[str | None, Header()] = None,
) -> User:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise TokenInvalid("Missing bearer token.")

    user_id = decode_access_token(authorization.split(" ", 1)[1].strip())
    user = await session.get(User, user_id)
    if user is None or not user.is_active:
        raise TokenInvalid("That account is no longer available.")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


async def get_user_by_handle(session: AsyncSession, handle: str) -> User | None:
    result = await session.execute(select(User).where(User.handle == handle.lower()))
    return result.scalar_one_or_none()


async def get_user_by_email(session: AsyncSession, email: str) -> User | None:
    result = await session.execute(select(User).where(User.email == email.lower()))
    return result.scalar_one_or_none()


def client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


async def rate_limit(bucket: str, identity: str, limit: int, window_seconds: int) -> None:
    """Fixed-window counter in the in-process cache.

    With Cloud Run pinned to one or two instances the worst case is a user
    getting 2x the limit, which is an acceptable trade for not paying for
    Redis. Swap CACHE_BACKEND to redis and this becomes exact.
    """
    from app.adapters.cache import get_cache
    from app.core.config import settings

    if not settings.rate_limit_enabled:
        return

    count = await get_cache().incr(f"rl:{bucket}:{identity}", window_seconds)
    if count > limit:
        raise RateLimited(retry_after=window_seconds)
