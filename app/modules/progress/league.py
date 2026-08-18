"""League seasons: assignment, standings and the weekly rollover."""

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import gamification
from app.core.database import utcnow
from app.modules.progress.models import LeagueEntry, LeagueSeason
from app.modules.tasks.models import TaskCompletion
from app.modules.users.models import User

log = logging.getLogger(__name__)


def current_week_bounds(now: datetime | None = None) -> tuple[datetime, datetime]:
    """Monday 00:00 UTC to the following Monday.

    Leagues are shared across timezones, so they cannot follow any member's
    local week — the alternative is players disagreeing about when it ended.
    """
    now = now or datetime.now(UTC)
    monday = (now - timedelta(days=now.weekday())).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    return monday, monday + timedelta(days=7)


async def open_season(session: AsyncSession, tier: int) -> LeagueSeason:
    """The season a new player joins: this week's, at their tier, with room."""
    start, end = current_week_bounds()

    season = (
        await session.execute(
            select(LeagueSeason)
            .where(
                LeagueSeason.tier == tier,
                LeagueSeason.starts_at == start,
                LeagueSeason.closed_at.is_(None),
                LeagueSeason.member_count < gamification.LEAGUE_SIZE,
            )
            .order_by(LeagueSeason.member_count.desc())
            .limit(1)
        )
    ).scalar_one_or_none()

    if season is None:
        season = LeagueSeason(tier=tier, starts_at=start, ends_at=end)
        session.add(season)
        await session.flush()
    return season


async def entry_for(session: AsyncSession, user: User) -> tuple[LeagueSeason, LeagueEntry]:
    """Find or create this week's entry. Players join by playing."""
    start, _ = current_week_bounds()

    existing = (
        await session.execute(
            select(LeagueEntry, LeagueSeason)
            .join(LeagueSeason, LeagueSeason.id == LeagueEntry.season_id)
            .where(LeagueEntry.user_id == user.id, LeagueSeason.starts_at == start)
        )
    ).first()
    if existing is not None:
        entry, season = existing
        return season, entry

    tier = await _tier_of(session, user)
    season = await open_season(session, tier)
    entry = LeagueEntry(season_id=season.id, user_id=user.id)
    session.add(entry)
    season.member_count += 1
    await session.flush()
    return season, entry


async def _tier_of(session: AsyncSession, user: User) -> int:
    """Carry over from the last closed season, or start at the bottom."""
    last = (
        await session.execute(
            select(LeagueSeason.tier, LeagueEntry.outcome)
            .join(LeagueEntry, LeagueEntry.season_id == LeagueSeason.id)
            .where(LeagueEntry.user_id == user.id, LeagueSeason.closed_at.is_not(None))
            .order_by(LeagueSeason.ends_at.desc())
            .limit(1)
        )
    ).first()
    if last is None:
        return 0

    tier, outcome = last
    if outcome == "promoted":
        return min(gamification.MAX_TIER, tier + 1)
    if outcome == "relegated":
        return max(0, tier - 1)
    return tier


async def standings(session: AsyncSession, season: LeagueSeason) -> list[dict]:
    """XP is summed from completions inside the season window rather than
    stored, so a reversed completion cannot leave a stale total on the board."""
    rows = (
        await session.execute(
            select(User, func.coalesce(func.sum(TaskCompletion.xp_awarded), 0).label("xp"))
            .join(LeagueEntry, LeagueEntry.user_id == User.id)
            .join(
                TaskCompletion,
                (TaskCompletion.user_id == User.id)
                & (TaskCompletion.completed_at >= season.starts_at)
                & (TaskCompletion.completed_at < season.ends_at)
                & (TaskCompletion.reversed_at.is_(None)),
                isouter=True,
            )
            .where(LeagueEntry.season_id == season.id)
            .group_by(User.id)
            .order_by(func.coalesce(func.sum(TaskCompletion.xp_awarded), 0).desc(), User.created_at)
        )
    ).all()

    return [{"rank": i + 1, "user": user, "xp": int(xp)} for i, (user, xp) in enumerate(rows)]


async def close_due_seasons(session: AsyncSession, now: datetime | None = None) -> int:
    """Weekly rollover. Ranks everyone, records promote/relegate, closes up."""
    now = now or utcnow()
    due = (
        (
            await session.execute(
                select(LeagueSeason).where(
                    LeagueSeason.ends_at <= now, LeagueSeason.closed_at.is_(None)
                )
            )
        )
        .scalars()
        .all()
    )

    closed = 0
    for season in due:
        board = await standings(session, season)
        total = len(board)

        for row in board:
            entry = (
                await session.execute(
                    select(LeagueEntry).where(
                        LeagueEntry.season_id == season.id,
                        LeagueEntry.user_id == row["user"].id,
                    )
                )
            ).scalar_one()
            entry.final_rank = row["rank"]
            entry.outcome = gamification.promote_relegate(row["rank"], total)

            if entry.outcome == "promoted":
                row["user"].coins += gamification.COINS_PER_LEAGUE_PROMOTION

        season.closed_at = now
        closed += 1

    await session.flush()
    log.info("closed %d league season(s)", closed)
    return closed
