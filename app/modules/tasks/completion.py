"""Task completion: the one place XP, coins, streak, badges and the feed all
move together.

It is deliberately a single transaction so the celebration screen renders from
one response, and so a failure part-way cannot leave a user with coins for a
task that did not complete.
"""

import logging
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import gamification
from app.core.database import utcnow
from app.core.errors import AlreadyCompleted, AppError, NotFound, ValidationFailed
from app.core.events import bus
from app.core.timezones import local_date_of, local_hour_of
from app.modules.feed.models import Post
from app.modules.media.models import MediaObject
from app.modules.progress import service as progress
from app.modules.tasks.models import Task, TaskCompletion
from app.modules.users.models import User
from app.modules.users.service import get_settings_row

log = logging.getLogger(__name__)

UNCOMPLETE_WINDOW_HOURS = 24


class CompletionLocked(AppError):
    status_code = 409
    code = "completion_locked"
    message = "That completion is too old to undo."


class ProofRequired(AppError):
    status_code = 400
    code = "proof_required"
    message = "That task needs a photo."


def _clamp(completed_at: datetime | None) -> datetime:
    """The client sends its own clock; a wrong device clock must not let
    someone backdate a completion into a broken streak or forward-date one."""
    now = utcnow()
    if completed_at is None:
        return now
    if completed_at.tzinfo is None:
        completed_at = completed_at.replace(tzinfo=now.tzinfo)
    if completed_at > now or completed_at < now - timedelta(hours=UNCOMPLETE_WINDOW_HOURS):
        return now
    return completed_at


async def _locked_task(session: AsyncSession, user: User, task_id: str) -> Task:
    """SELECT ... FOR UPDATE.

    Two taps on a flaky connection arrive as two requests. Without the row
    lock both read completed=False and both award XP.
    """
    result = await session.execute(select(Task).where(Task.id == task_id).with_for_update())
    task = result.scalar_one_or_none()
    if task is None or task.user_id != user.id:
        raise NotFound("That task no longer exists.")
    return task


async def complete_task(
    session: AsyncSession,
    user: User,
    task_id: str,
    *,
    completed_at: datetime | None = None,
    media_id: str | None = None,
    caption: str | None = None,
    audience: str = "friends",
) -> dict:
    task = await _locked_task(session, user, task_id)
    if task.completed:
        raise AlreadyCompleted()

    if task.requires_proof and media_id is None:
        raise ProofRequired()

    moment = _clamp(completed_at)
    day = local_date_of(moment, user.timezone)
    local_hour = local_hour_of(moment, user.timezone)

    media = None
    if media_id:
        media = await session.get(MediaObject, media_id)
        if media is None or media.owner_id != user.id or media.kind != "proof":
            raise ValidationFailed("That photo was not found.", field="mediaId")
        media.attached = True
        media.attached_at = moment

    # --- awards ---------------------------------------------------------
    completed_before = await _completions_on(session, user.id, day)
    multiplier = gamification.combo_multiplier(completed_before)
    xp_earned = task.xp * multiplier

    streak = await progress.extend_streak(session, user, day)
    coins_earned = gamification.coins_for_completion(streak["current"], streak["extended_today"])

    previous_level = user.level
    user.xp += xp_earned
    user.coins += coins_earned
    user.goals_completed += 1
    user.level = gamification.level_for_xp(user.xp)

    task.completed = True
    task.completed_at = moment

    # --- feed -----------------------------------------------------------
    settings_row = await get_settings_row(session, user)
    post = None
    # A user who turned off shareProofToFeed still gets the post, just without
    # the photo. Dropping the post entirely would silently lose the completion
    # from their own feed.
    include_photo = media is not None and settings_row.share_proof_to_feed
    # A proof photo always becomes a post, so it lands on the profile Proof grid
    # whether or not the task was set to share. `in_feed` is what keeps an
    # unshared one out of everybody's feed.
    if task.share_to_feed or include_photo:
        post = Post(
            author_id=user.id,
            task_id=task.id,
            # No caption typed → the post still needs to say what happened,
            # not just render blank. The task's own title is the honest
            # default; a real caption always overrides it.
            caption=(caption or "").strip()[:280] or task.title,
            category=task.category,
            audience=audience,
            in_feed=task.share_to_feed,
            photo_url=media.url if include_photo else None,
            photo_blurhash=media.blurhash if include_photo else None,
            author_streak=streak["current"],
            xp=xp_earned,
            climb_id=task.climb_id,
        )
        session.add(post)
        await session.flush()

    # --- climb ----------------------------------------------------------
    climb_out = None
    if task.climb_id:
        from app.modules.climbs import service as climbs

        try:
            logged = await climbs.log_session(
                session,
                user,
                task.climb_id,
                amount=1,
                source="task",
                task_id=task.id,
                logged_at=moment,
            )
            climb = logged["climb"]
            climb_out = {
                "id": climb.id,
                "current": climb.current,
                "target": climb.target,
                "milestoneReached": logged["milestone_reached"],
            }
        except AppError as exc:
            # A task pointing at a deleted or foreign climb must not block the
            # completion itself.
            log.warning("climb increment skipped for task %s: %s", task.id, exc.code)

    total_completions = user.goals_completed
    badges = await progress.award_badges(
        session,
        user,
        completed_at=moment,
        local_hour=local_hour,
        total_completions=total_completions,
        streak=streak["current"],
    )

    session.add(
        TaskCompletion(
            task_id=task.id,
            user_id=user.id,
            completed_at=moment,
            local_date=day,
            xp_awarded=xp_earned,
            coins_awarded=coins_earned,
            combo_multiplier=multiplier,
            media_id=media.id if media else None,
            post_id=post.id if post else None,
        )
    )
    await session.flush()

    await bus.emit(
        "task.completed",
        session=session,
        actor_id=user.id,
        # Followers are only told about posts that are actually in the feed.
        post_id=post.id if post and post.in_feed else None,
        title=task.title,
        badges=badges,
        streak=streak["current"],
    )

    return {
        "task": task,
        "post": post,
        "awards": {
            "xp_earned": xp_earned,
            "combo_multiplier": multiplier,
            "coins_earned": coins_earned,
            # New balances, not deltas — the client displays, never computes.
            "xp_total": user.xp,
            "coin_balance": user.coins,
            "level": user.level,
            "leveled_up": user.level > previous_level,
        },
        "streak": streak,
        "climb": climb_out,
        "badges_earned": badges,
    }


