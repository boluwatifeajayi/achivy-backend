from typing import Annotated, Literal

from fastapi import APIRouter, Header, Query, Response, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

from app.core import idempotency
from app.core.deps import CurrentUser, DbSession
from app.core.timezones import local_today
from app.modules.climbs import service
from app.modules.climbs.schemas import (
    ClimbOut,
    ClimbSessionOut,
    CreateClimbIn,
    GroupClimbOut,
    GroupContributorOut,
    LogSessionIn,
    MilestoneOut,
    SharedClimbOut,
    UpdateClimbIn,
    WatchersIn,
)
from app.modules.users.schemas import UserOut

router = APIRouter(prefix="/climbs", tags=["climbs"])


async def _out(session, climb, viewer, today) -> ClimbOut:
    built = await service.build_out(session, climb, viewer, today)
    shared = built["shared"]
    group = built["group"]
    return ClimbOut(
        **{
            k: getattr(climb, k)
            for k in (
                "id",
                "title",
                "description",
                "category",
                "measure",
                "current",
                "target",
                "unit",
                "visibility",
                "finish_by",
            )
        },
        weeks_left=built["weeks_left"],
        on_pace=built["on_pace"],
        milestones=[MilestoneOut(**m) for m in built["milestones"]],
        watchers=[UserOut.from_user(w, viewer=viewer) for w in built["watchers"]],
        shared=(
            SharedClimbOut(
                partner=UserOut.from_user(shared["partner"], viewer=viewer),
                mine=shared["mine"],
                theirs=shared["theirs"],
                status=shared["status"],
                recent=shared["recent"],
            )
            if shared
            else None
        ),
        group=(
            GroupClimbOut(
                group_id=group["group_id"],
                group_name=group["group_name"],
                contributors=[
                    GroupContributorOut(
                        user=UserOut.from_user(c["user"], viewer=viewer),
                        contribution=c["contribution"],
                    )
                    for c in group["contributors"]
                ],
                recent=group["recent"],
            )
            if group
            else None
        ),
    )


@router.get("", response_model=list[ClimbOut])
async def list_climbs(
    user: CurrentUser,
    session: DbSession,
    filter: Literal["mine", "roped-in", "friends"] = Query("mine"),
) -> list[ClimbOut]:
    today = local_today(user.timezone)
    climbs = await service.list_climbs(session, user, filter)
    return [await _out(session, c, user, today) for c in climbs]


@router.post("", response_model=ClimbOut, status_code=status.HTTP_201_CREATED)
async def create_climb(payload: CreateClimbIn, user: CurrentUser, session: DbSession) -> ClimbOut:
    climb = await service.create_climb(session, user, payload.model_dump(exclude_unset=True))
    return await _out(session, climb, user, local_today(user.timezone))


@router.get("/{climb_id}", response_model=ClimbOut)
async def get_climb(climb_id: str, user: CurrentUser, session: DbSession) -> ClimbOut:
    climb = await service.get_climb(session, climb_id, user)
    return await _out(session, climb, user, local_today(user.timezone))


@router.patch("/{climb_id}", response_model=ClimbOut)
async def update_climb(
    climb_id: str, payload: UpdateClimbIn, user: CurrentUser, session: DbSession
) -> ClimbOut:
    climb = await service.update_climb(
        session, user, climb_id, payload.model_dump(exclude_unset=True)
    )
    return await _out(session, climb, user, local_today(user.timezone))


@router.post("/{climb_id}/sessions", response_model=ClimbSessionOut)
async def log_session(
    climb_id: str,
    payload: LogSessionIn,
    user: CurrentUser,
    session: DbSession,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> JSONResponse:
    """Progress without a task. Moves climb state, so it is idempotent."""
    guard = idempotency.Idempotent(session, user.id, idempotency_key, "climbs.session")
    stored = await guard.existing_response()
    if stored is not None:
        body, code = stored
        return JSONResponse(body, status_code=code)

    await guard.claim()
    try:
        result = await service.log_session(
            session,
            user,
            climb_id,
            amount=payload.amount,
            note=payload.note,
            media_id=payload.media_id,
            logged_at=payload.logged_at,
        )
        out = ClimbSessionOut(
            climb=await _out(session, result["climb"], user, local_today(user.timezone)),
            milestone_reached=(
                MilestoneOut(**result["milestone_reached"]) if result["milestone_reached"] else None
            ),
        )
        body = jsonable_encoder(out, by_alias=True)
    except Exception:
        await guard.abandon()
        raise

    await guard.finish(200, body)
    return JSONResponse(body)


@router.post("/{climb_id}/invitation", response_model=ClimbOut)
async def respond_to_invitation(
    climb_id: str,
    user: CurrentUser,
    session: DbSession,
    accept: bool = Query(True),
) -> ClimbOut:
    """Answer a partner invitation.

    Not in the contract, which sends a climb_invite notification and then gives
    no way to reply to it. Contract gap.
    """
    climb = await service.respond_to_invitation(session, user, climb_id, accept)
    return await _out(session, climb, user, local_today(user.timezone))


@router.post("/{climb_id}/watchers", status_code=status.HTTP_204_NO_CONTENT)
async def add_watchers(
    climb_id: str, payload: WatchersIn, user: CurrentUser, session: DbSession
) -> Response:
    await service.set_watchers(session, user, climb_id, payload.user_ids)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/{climb_id}/watchers/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_watcher(
    climb_id: str, user_id: str, user: CurrentUser, session: DbSession
) -> Response:
    await service.remove_watcher(session, user, climb_id, user_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
