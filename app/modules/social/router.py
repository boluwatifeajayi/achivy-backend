from typing import Annotated, Literal

from fastapi import APIRouter, Query, Response, status

from app.core.deps import CurrentUser, DbSession
from app.core.errors import NotFound
from app.modules.feed.router import _post_out
from app.modules.feed.schemas import FeedPage, FeedPostItem
from app.modules.social import service
from app.modules.social.schemas import (
    ContactsMatchIn,
    FollowOut,
    FollowRequestOut,
    NudgeIn,
    NudgeOut,
    ProfileOut,
    ReportUserIn,
)
from app.modules.users.schemas import UserOut

router = APIRouter(tags=["social"])


@router.get("/users", response_model=list[UserOut])
async def search_users(
    user: CurrentUser,
    session: DbSession,
    q: Annotated[str, Query(min_length=1, max_length=60)],
) -> list[UserOut]:
    """Find friends. Blocked users never appear, in either direction."""
    found = await service.search(session, user, q)
    return [UserOut.from_user(u, viewer=user) for u in found]


@router.get("/users/suggested", response_model=list[UserOut])
async def suggested_users(
    user: CurrentUser, session: DbSession, limit: int = Query(20, ge=1, le=50)
) -> list[UserOut]:
    """Who-to-follow for an empty feed. No query needed, unlike `/users?q=`.

    New endpoint — not yet exercised by a test. See TASKS.md Phase 6.
    """
    found = await service.suggested(session, user, limit=limit)
    return [UserOut.from_user(u, viewer=user) for u in found]


@router.get("/users/following", response_model=list[UserOut])
async def list_following(
    user: CurrentUser, session: DbSession, limit: int = Query(100, ge=1, le=200)
) -> list[UserOut]:
    """People the viewer already follows. New endpoint, not yet exercised by
    a test — see TASKS.md Phase 6.
    """
    found = await service.following(session, user.id, limit=limit)
    return [UserOut.from_user(u, viewer=user) for u in found]


@router.get("/users/blocked", response_model=list[UserOut])
async def list_blocked(user: CurrentUser, session: DbSession) -> list[UserOut]:
    """People the viewer has blocked, so a block can be undone from Settings."""
    found = await service.blocked_users(session, user)
    return [UserOut.from_user(u, viewer=user) for u in found]


@router.get("/users/{user_id}/followers", response_model=list[UserOut])
async def list_followers(
    user_id: str, user: CurrentUser, session: DbSession, limit: int = Query(50, ge=1, le=100)
) -> list[UserOut]:
    """People who follow this user — profile-implied, TASKS.md line 427."""
    found = await service.followers(session, user_id, limit=limit)
    return [UserOut.from_user(u, viewer=user) for u in found]


@router.get("/users/{user_id}/following", response_model=list[UserOut])
async def list_following_of(
    user_id: str, user: CurrentUser, session: DbSession, limit: int = Query(100, ge=1, le=200)
) -> list[UserOut]:
    """People this user follows — profile-implied, TASKS.md line 427."""
    found = await service.following(session, user_id, limit=limit)
    return [UserOut.from_user(u, viewer=user) for u in found]


@router.get("/users/{user_id}/posts", response_model=FeedPage)
async def list_user_posts(
    user_id: str,
    user: CurrentUser,
    session: DbSession,
    filter: Literal["all", "proof"] = Query("all"),
    cursor: str | None = Query(None),
    limit: int = Query(24, ge=1, le=50),
) -> FeedPage:
    """One person's posts, newest first, keyset-paginated.

    The profile's `recentProof` is a three-thumbnail preview and there was no
    way to ask for the fourth. This is that way: `filter=proof` backs the
    profile grid, `filter=all` is the whole timeline.

    Same envelope and same item shape as `GET /feed`, so a tapped tile opens
    the existing viewer with a real post rather than a thumbnail that has no
    likes, comments or author on it.
    """
    from app.modules.feed import service as feed_service

    await service.visible_user(session, user, user_id)
    page = await feed_service.feed_for_authors(
        session,
        user,
        [user_id],
        cursor,
        limit,
        photos_only=filter == "proof",
        include_unshared=True,
    )
    return FeedPage(
        data=[
            FeedPostItem(post=_post_out(item["post"], item["author"], user, item))
            for item in page["data"]
        ],
        next_cursor=page["next_cursor"],
    )


