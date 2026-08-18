"""Streaks and badges."""

import logging
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import gamification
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
