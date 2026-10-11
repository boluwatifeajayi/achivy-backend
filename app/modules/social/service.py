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
from app.core.events import bus
from app.modules.social.models import Block, Follow, FollowRequest, Nudge, UserReport
from app.modules.users.models import User, UserSettings

log = logging.getLogger(__name__)

MUTUAL_PREVIEW = 3
PROOF_PREVIEW = 3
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
        await bus.emit("user.followed", session=session, target_id=target_id, actor_id=viewer.id)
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


async def following_count(session: AsyncSession, user_id: str) -> int:
    result = await session.execute(
        select(func.count()).select_from(Follow).where(Follow.follower_id == user_id)
    )
    return int(result.scalar() or 0)


async def followers(session: AsyncSession, target_id: str, limit: int = 50) -> list[User]:
    hidden = await blocked_ids(session, target_id)
    result = await session.execute(
        select(User)
        .join(Follow, Follow.follower_id == User.id)
        .where(Follow.followee_id == target_id, User.deleted_at.is_(None))
        .order_by(Follow.created_at)
        .limit(limit + len(hidden))
    )
    return [u for u in result.scalars() if u.id not in hidden][:limit]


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


async def blocked_users(session: AsyncSession, viewer: User) -> list[User]:
    """People *you* blocked — not people who blocked you, who must never learn
    that they were. Newest block first."""
    result = await session.execute(
        select(User)
        .join(Block, Block.blocked_id == User.id)
        .where(Block.blocker_id == viewer.id, User.deleted_at.is_(None))
        .order_by(Block.created_at.desc())
    )
    return list(result.scalars())


async def report_user(session: AsyncSession, viewer: User, target_id: str, reason: str) -> None:
    if target_id == viewer.id:
        raise ValidationFailed("You cannot report yourself.")
    if await session.get(User, target_id) is None:
        raise NotFound("That person no longer exists.")
    session.add(UserReport(reporter_id=viewer.id, reported_id=target_id, reason=reason.strip()))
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


async def suggested(session: AsyncSession, viewer: User, limit: int = 20) -> list[User]:
    """Cold-start "who to follow" for an empty feed — no query required, unlike
    `search`. No stronger ranking signal (mutuals, activity) exists yet;
    newest-members-first is deliberately the simplest thing that works.

    New endpoint, not yet in API-CONTRACT.md's "Friends & nudges" section as
    written by hand — added alongside this. See TASKS.md: unverified.
    """
    hidden = await blocked_ids(session, viewer.id)
    followed = set(await following_ids(session, viewer.id))
    # A pending request is already a decision. Suggesting that person again
    # offers a Follow button that does nothing new and wastes a slot.
    pending = set(
        (
            await session.execute(
                select(FollowRequest.target_id).where(
                    FollowRequest.requester_id == viewer.id,
                    FollowRequest.status == "pending",
                )
            )
        ).scalars()
    )
    excluded = hidden | followed | pending

    result = await session.execute(
        select(User)
        .where(User.deleted_at.is_(None), User.id != viewer.id)
        .order_by(User.created_at.desc())
        .limit(limit + len(excluded))
    )
    return [u for u in result.scalars() if u.id not in excluded][:limit]