@router.get("/users/requests", response_model=list[FollowRequestOut])
async def list_follow_requests(user: CurrentUser, session: DbSession) -> list[FollowRequestOut]:
    """Pending requests on a private account.

    Not in the contract, which returns status "requested" and then offers no
    way to approve one. Contract gap.
    """
    requesters = await service.pending_requests(session, user)
    return [FollowRequestOut(user=UserOut.from_user(u, viewer=user)) for u in requesters]


@router.get("/users/{user_id}", response_model=ProfileOut)
async def get_profile(user_id: str, user: CurrentUser, session: DbSession) -> ProfileOut:
    profile = await service.profile(session, user, user_id)
    return ProfileOut(
        user=UserOut.from_user(
            profile["user"],
            viewer=user,
            following=profile["following"],
            follows_you=profile["follows_you"],
        ),
        shared_task=profile["shared_task"],
        quiet_days=profile["quiet_days"],
        streak_at_risk=profile["streak_at_risk"],
        recent_proof=profile["recent_proof"],
        follower_count=profile["follower_count"],
        following_count=profile["following_count"],
    )


@router.post("/users/{user_id}/follow", response_model=FollowOut)
async def follow_user(user_id: str, user: CurrentUser, session: DbSession) -> FollowOut:
    """Following a private account creates a request instead."""
    return FollowOut(**await service.follow(session, user, user_id))


@router.delete("/users/{user_id}/follow", response_model=FollowOut)
async def unfollow_user(user_id: str, user: CurrentUser, session: DbSession) -> FollowOut:
    return FollowOut(**await service.unfollow(session, user, user_id))


@router.post("/users/{user_id}/follow/respond", response_model=FollowOut)
async def respond_to_follow_request(
    user_id: str, user: CurrentUser, session: DbSession, accept: bool = Query(True)
) -> FollowOut:
    """Approve or decline a pending request. Contract gap."""
    result = await service.respond_to_request(session, user, user_id, accept)
    return FollowOut(
        following=False, status="not_following", follower_count=result["follower_count"]
    )


@router.post("/users/{user_id}/nudge", response_model=NudgeOut)
async def nudge_user(
    user_id: str, payload: NudgeIn, user: CurrentUser, session: DbSession
) -> NudgeOut:
    """One per recipient per 24 hours. Left open, this is a harassment vector."""
    result = await service.nudge_with_side_effects(
        session, user, user_id, payload.tone, payload.note
    )
    return NudgeOut(
        sent_to=UserOut.from_user(result["target"], viewer=user),
        tone=payload.tone,
        task=result["task"],
    )


@router.post("/users/{user_id}/block", status_code=status.HTTP_204_NO_CONTENT)
async def block_user(user_id: str, user: CurrentUser, session: DbSession) -> Response:
    await service.block(session, user, user_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/users/{user_id}/report", status_code=status.HTTP_204_NO_CONTENT)
async def report_user(
    user_id: str, payload: ReportUserIn, user: CurrentUser, session: DbSession
) -> Response:
    await service.report_user(session, user, user_id, payload.reason)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/users/{user_id}/block", status_code=status.HTTP_204_NO_CONTENT)
async def unblock_user(user_id: str, user: CurrentUser, session: DbSession) -> Response:
    await service.unblock(session, user, user_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/contacts/match", response_model=list[UserOut])
async def match_contacts(
    payload: ContactsMatchIn, user: CurrentUser, session: DbSession
) -> list[UserOut]:
    """Hashed identifiers only. Unmatched hashes are never stored."""
    matched = await service.match_contacts(
        session, user, payload.phone_hashes, payload.email_hashes
    )
    return [UserOut.from_user(u, viewer=user) for u in matched]


__all__ = ["router", "NotFound"]
