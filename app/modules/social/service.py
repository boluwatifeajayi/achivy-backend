"""The follow graph, blocks and nudges."""

import hashlib
import logging
from datetime import timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import utcnow
from app.core.errors import AppError, NotFound, RateLimited, ValidationFailed
from app.modules.social.models import Block, Follow, FollowRequest, Nudge
from app.modules.users.models import User, UserSettings

log = logging.getLogger(__name__)

MUTUAL_PREVIEW = 3
NUDGE_WINDOW_HOURS = 24


class NudgesDisabled(AppError):
    status_code = 403
    code = "nudges_disabled"
    message = "That person has nudges turned off."


async def is_following(session: AsyncSession, follower_id: str, followee_id: str) -> bool:
    result = await session.execute(
        select(Follow.id).where(
            Follow.follower_id == follower_id, Follow.followee_id == followee_id
        )
    )
    return result.scalar_one_or_none() is not None


async def following_ids(session: AsyncSession, user_id: str) -> list[str]:
    result = await session.execute(select(Follow.followee_id).where(Follow.follower_id == user_id))
    return list(result.scalars())


async def is_blocked_either_way(session: AsyncSession, a: str, b: str) -> bool:
    result = await session.execute(
        select(Block.id).where(
            or_(
                (Block.blocker_id == a) & (Block.blocked_id == b),
                (Block.blocker_id == b) & (Block.blocked_id == a),
            )
        )
    )
    return result.scalar_one_or_none() is not None


async def blocked_ids(session: AsyncSession, user_id: str) -> set[str]:
    """Everyone invisible to this user, in either direction."""
    result = await session.execute(
        select(Block.blocker_id, Block.blocked_id).where(
            or_(Block.blocker_id == user_id, Block.blocked_id == user_id)
        )
    )
    ids: set[str] = set()
    for blocker, blocked in result.all():
        ids.add(blocked if blocker == user_id else blocker)
    return ids


async def mutual_followers(
    session: AsyncSession, viewer_id: str, target_id: str
) -> tuple[list[User], int]:
    """People the viewer follows who also follow the target.

    Replaces the contract's pre-rendered "Followed by Priya and 6 others":
    prose cannot be pluralised, translated or made tappable.
    """
    mine = select(Follow.followee_id).where(Follow.follower_id == viewer_id)
    theirs = select(Follow.follower_id).where(Follow.followee_id == target_id)

    count_result = await session.execute(
        select(func.count()).select_from(
            select(Follow.followee_id)
            .where(Follow.follower_id == viewer_id, Follow.followee_id.in_(theirs))
            .subquery()
        )
    )
    total = int(count_result.scalar() or 0)

    preview = await session.execute(
        select(User)
        .where(User.id.in_(mine), User.id.in_(theirs))
        .order_by(User.name)
        .limit(MUTUAL_PREVIEW)
    )
    return list(preview.scalars()), total


async def follow(session: AsyncSession, viewer: User, target_id: str) -> dict:
    if target_id == viewer.id:
        raise ValidationFailed("You cannot follow yourself.")

    target = await session.get(User, target_id)
    if target is None or not target.is_active:
        raise NotFound("That person no longer exists.")
    if await is_blocked_either_way(session, viewer.id, target_id):
        raise NotFound("That person no longer exists.")

    if target.is_private:
        # A private account gets a request, not a follower.
        existing = await session.execute(
            select(FollowRequest).where(
                FollowRequest.requester_id == viewer.id, FollowRequest.target_id == target_id
            )
        )
        row = existing.scalar_one_or_none()
        if row is None:
            session.add(FollowRequest(requester_id=viewer.id, target_id=target_id))
        elif row.status != "pending":
            row.status = "pending"
            row.responded_at = None
        await session.flush()
        return {
            "following": False,
            "status": "requested",
            "follower_count": await follower_count(session, target_id),
        }

    try:
        session.add(Follow(follower_id=viewer.id, followee_id=target_id))
        await session.flush()
    except IntegrityError:
        await session.rollback()  # already following; idempotent by nature

    return {
        "following": True,
        "status": "following",
        "follower_count": await follower_count(session, target_id),
    }


async def unfollow(session: AsyncSession, viewer: User, target_id: str) -> dict:
    row = await session.execute(
        select(Follow).where(Follow.follower_id == viewer.id, Follow.followee_id == target_id)
    )
    follow_row = row.scalar_one_or_none()
    if follow_row is not None:
        await session.delete(follow_row)

    pending = await session.execute(
        select(FollowRequest).where(
            FollowRequest.requester_id == viewer.id,
            FollowRequest.target_id == target_id,
            FollowRequest.status == "pending",
        )
    )
    request = pending.scalar_one_or_none()
    if request is not None:
        await session.delete(request)

    await session.flush()
    return {
        "following": False,
        "status": "not_following",
        "follower_count": await follower_count(session, target_id),
    }


async def respond_to_request(
    session: AsyncSession, user: User, requester_id: str, accept: bool
) -> dict:
    row = await session.execute(
        select(FollowRequest).where(
            FollowRequest.requester_id == requester_id,
            FollowRequest.target_id == user.id,
            FollowRequest.status == "pending",
        )
    )
    request = row.scalar_one_or_none()
    if request is None:
        raise NotFound("That request no longer exists.")

    request.status = "accepted" if accept else "declined"
    request.responded_at = utcnow()
    if accept:
        session.add(Follow(follower_id=requester_id, followee_id=user.id))
    await session.flush()
    return {"status": request.status, "follower_count": await follower_count(session, user.id)}


