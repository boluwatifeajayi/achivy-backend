from typing import Literal

from fastapi import APIRouter, Query, status

from app.core.deps import CurrentUser, DbSession
from app.modules.feed.router import _post_out
from app.modules.feed.schemas import FeedPage, FeedPostItem
from app.modules.groups import service
from app.modules.groups.schemas import (
    CreateGroupIn,
    GroupOut,
    LeaderboardEntryOut,
    MembershipOut,
    WeeklyGoalOut,
)
from app.modules.users.schemas import UserOut

router = APIRouter(prefix="/groups", tags=["groups"])


async def _group_out(session, group, user, *, detail: bool = False) -> GroupOut:
    goal = await service.weekly_goal(session, group)
    out = GroupOut(
        id=group.id,
        name=group.name,
        description=group.description,
        icon_key=group.icon_key,
        member_count=group.member_count,
        joined=await service.is_member(session, group.id, user.id),
        is_owner=group.owner_id == user.id,
        weekly_goal=WeeklyGoalOut(**goal) if goal else None,
        members=[
            UserOut.from_user(m, viewer=user)
            for m in await service.member_preview(session, group.id)
        ],
    )
    if detail:
        out.leaderboard = [
            LeaderboardEntryOut(
                rank=row["rank"], user=UserOut.from_user(row["user"], viewer=user), xp=row["xp"]
            )
            for row in await service.leaderboard(session, group.id)
        ]
    return out


@router.get("", response_model=list[GroupOut])
async def list_groups(
    user: CurrentUser,
    session: DbSession,
    filter: Literal["mine", "discover"] = Query("mine"),
    q: str | None = Query(None, max_length=60),
) -> list[GroupOut]:
    groups = await service.list_groups(session, user, filter, q)
    return [await _group_out(session, g, user) for g in groups]


@router.post("", response_model=GroupOut, status_code=status.HTTP_201_CREATED)
async def create_group(payload: CreateGroupIn, user: CurrentUser, session: DbSession) -> GroupOut:
    """Anyone can start a group — public by default, so it shows up in
    discover immediately. New endpoint, not yet exercised by a test; see
    TASKS.md Phase 8.
    """
    group = await service.create(
        session,
        user,
        name=payload.name,
        description=payload.description,
        icon_key=payload.icon_key,
    )
    return await _group_out(session, group, user)


@router.get("/{group_id}", response_model=GroupOut)
async def get_group(group_id: str, user: CurrentUser, session: DbSession) -> GroupOut:
    group = await service.get_group(session, group_id)
    return await _group_out(session, group, user, detail=True)


@router.get("/{group_id}/members", response_model=list[UserOut])
async def list_members(
    group_id: str,
    user: CurrentUser,
    session: DbSession,
    limit: int = Query(50, ge=1, le=100),
) -> list[UserOut]:
    """Referenced by the Group entity in the contract but never specified."""
    await service.get_group(session, group_id)
    members = await service.member_preview(session, group_id, limit=limit)
    return [UserOut.from_user(m, viewer=user) for m in members]


@router.post("/{group_id}/membership", response_model=MembershipOut)
async def join_group(group_id: str, user: CurrentUser, session: DbSession) -> MembershipOut:
    return MembershipOut(**await service.join(session, user, group_id))


@router.delete("/{group_id}/membership", response_model=MembershipOut)
async def leave_group(group_id: str, user: CurrentUser, session: DbSession) -> MembershipOut:
    return MembershipOut(**await service.leave(session, user, group_id))


@router.get("/{group_id}/feed", response_model=FeedPage)
async def group_feed(
    group_id: str,
    user: CurrentUser,
    session: DbSession,
    cursor: str | None = Query(None),
    limit: int = Query(20, ge=1, le=50),
) -> FeedPage:
    """Posts from members. Members only; 403 otherwise."""
    from app.modules.feed import service as feed_service

    await service.assert_member(session, user, group_id)
    authors = await service.member_ids(session, group_id)
    page = await feed_service.feed_for_authors(session, user, authors, cursor, limit)
    return FeedPage(
        data=[
            FeedPostItem(post=_post_out(item["post"], item["author"], user, item))
            for item in page["data"]
        ],
        next_cursor=page["next_cursor"],
    )
