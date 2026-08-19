from datetime import date
from typing import Annotated

from fastapi import APIRouter, Header, Query, Response, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

from app.core import idempotency
from app.core.deps import CurrentUser, DbSession
from app.modules.tasks import completion, service
from app.modules.tasks.schemas import (
    AgendaOut,
    AwardsOut,
    BadgeOut,
    CompleteTaskIn,
    CompletionOut,
    CreateTaskIn,
    PostSummaryOut,
    StreakOut,
    TaskOut,
    TodayOut,
    TodaySummary,
    UpdateTaskIn,
)
from app.modules.users.schemas import UserOut

router = APIRouter(prefix="/tasks", tags=["tasks"])


async def _task_out(session, task) -> TaskOut:
    resolved = await service.to_out(session, task)
    out = TaskOut.model_validate(task)
    if resolved["shared_with"] is not None:
        out.shared_with = UserOut.from_user(resolved["shared_with"])
    return out


@router.get("", response_model=TodayOut)
async def today(
    user: CurrentUser,
    session: DbSession,
    date_: date | None = Query(
        None,
        alias="date",
        description="Local day. Defaults to the caller's today in their own timezone.",
    ),
) -> TodayOut:
    day = await service.list_day(session, user, date_)
    return TodayOut(
        date=day["date"],
        tasks=[await _task_out(session, t) for t in day["tasks"]],
        summary=TodaySummary(**day["summary"]),
    )


@router.get("/agenda", response_model=AgendaOut)
async def agenda(user: CurrentUser, session: DbSession) -> AgendaOut:
    """Everything pending outside of today — Past and Later tabs.

    New endpoint, not yet exercised by a test. See TASKS.md Phase 3.
    """
    result = await service.agenda(session, user)
    return AgendaOut(
        overdue=[await _task_out(session, t) for t in result["overdue"]],
        upcoming=[await _task_out(session, t) for t in result["upcoming"]],
    )


@router.post("", response_model=TaskOut, status_code=status.HTTP_201_CREATED)
async def create_task(payload: CreateTaskIn, user: CurrentUser, session: DbSession) -> TaskOut:
    task = await service.create_task(session, user, payload.model_dump(exclude_unset=True))
    return await _task_out(session, task)


@router.patch("/{task_id}", response_model=TaskOut)
async def update_task(
    task_id: str, payload: UpdateTaskIn, user: CurrentUser, session: DbSession
) -> TaskOut:
    task = await service.update_task(session, user, task_id, payload.model_dump(exclude_unset=True))
    return await _task_out(session, task)


@router.delete("/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_task(task_id: str, user: CurrentUser, session: DbSession) -> Response:
    await service.delete_task(session, user, task_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


IdempotencyKey = Annotated[
    str | None,
    Header(
        alias="Idempotency-Key",
        description="Replaying a key within 24 hours returns the original response.",
    ),
]


async def _completion_out(session, result: dict) -> CompletionOut:
    return CompletionOut(
        task=await _task_out(session, result["task"]),
        post=PostSummaryOut.model_validate(result["post"]) if result["post"] else None,
        awards=AwardsOut(**result["awards"]),
        streak=StreakOut(**result["streak"]),
        climb=result["climb"],
        badges_earned=[BadgeOut(**b) for b in result["badges_earned"]],
    )


@router.post("/{task_id}/complete", response_model=CompletionOut)
async def complete_task(
    task_id: str,
    payload: CompleteTaskIn,
    user: CurrentUser,
    session: DbSession,
    idempotency_key: IdempotencyKey = None,
) -> JSONResponse:
    """The one transaction that moves XP, coins, streak, climb and the feed."""
    return await _run_completion(
        session,
        user,
        idempotency_key,
        "tasks.complete",
        lambda: completion.complete_task(
            session,
            user,
            task_id,
            completed_at=payload.completed_at,
            media_id=payload.media_id,
            caption=payload.caption,
            audience=payload.audience,
        ),
    )


@router.post("/{task_id}/uncomplete", response_model=CompletionOut)
async def uncomplete_task(
    task_id: str,
    user: CurrentUser,
    session: DbSession,
    idempotency_key: IdempotencyKey = None,
) -> JSONResponse:
    """Reverses the award, deletes the generated post, and returns the same
    envelope as completion so balances stay in sync."""
    return await _run_completion(
        session,
        user,
        idempotency_key,
        "tasks.uncomplete",
        lambda: completion.uncomplete_task(session, user, task_id),
    )


async def _run_completion(session, user, key, endpoint, work) -> JSONResponse:
    """Claim the idempotency key, do the work, store the response.

    Claiming before the work is what makes a duplicate retry wait for the
    original rather than race it.
    """
    guard = idempotency.Idempotent(session, user.id, key, endpoint)

    stored = await guard.existing_response()
    if stored is not None:
        body, status_code = stored
        return JSONResponse(body, status_code=status_code)

    await guard.claim()
    try:
        result = await work()
        body = jsonable_encoder(await _completion_out(session, result), by_alias=True)
    except Exception:
        await guard.abandon()
        raise

    await guard.finish(200, body)
    return JSONResponse(body)
