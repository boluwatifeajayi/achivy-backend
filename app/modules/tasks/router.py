from datetime import date

from fastapi import APIRouter, Query, Response, status

from app.core.deps import CurrentUser, DbSession
from app.modules.tasks import service
from app.modules.tasks.schemas import (
    CreateTaskIn,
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
