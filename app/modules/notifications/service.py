"""Notifications: recording, collapsing and reading them."""

import logging
from datetime import datetime

from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import utcnow
from app.core.pagination import decode_cursor, encode_cursor
from app.modules.notifications.models import Notification, NotificationActor
from app.modules.users.models import User

log = logging.getLogger(__name__)

ACTOR_PREVIEW = 3

# Which notification setting gates each type. Types absent from this map are
# about the user's own account and are always delivered.
TOGGLE_FOR_TYPE = {
    "friend_completed": "friend_activity",
    "new_follower": "friend_activity",
    "group_goal_met": "friend_activity",
    "climb_partner_logged": "friend_activity",
    "climb_invite": "friend_activity",
    "post_comment": "comments_and_reactions",
    "post_reaction": "comments_and_reactions",
    "nudge_received": "nudges",
}


def _bucket(moment: datetime) -> str:
    """Collapse within a day. Without a bound, today's likes would merge into
    a row from last month and resurface it at the top of the list."""
    return moment.date().isoformat()


async def notify(
    session: AsyncSession,
    *,
    recipient_id: str,
    actor_id: str | None,
    type_: str,
    target_type: str,
    target_id: str,
    target_title: str | None = None,
) -> Notification | None:
    """Record one notification, collapsing repeats.

    Five likes on one post is one row with five actors, not five rows.
    """
    if actor_id == recipient_id:
        # Nobody needs telling about their own action.
        return None

    now = utcnow()
    bucket = _bucket(now)

    existing = await session.execute(
        select(Notification).where(
            Notification.user_id == recipient_id,
            Notification.type == type_,
            Notification.target_type == target_type,
            Notification.target_id == target_id,
            Notification.collapse_bucket == bucket,
        )
    )
    notification = existing.scalar_one_or_none()
    is_new = notification is None

    if notification is None:
        notification = Notification(
            user_id=recipient_id,
            type=type_,
            target_type=target_type,
            target_id=target_id,
            target_title=target_title,
            collapse_bucket=bucket,
            latest_at=now,
            actor_count=0,
        )
        session.add(notification)
        try:
            await session.flush()
        except IntegrityError:  # pragma: no cover - concurrent duplicate
            await session.rollback()
            is_new = False
            existing = await session.execute(
                select(Notification).where(
                    Notification.user_id == recipient_id,
                    Notification.type == type_,
                    Notification.target_type == target_type,
                    Notification.target_id == target_id,
                    Notification.collapse_bucket == bucket,
                )
            )
            notification = existing.scalar_one()
    else:
        notification.latest_at = now
        # New activity makes a read row unread again; that is the point of it.
        notification.read_at = None
        if target_title:
            notification.target_title = target_title

    if actor_id:
        already = await session.execute(
            select(NotificationActor.id).where(
                NotificationActor.notification_id == notification.id,
                NotificationActor.user_id == actor_id,
            )
        )
        if already.scalar_one_or_none() is None:
            session.add(NotificationActor(notification_id=notification.id, user_id=actor_id))
            notification.actor_count += 1

    await session.flush()
    # Transient, not a mapped column: whether this call created the row or
    # collapsed into an existing one. created_at/latest_at can't answer that
    # reliably — one is the DB server's clock, the other is this process's,
    # and they are never exactly equal.
    notification.is_new = is_new
    return notification


async def unread_count(session: AsyncSession, user_id: str) -> int:
    result = await session.execute(
        select(func.count())
        .select_from(Notification)
        .where(Notification.user_id == user_id, Notification.read_at.is_(None))
    )
    return int(result.scalar() or 0)


async def page(session: AsyncSession, user: User, cursor: str | None, limit: int) -> dict:
    conditions = [Notification.user_id == user.id]
    after = decode_cursor(cursor)
    if after is not None:
        latest_at, notification_id = after
        conditions.append(
            or_(
                Notification.latest_at < latest_at,
                and_(Notification.latest_at == latest_at, Notification.id < notification_id),
            )
        )

    rows = list(
        (
            await session.execute(
                select(Notification)
                .where(*conditions)
                .order_by(Notification.latest_at.desc(), Notification.id.desc())
                .limit(limit + 1)
            )
        ).scalars()
    )
    has_more = len(rows) > limit
    rows = rows[:limit]

    actors_by_notification: dict[str, list[User]] = {}
    if rows:
        actor_rows = (
            await session.execute(
                select(NotificationActor.notification_id, User)
                .join(User, User.id == NotificationActor.user_id)
                .where(NotificationActor.notification_id.in_([n.id for n in rows]))
                .order_by(NotificationActor.created_at.desc())
            )
        ).all()
        for notification_id, actor in actor_rows:
            bucket = actors_by_notification.setdefault(notification_id, [])
            if len(bucket) < ACTOR_PREVIEW:
                bucket.append(actor)

    return {
        "rows": rows,
        "actors": actors_by_notification,
        "unread_count": await unread_count(session, user.id),
        "next_cursor": (
            encode_cursor(rows[-1].latest_at, rows[-1].id) if has_more and rows else None
        ),
    }


async def mark_read(session: AsyncSession, user: User, ids: list[str], all_: bool) -> int:
    conditions = [Notification.user_id == user.id, Notification.read_at.is_(None)]
    if not all_:
        if not ids:
            return await unread_count(session, user.id)
        conditions.append(Notification.id.in_(ids))

    rows = (await session.execute(select(Notification).where(*conditions))).scalars()
    now = utcnow()
    for row in rows:
        row.read_at = now
    await session.flush()
    return await unread_count(session, user.id)
