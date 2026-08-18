"""The Sunday wrap."""

import logging
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ValidationFailed
from app.modules.feed.models import Post
from app.modules.progress.models import WeeklyRecap
from app.modules.tasks.models import TaskCompletion
from app.modules.users.models import User

log = logging.getLogger(__name__)


def parse_week(week: str | None) -> tuple[date, date, str]:
    """ISO week (2026-W33) to its Monday and Sunday."""
    if week is None:
        today = datetime.now(UTC).date()
        monday = today - timedelta(days=today.weekday()) - timedelta(days=7)
        return (
            monday,
            monday + timedelta(days=6),
            f"{monday.isocalendar().year}-W{monday.isocalendar().week:02d}",
        )

    try:
        year_part, week_part = week.upper().split("-W")
        monday = date.fromisocalendar(int(year_part), int(week_part), 1)
    except (ValueError, AttributeError) as exc:
        raise ValidationFailed("Use an ISO week like 2026-W33.", field="week") from exc

    return monday, monday + timedelta(days=6), week.upper()


async def build(session: AsyncSession, user: User, week: str | None) -> dict:
    start_date, end_date, label = parse_week(week)

    cached = (
        await session.execute(
            select(WeeklyRecap).where(WeeklyRecap.user_id == user.id, WeeklyRecap.week == label)
        )
    ).scalar_one_or_none()
    if cached is not None:
        return cached.payload

    start = datetime.combine(start_date, datetime.min.time(), tzinfo=UTC)
    end = start + timedelta(days=7)

    rows = list(
        (
            await session.execute(
                select(TaskCompletion).where(
                    TaskCompletion.user_id == user.id,
                    TaskCompletion.completed_at >= start,
                    TaskCompletion.completed_at < end,
                    TaskCompletion.reversed_at.is_(None),
                )
            )
        ).scalars()
    )

    daily = [0] * 7
    for row in rows:
        daily[row.local_date.weekday()] += 1

    best_day = None
    if any(daily):
        best_day = (start_date + timedelta(days=daily.index(max(daily)))).isoformat()

    most_cheered = None
    top = (
        await session.execute(
            select(Post)
            .where(
                Post.author_id == user.id,
                Post.created_at >= start,
                Post.created_at < end,
                Post.deleted_at.is_(None),
            )
            .order_by(Post.like_count.desc(), Post.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if top is not None:
        most_cheered = {
            "postId": top.id,
            "title": top.caption,
            "reactionCount": top.like_count,
            "photo": (
                {"url": top.photo_url, "blurhash": top.photo_blurhash} if top.photo_url else None
            ),
        }

    xp_earned = sum(r.xp_awarded for r in rows)
    best_ever = await _is_best_week(session, user, xp_earned, label)

    payload = {
        "weekStart": start_date.isoformat(),
        "weekEnd": end_date.isoformat(),
        "tasksDone": len(rows),
        "xpEarned": xp_earned,
        "leagueRank": await _league_rank(session, user, start),
        "bestDay": best_day,
        # Monday-first, which is what the bar chart draws.
        "dailyCounts": daily,
        "mostCheered": most_cheered,
        "isBestWeekEver": best_ever,
    }

    # A finished week cannot change, so memoise it. The current week is not
    # cached, because it is still moving.
    if end <= datetime.now(UTC):
        session.add(WeeklyRecap(user_id=user.id, week=label, payload=payload))
        await session.flush()

    return payload


async def _league_rank(session: AsyncSession, user: User, start: datetime) -> int | None:
    from app.modules.progress.league import standings
    from app.modules.progress.models import LeagueEntry, LeagueSeason

    season = (
        await session.execute(
            select(LeagueSeason)
            .join(LeagueEntry, LeagueEntry.season_id == LeagueSeason.id)
            .where(LeagueEntry.user_id == user.id, LeagueSeason.starts_at == start)
        )
    ).scalar_one_or_none()
    if season is None:
        return None

    for row in await standings(session, season):
        if row["user"].id == user.id:
            return row["rank"]
    return None


async def _is_best_week(session: AsyncSession, user: User, xp: int, label: str) -> bool:
    """Compared in Python rather than in SQL: the payload is a plain JSON
    column, and reaching into it with a JSONB operator would tie the query to
    Postgres for no gain at this size."""
    if xp == 0:
        return False

    rows = (
        await session.execute(
            select(WeeklyRecap.payload).where(
                WeeklyRecap.user_id == user.id, WeeklyRecap.week != label
            )
        )
    ).scalars()
    return all(xp > int(row.get("xpEarned", 0)) for row in rows)
