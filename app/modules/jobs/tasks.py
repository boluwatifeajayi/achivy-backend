"""The individual background jobs.

Each returns a small dict of counters, which the dispatcher aggregates. They
are all safe to run twice: a job that cannot be retried is a job that fails
permanently the first time the network hiccups.
"""

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.storage import get_storage
from app.core.config import settings
from app.core.database import utcnow
from app.core.idempotency import IdempotencyKey
from app.core.timezones import local_decimal_hour, local_hour_of, local_today
from app.modules.feed.models import Post
from app.modules.media.models import MediaObject
from app.modules.notifications import copy as phrasing
from app.modules.notifications import push as push_service
from app.modules.notifications import service as notifications
from app.modules.progress.league import close_due_seasons
from app.modules.progress.service import has_streak_day
from app.modules.tasks.models import Task, TaskCompletion
from app.modules.users.models import User

log = logging.getLogger(__name__)

STREAK_RISK_BATCH = 500
MORNING_NUDGE_BATCH = 500
PENDING_REMINDER_BATCH = 500


async def streak_at_risk(session: AsyncSession, now: datetime | None = None) -> dict:
    """Nudge people whose streak dies at local midnight.

    Three rules keep this from feeling like nagging: only in the user's own
    evening, only if they have a streak to lose, and never to someone who has
    already done something today.
    """
    now = now or datetime.now(UTC)
    candidates = list(
        (
            await session.execute(
                select(User)
                .where(User.deleted_at.is_(None), User.streak > 0)
                .limit(STREAK_RISK_BATCH)
            )
        ).scalars()
    )

    notified = 0
    for user in candidates:
        if local_hour_of(now, user.timezone) != settings.streak_risk_push_local_hour:
            continue

        today = local_today(user.timezone, now)
        if await has_streak_day(session, user.id, today):
            continue  # already safe today

        notification = await notifications.notify(
            session,
            recipient_id=user.id,
            actor_id=None,
            type_="streak_at_risk",
            target_type="streak",
            target_id=user.id,
            target_title=str(user.streak),
        )
        if notification is None:
            continue

        # notify() collapses per day, so an existing row means we already sent
        # one. That is the once-a-day cap, without a second counter to keep.
        if notification.is_new:
            await push_service.dispatch(
                session,
                notification,
                title=f"Your {user.streak} day streak ends at midnight",
                body="One task keeps it alive.",
            )
            notified += 1

    return {"candidates": len(candidates), "notified": notified}


async def morning_nudge(session: AsyncSession, now: datetime | None = None) -> dict:
    """Nine in the morning, wherever they are, if today's list is empty.

    Three conditions keep this from being nagging. It only fires in the user's
    own local morning, not on a UTC schedule. It only fires when there is
    genuinely nothing on the list — having planned the day is the whole point,
    so someone who already has is left alone. And it skips accounts that have
    gone quiet for a month: a daily push into an abandoned inbox is spam, and
    it is the fastest way to get an app reported.

    Once a day is handled by the notification's own collapse bucket rather
    than a second counter.
    """
    # `now` is injectable so a test can put a user at a specific local time
    # instead of hunting for a timezone where it happens to be 9am.
    now = now or datetime.now(UTC)
    dormant_before = now - timedelta(days=settings.morning_nudge_dormant_after_days)

    candidates = list(
        (
            await session.execute(
                select(User).where(User.deleted_at.is_(None)).limit(MORNING_NUDGE_BATCH)
            )
        ).scalars()
    )

    nudged = 0
    for user in candidates:
        if local_hour_of(now, user.timezone) != settings.morning_nudge_local_hour:
            continue

        today = local_today(user.timezone, now)
        planned = await session.execute(
            select(func.count())
            .select_from(Task)
            .where(Task.user_id == user.id, Task.scheduled_on == today)
        )
        if int(planned.scalar() or 0) > 0:
            continue  # they have already planned the day

        if user.created_at < dormant_before:
            last = await session.execute(
                select(func.max(TaskCompletion.completed_at)).where(
                    TaskCompletion.user_id == user.id, TaskCompletion.reversed_at.is_(None)
                )
            )
            last_seen = last.scalar()
            if last_seen is None or last_seen < dormant_before:
                continue

        notification = await notifications.notify(
            session,
            recipient_id=user.id,
            actor_id=None,
            type_="day_not_started",
            target_type="user",
            target_id=user.id,
        )
        if notification is None or not getattr(notification, "is_new", False):
            continue

        await push_service.dispatch(
            session,
            notification,
            title="Nothing on today's list",
            body="Add one thing and get the day started.",
        )
        nudged += 1

    return {"candidates": len(candidates), "nudged": nudged}


