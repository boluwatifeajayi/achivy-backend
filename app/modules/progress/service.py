"""Streaks and badges."""

import logging
from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import gamification
from app.core.database import utcnow
from app.modules.progress.models import StreakDay
from app.modules.shop.models import UserBadge
from app.modules.users.models import User

log = logging.getLogger(__name__)

# Badge definitions live here until the shop module lands in phase 12. The
# contract never defines a Badge entity at all — contract gap — so this is the
# minimum shape the client can render.
BADGES = {
    "first-step": "First Step",
    "early-bird": "Early Bird",
    "night-owl": "Night Owl",
    "week-one": "Week One",
}


async def has_streak_day(session: AsyncSession, user_id: str, day: date) -> bool:
    result = await session.execute(
        select(StreakDay.id).where(StreakDay.user_id == user_id, StreakDay.local_date == day)
    )
    return result.scalar_one_or_none() is not None


async def extend_streak(session: AsyncSession, user: User, day: date) -> dict:
    """Record a day of activity and move the streak.

    Idempotent per day: the second completion of the same day changes nothing,
    which is why `extendedToday` can be false on a successful completion.
    """
    if await has_streak_day(session, user.id, day):
        return {"current": user.streak, "best": user.best_streak, "extended_today": False}

    yesterday_kept = await has_streak_day(session, user.id, day - timedelta(days=1))
    # A gap resets to zero rather than decrementing. The Streak Freeze item in
    # the shop only makes sense against a hard reset.
    user.streak = user.streak + 1 if yesterday_kept else 1
    user.best_streak = max(user.best_streak, user.streak)

    session.add(StreakDay(user_id=user.id, local_date=day, source="completion"))
    await session.flush()

    return {"current": user.streak, "best": user.best_streak, "extended_today": True}


async def recompute_streak(session: AsyncSession, user: User, today: date) -> None:
    """Walk back from today to find the current run. Used after an uncomplete
    removes a day, where incrementing in reverse would be guesswork."""
    result = await session.execute(
        select(StreakDay.local_date)
        .where(StreakDay.user_id == user.id, StreakDay.local_date <= today)
        .order_by(StreakDay.local_date.desc())
    )
    days = list(result.scalars())

    streak = 0
    expected = today
    for day in days:
        if day == expected:
            streak += 1
            expected -= timedelta(days=1)
        elif day == expected - timedelta(days=1) and streak == 0:
            # Nothing today yet, but yesterday counted: the run is still alive.
            streak += 1
            expected = day - timedelta(days=1)
        else:
            break

    user.streak = streak
    await session.flush()


async def award_badges(
    session: AsyncSession,
    user: User,
    *,
    completed_at: datetime,
    local_hour: int,
    total_completions: int,
    streak: int,
) -> list[dict]:
    """Evaluate badges after a completion. Only newly-earned ones are returned."""
    earned: list[str] = []

    if total_completions == 1:
        earned.append("first-step")
    if local_hour < 7:
        earned.append("early-bird")
    if local_hour >= 23:
        earned.append("night-owl")
    if streak >= gamification.STREAK_MILESTONE_EVERY:
        earned.append("week-one")

    if not earned:
        return []

    existing = await session.execute(
        select(UserBadge.badge_key).where(
            UserBadge.user_id == user.id, UserBadge.badge_key.in_(earned)
        )
    )
    already = set(existing.scalars())

    fresh = []
    for key in earned:
        if key in already:
            continue
        session.add(UserBadge(user_id=user.id, badge_key=key, earned_at=completed_at))
        fresh.append({"key": key, "label": BADGES[key], "earned_at": completed_at})

    if fresh:
        await session.flush()
    return fresh


# --------------------------------------------------------------------------
# The Your run screen
# --------------------------------------------------------------------------


async def streak_screen(session: AsyncSession, user: User) -> dict:
    """Everything GET /streak needs.

    All seven days are returned, Monday-first, so the client renders the grid
    without inventing dates of its own.
    """
    from datetime import timedelta as _td

    from sqlalchemy import select as _select

    from app.core import gamification
    from app.core.timezones import local_midnight, local_today
    from app.modules.progress.models import StreakFreeze

    today = local_today(user.timezone)
    monday = today - _td(days=today.weekday())
    week = [monday + _td(days=n) for n in range(7)]

    kept = set(
        (
            await session.execute(
                _select(StreakDay.local_date).where(
                    StreakDay.user_id == user.id,
                    StreakDay.local_date >= week[0],
                    StreakDay.local_date <= week[-1],
                )
            )
        ).scalars()
    )

    freezes = await session.execute(
        _select(func.count())
        .select_from(StreakFreeze)
        .where(StreakFreeze.user_id == user.id, StreakFreeze.consumed_at.is_(None))
    )

    return {
        "current": user.streak,
        "best": user.best_streak,
        # Local midnight, so the client can say "ends in 9h" without guessing.
        "ends_at": local_midnight(today, user.timezone),
        "week": [{"date": day, "done": day in kept, "is_today": day == today} for day in week],
        "level": user.level,
        "xp": user.xp,
        "xp_for_next_level": gamification.xp_for_next_level(user.xp),
        "coins": user.coins,
        "freezes_available": int(freezes.scalar() or 0),
    }


async def arm_freeze(session: AsyncSession, user: User) -> int:
    """Spend one inventory freeze to protect the next missed day.

    Not in the contract, which sells the item and never says how it is used.
    """
    from app.core.errors import ValidationFailed
    from app.modules.progress.models import StreakFreeze
    from app.modules.shop import service as shop

    if not await shop.consume(session, user, "streak-freeze", 1):
        raise ValidationFailed("You do not have a streak freeze to arm.")

    session.add(StreakFreeze(user_id=user.id, armed_at=utcnow()))
    await session.flush()

    from sqlalchemy import select as _select

    count = await session.execute(
        _select(func.count())
        .select_from(StreakFreeze)
        .where(StreakFreeze.user_id == user.id, StreakFreeze.consumed_at.is_(None))
    )
    return int(count.scalar() or 0)


async def apply_freeze_for_missed_day(session: AsyncSession, user: User, day: date) -> bool:
    """Called by the daily job. Consumes one armed freeze to keep a gap from
    breaking the run."""
    from sqlalchemy import select as _select

    from app.modules.progress.models import StreakFreeze

    if await has_streak_day(session, user.id, day):
        return False

    freeze = (
        await session.execute(
            _select(StreakFreeze)
            .where(StreakFreeze.user_id == user.id, StreakFreeze.consumed_at.is_(None))
            .order_by(StreakFreeze.armed_at)
            .limit(1)
        )
    ).scalar_one_or_none()
    if freeze is None:
        return False

    freeze.consumed_at = utcnow()
    freeze.consumed_for = day
    session.add(StreakDay(user_id=user.id, local_date=day, source="freeze"))
    await session.flush()

    # The bridged day is part of the run now, so the count has to be redone
    # rather than left at whatever it was before the gap.
    await recompute_streak(session, user, day)
    return True
