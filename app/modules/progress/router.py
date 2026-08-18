from fastapi import APIRouter, Query

from app.core import gamification
from app.core.deps import CurrentUser, DbSession
from app.modules.progress import league, recap, service
from app.modules.progress.schemas import (
    FreezeOut,
    LeagueEntryOut,
    LeagueOut,
    StreakDayOut,
    StreakScreenOut,
)
from app.modules.users.schemas import UserOut

router = APIRouter(tags=["progress"])


@router.get("/streak", response_model=StreakScreenOut)
async def get_streak(user: CurrentUser, session: DbSession) -> StreakScreenOut:
    data = await service.streak_screen(session, user)
    return StreakScreenOut(
        **{k: v for k, v in data.items() if k != "week"},
        week=[StreakDayOut(**day) for day in data["week"]],
    )


@router.post("/streak/freeze", response_model=FreezeOut)
async def arm_freeze(user: CurrentUser, session: DbSession) -> FreezeOut:
    """Arm a freeze against the next missed day.

    Not in the contract, which sells the item and never says how it is spent.
    Armed rather than automatic: a protection that consumes itself silently
    reads as a bug the first time someone notices.
    """
    return FreezeOut(freezes_available=await service.arm_freeze(session, user))


@router.get("/league", response_model=LeagueOut)
async def get_league(user: CurrentUser, session: DbSession) -> LeagueOut:
    season, _ = await league.entry_for(session, user)
    board = await league.standings(session, season)

    return LeagueOut(
        name=gamification.tier_name(season.tier),
        ends_at=season.ends_at,
        promote_above=gamification.LEAGUE_PROMOTE_TOP,
        relegate_below=max(1, len(board) - gamification.LEAGUE_RELEGATE_BOTTOM + 1),
        entries=[
            LeagueEntryOut(
                rank=row["rank"],
                # A private account keeps its place and loses its name. A
                # leaderboard with holes in it is not a ranking.
                user=_league_user(row["user"], user),
                xp=row["xp"],
            )
            for row in board
        ],
    )


def _league_user(entry_user, viewer) -> UserOut:
    out = UserOut.from_user(entry_user, viewer=viewer)
    if entry_user.is_private and entry_user.id != viewer.id:
        out.name = gamification.ANONYMOUS_LEAGUE_NAME
        out.handle = "achiver"
        out.avatar_url = None
        out.avatar_blurhash = None
    return out


@router.get("/recap/weekly")
async def weekly_recap(
    user: CurrentUser,
    session: DbSession,
    week: str | None = Query(None, description="ISO week, e.g. 2026-W33. Defaults to last week."),
) -> dict:
    return await recap.build(session, user, week)