async def pending_tasks_reminder(session: AsyncSession, now: datetime | None = None) -> dict:
    """Mid-morning, if the list was set and nothing has moved.

    Distinct from the 9am nudge, which fires when there is no list at all.
    This one is for the day that was planned and then not started, which is
    the more common failure and the one a reminder actually helps with.

    Anyone who has already ticked something off is left alone: they are
    underway, and telling someone who is underway that they have work left is
    the fastest way to get notifications turned off.
    """
    now = now or datetime.now(UTC)
    candidates = list(
        (
            await session.execute(
                select(User).where(User.deleted_at.is_(None)).limit(PENDING_REMINDER_BATCH)
            )
        ).scalars()
    )

    reminded = 0
    for user in candidates:
        hour = local_decimal_hour(now, user.timezone)
        if not (settings.pending_reminder_from_hour <= hour < settings.pending_reminder_until_hour):
            continue

        today = local_today(user.timezone, now)
        rows = list(
            (
                await session.execute(
                    select(Task).where(Task.user_id == user.id, Task.scheduled_on == today)
                )
            ).scalars()
        )
        if not rows:
            continue  # nothing planned — that is the 9am nudge's job, not this one
        outstanding = [t for t in rows if not t.completed]
        if not outstanding or len(outstanding) < len(rows):
            continue  # nothing left, or already underway

        notification = await notifications.notify(
            session,
            recipient_id=user.id,
            actor_id=None,
            type_="tasks_pending",
            target_type="user",
            target_id=user.id,
        )
        if notification is None or not getattr(notification, "is_new", False):
            continue

        variants = (
            phrasing.PENDING_REMINDER_ONE if len(outstanding) == 1 else phrasing.PENDING_REMINDER
        )
        title, body = phrasing.pick(
            variants,
            seed=user.id,
            count=len(outstanding),
            first=outstanding[0].title,
            others=len(outstanding) - 1,
        )
        await push_service.dispatch(session, notification, title=title, body=body)
        reminded += 1

    return {"candidates": len(candidates), "reminded": reminded}


async def sweep_orphan_media(session: AsyncSession) -> dict:
    """Delete uploads that were never attached to anything.

    The client uploads on pick and saves later; an abandoned form leaves the
    object behind. A GCS lifecycle rule on tmp/ is the backstop if this stops
    running.
    """
    cutoff = utcnow() - timedelta(minutes=settings.media_orphan_sweep_minutes)
    orphans = list(
        (
            await session.execute(
                select(MediaObject).where(
                    MediaObject.attached.is_(False), MediaObject.created_at < cutoff
                )
            )
        ).scalars()
    )

    storage = get_storage()
    for media in orphans:
        try:
            await storage.delete(media.path)
        except Exception as exc:  # pragma: no cover - storage transient
            log.warning("could not delete %s: %s", media.path, exc)
        await session.delete(media)

    await session.flush()
    return {"deleted": len(orphans)}


async def purge_deleted_accounts(session: AsyncSession) -> dict:
    """Hard-delete accounts past their 30 day grace window."""
    due = list(
        (
            await session.execute(
                select(User).where(User.purge_at.is_not(None), User.purge_at <= utcnow())
            )
        ).scalars()
    )

    for user in due:
        # Cascades take the rest; media is content-addressed under the user id
        # and the bucket lifecycle rule collects it.
        await session.delete(user)

    await session.flush()
    return {"purged": len(due)}


async def reconcile_proof_retention(session: AsyncSession) -> dict:
    """Clear photo references before the bucket deletes the objects.

    This runs at PROOF_RETENTION_DAYS and the bucket deletes a couple of days
    later, deliberately in that order. GCS applies a lifecycle rule
    asynchronously and may act up to a day after the condition is met, so if
    both used the same age the file could vanish while posts still pointed at
    it, and the feed would render broken images.
    """
    cutoff = utcnow() - timedelta(days=settings.proof_retention_days)
    stale = list(
        (
            await session.execute(
                select(Post).where(Post.photo_url.is_not(None), Post.created_at < cutoff)
            )
        ).scalars()
    )

    for post in stale:
        post.photo_url = None
        post.photo_blurhash = None

    await session.flush()
    return {"cleared": len(stale)}


async def sweep_idempotency_keys(session: AsyncSession) -> dict:
    result = await session.execute(
        delete(IdempotencyKey).where(IdempotencyKey.expires_at < utcnow())
    )
    return {"deleted": result.rowcount or 0}


async def roll_over_leagues(session: AsyncSession) -> dict:
    return {"closed": await close_due_seasons(session)}


async def generate_recaps(session: AsyncSession) -> dict:
    """Pre-build last week's recap for anyone who was active."""
    from app.modules.progress.recap import build, parse_week
    from app.modules.tasks.models import TaskCompletion

    _, _, label = parse_week(None)
    start = datetime.now(UTC) - timedelta(days=14)

    active = list(
        (
            await session.execute(
                select(User)
                .join(TaskCompletion, TaskCompletion.user_id == User.id)
                .where(User.deleted_at.is_(None), TaskCompletion.completed_at >= start)
                .distinct()
            )
        ).scalars()
    )

    from app.adapters.email import get_mailer, messages
    from app.modules.users.models import UserSettings

    mailer = get_mailer()
    generated = emailed = 0

    for user in active:
        recap = await build(session, user, label)
        generated += 1

        prefs = await session.get(UserSettings, user.id)
        if prefs is not None and not prefs.weekly_recap:
            continue  # opted out; the recap still exists in the app

        try:
            await mailer.send(
                messages.weekly_recap(
                    to=user.email, name=user.name, recap=recap, streak=user.streak
                )
            )
            emailed += 1
        except Exception as exc:
            # One unreachable address must not stop the rest of the run.
            log.warning("recap email failed for %s: %s", user.id, exc)

    return {"generated": generated, "emailed": emailed, "week": label}


async def poll_push_receipts(session: AsyncSession) -> dict:
    """Deferred: nothing is being sent, so there are no receipts to collect.

    When push goes live this is what prunes dead tokens — Expo accepting a
    send does not mean Apple delivered it.
    """
    return {"skipped": "push is not enabled"}