async def following(session: AsyncSession, user_id: str, limit: int = 100) -> list[User]:
    """People this user follows — for pickers (climb partner, task share)
    that want a friend list up front instead of forcing a search, and for the
    following list on any profile.

    New endpoint, not yet in API-CONTRACT.md. See TASKS.md: unverified.
    """
    ids = await following_ids(session, user_id)
    if not ids:
        return []
    hidden = await blocked_ids(session, user_id)
    result = await session.execute(
        select(User)
        .where(User.id.in_(ids), User.deleted_at.is_(None))
        .order_by(User.name)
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
    await bus.emit("user.nudged", session=session, target_id=target_id, actor_id=viewer.id)
    return target


async def visible_user(session: AsyncSession, viewer: User, target_id: str) -> User:
    """The target of a profile-scoped read, or 404.

    Every endpoint hanging off /users/{id} has to answer the same two
    questions before it reads anything, and they have to answer them the same
    way — a profile that 404s while its posts endpoint 200s leaks exactly what
    the block was meant to hide.
    """
    target = await session.get(User, target_id)
    if target is None or not target.is_active:
        raise NotFound("That person no longer exists.")
    if await is_blocked_either_way(session, viewer.id, target_id):
        # Mutual invisibility means "does not exist", not "you are blocked".
        raise NotFound("That person no longer exists.")
    return target


async def profile(session: AsyncSession, viewer: User, target_id: str) -> dict:
    """A friend's profile plus the relationship context the screen shows."""
    target = await visible_user(session, viewer, target_id)

    from app.modules.feed.models import Post
    from app.modules.tasks.models import Task, TaskCompletion

    following = await is_following(session, viewer.id, target_id)
    follows_you = await is_following(session, target_id, viewer.id)

    last = await session.execute(
        select(func.max(TaskCompletion.completed_at)).where(
            TaskCompletion.user_id == target_id, TaskCompletion.reversed_at.is_(None)
        )
    )
    last_completion = last.scalar()
    quiet_days = (utcnow() - last_completion).days if last_completion is not None else None

    shared = await session.execute(
        select(Task).where(
            Task.user_id == viewer.id,
            Task.shared_with_user_id == target_id,
            Task.completed.is_(False),
        )
    )
    shared_task = shared.scalars().first()

    # A preview strip, not the gallery: three thumbnails that arrive with the
    # profile payload so the grid has something to paint before its own first
    # page lands. GET /users/{id}/posts?filter=proof is the paginated one.
    proof = await session.execute(
        select(Post)
        .where(Post.author_id == target_id, Post.photo_url.is_not(None), Post.deleted_at.is_(None))
        .order_by(Post.created_at.desc())
        .limit(PROOF_PREVIEW)
    )
    recent_proof = [
        {"post_id": p.id, "url": p.photo_url, "blurhash": p.photo_blurhash} for p in proof.scalars()
    ]

    return {
        "user": target,
        "following": following,
        "follows_you": follows_you,
        "shared_task": (
            {"id": shared_task.id, "title": shared_task.title} if shared_task else None
        ),
        "quiet_days": quiet_days,
        # Gates the nudge affordance: a streak is at risk once a day has passed
        # with nothing done.
        "streak_at_risk": bool(target.streak > 0 and (quiet_days or 0) >= 1),
        "recent_proof": recent_proof,
        "follower_count": await follower_count(session, target_id),
        "following_count": await following_count(session, target_id),
    }


async def nudge_with_side_effects(
    session: AsyncSession, viewer: User, target_id: str, tone: str, note: str | None
) -> dict:
    from datetime import timedelta as _timedelta

    from app.core import gamification
    from app.core.timezones import local_today
    from app.modules.tasks.enums import CategoryKey
    from app.modules.tasks.models import Task

    target = await nudge(session, viewer, target_id, tone, note)

    task = None
    if tone == "join":
        # "join" creates a shared task on BOTH lists for tomorrow. One row per
        # person: completing yours does not complete theirs.
        title = f"Together with {viewer.name.split(' ')[0]}"
        xp = gamification.base_xp_for(CategoryKey.social, False)
        for owner, partner, label in (
            (viewer, target, f"Together with {target.name.split(' ')[0]}"),
            (target, viewer, title),
        ):
            row = Task(
                user_id=owner.id,
                title=label,
                category=CategoryKey.social.value,
                xp=xp,
                scheduled_on=local_today(owner.timezone) + _timedelta(days=1),
                all_day=True,
                shared_with_user_id=partner.id,
            )
            session.add(row)
            if owner.id == viewer.id:
                task = row
        await session.flush()

    return {"target": target, "task": task}