async def uncomplete_task(session: AsyncSession, user: User, task_id: str) -> dict:
    task = await _locked_task(session, user, task_id)
    if not task.completed:
        raise ValidationFailed("That task is not completed.")

    result = await session.execute(
        select(TaskCompletion)
        .where(TaskCompletion.task_id == task.id, TaskCompletion.reversed_at.is_(None))
        .order_by(TaskCompletion.completed_at.desc())
    )
    completion = result.scalars().first()
    if completion is None:
        raise ValidationFailed("That task is not completed.")

    if utcnow() - completion.completed_at > timedelta(hours=UNCOMPLETE_WINDOW_HOURS):
        raise CompletionLocked()

    user.xp = max(0, user.xp - completion.xp_awarded)
    user.coins = max(0, user.coins - completion.coins_awarded)
    user.goals_completed = max(0, user.goals_completed - 1)
    user.level = gamification.level_for_xp(user.xp)

    from app.modules.climbs import service as climbs

    await climbs.reverse_session(session, task.id)

    if completion.post_id:
        post = await session.get(Post, completion.post_id)
        if post is not None:
            await session.delete(post)

    day = completion.local_date
    if await _completions_on(session, user.id, day) <= 1:
        # That was the only thing keeping the day alive.
        from app.modules.progress.models import StreakDay

        streak_day = await session.execute(
            select(StreakDay).where(StreakDay.user_id == user.id, StreakDay.local_date == day)
        )
        row = streak_day.scalar_one_or_none()
        if row is not None:
            await session.delete(row)
        await session.flush()
        await progress.recompute_streak(session, user, day)

    completion.reversed_at = utcnow()
    task.completed = False
    task.completed_at = None
    await session.flush()

    return {
        "task": task,
        "post": None,
        "awards": {
            "xp_earned": -completion.xp_awarded,
            "combo_multiplier": completion.combo_multiplier,
            "coins_earned": -completion.coins_awarded,
            "xp_total": user.xp,
            "coin_balance": user.coins,
            "level": user.level,
            "leveled_up": False,
        },
        "streak": {
            "current": user.streak,
            "best": user.best_streak,
            "extended_today": False,
        },
        "climb": None,
        "badges_earned": [],
    }


async def _completions_on(session: AsyncSession, user_id: str, day) -> int:
    result = await session.execute(
        select(func.count())
        .select_from(TaskCompletion)
        .where(
            TaskCompletion.user_id == user_id,
            TaskCompletion.local_date == day,
            TaskCompletion.reversed_at.is_(None),
        )
    )
    return int(result.scalar() or 0)