async def pending_requests(session: AsyncSession, user: User) -> list[User]:
    result = await session.execute(
        select(User)
        .join(FollowRequest, FollowRequest.requester_id == User.id)
        .where(FollowRequest.target_id == user.id, FollowRequest.status == "pending")
        .order_by(FollowRequest.created_at.desc())
    )
    return list(result.scalars())


async def follower_count(session: AsyncSession, user_id: str) -> int:
    result = await session.execute(
        select(func.count()).select_from(Follow).where(Follow.followee_id == user_id)
    )
    return int(result.scalar() or 0)


async def block(session: AsyncSession, viewer: User, target_id: str) -> None:
    if target_id == viewer.id:
        raise ValidationFailed("You cannot block yourself.")
    if await session.get(User, target_id) is None:
        raise NotFound("That person no longer exists.")

    # Blocking severs the graph both ways; leaving a stale follow would keep
    # their posts in a feed the block was meant to clear.
    for a, b in ((viewer.id, target_id), (target_id, viewer.id)):
        row = await session.execute(
            select(Follow).where(Follow.follower_id == a, Follow.followee_id == b)
        )
        follow_row = row.scalar_one_or_none()
        if follow_row is not None:
            await session.delete(follow_row)

    existing = await session.execute(
        select(Block).where(Block.blocker_id == viewer.id, Block.blocked_id == target_id)
    )
    if existing.scalar_one_or_none() is None:
        session.add(Block(blocker_id=viewer.id, blocked_id=target_id))
    await session.flush()


async def unblock(session: AsyncSession, viewer: User, target_id: str) -> None:
    row = await session.execute(
        select(Block).where(Block.blocker_id == viewer.id, Block.blocked_id == target_id)
    )
    block_row = row.scalar_one_or_none()
    if block_row is not None:
        await session.delete(block_row)
        await session.flush()


async def search(session: AsyncSession, viewer: User, query: str, limit: int = 20) -> list[User]:
    if not query.strip():
        return []
    pattern = f"%{query.strip().lstrip('@').lower()}%"
    hidden = await blocked_ids(session, viewer.id)

    result = await session.execute(
        select(User)
        .where(
            User.deleted_at.is_(None),
            User.id != viewer.id,
            or_(func.lower(User.handle).like(pattern), func.lower(User.name).like(pattern)),
        )
        .order_by(User.handle)
        .limit(limit + len(hidden))
    )
    return [u for u in result.scalars() if u.id not in hidden][:limit]


def hash_identifier(value: str) -> str:
    """Must match what the client computes; the salt ships in the app binary,
    so it is obfuscation rather than a secret."""
    salted = f"{settings.contact_match_hash_salt}{value.strip().lower()}"
    return f"sha256:{hashlib.sha256(salted.encode()).hexdigest()}"


async def match_contacts(
    session: AsyncSession, viewer: User, phone_hashes: list[str], email_hashes: list[str]
) -> list[User]:
    """Hashed identifiers only, and unmatched hashes are never stored."""
    wanted = {h.strip() for h in [*phone_hashes, *email_hashes] if h.strip()}
    if not wanted:
        return []

    hidden = await blocked_ids(session, viewer.id)
    candidates = await session.execute(
        select(User, UserSettings)
        .join(UserSettings, UserSettings.user_id == User.id)
        .where(User.deleted_at.is_(None), User.id != viewer.id)
    )

    matched = []
    for user, prefs in candidates.all():
        if user.id in hidden:
            continue
        if hash_identifier(user.email) in wanted:
            matched.append(user)
            continue
        # Phone matching is opt-in: being in someone's contacts is not consent
        # to be found by it.
        if prefs.discoverable_by_phone and user.phone_number:
            if hash_identifier(user.phone_number) in wanted:
                matched.append(user)
    return matched


async def nudge(
    session: AsyncSession, viewer: User, target_id: str, tone: str, note: str | None
) -> User:
    target = await session.get(User, target_id)
    if target is None or not target.is_active:
        raise NotFound("That person no longer exists.")
    if await is_blocked_either_way(session, viewer.id, target_id):
        raise NotFound("That person no longer exists.")

    prefs = await session.get(UserSettings, target_id)
    if prefs is not None and not prefs.friends_can_nudge:
        raise NudgesDisabled()

    # One per recipient per day. Left open, this endpoint is a harassment vector.
    since = utcnow() - timedelta(hours=NUDGE_WINDOW_HOURS)
    recent = await session.execute(
        select(func.count())
        .select_from(Nudge)
        .where(
            Nudge.from_user_id == viewer.id,
            Nudge.to_user_id == target_id,
            Nudge.created_at >= since,
        )
    )
    if int(recent.scalar() or 0) >= 1:
        raise RateLimited(retry_after=NUDGE_WINDOW_HOURS * 3600)

    session.add(Nudge(from_user_id=viewer.id, to_user_id=target_id, tone=tone, note=note))
    await session.flush()
    return target
