"""Tasks and the Today list."""

import logging
from datetime import date, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import gamification
from app.core.database import utcnow
from app.core.errors import NotFound
from app.core.timezones import local_date_of, local_today
from app.modules.tasks.enums import CategoryKey
from app.modules.tasks.models import Task
from app.modules.users.models import User

log = logging.getLogger(__name__)


async def get_task(session: AsyncSession, user: User, task_id: str) -> Task:
    task = await session.get(Task, task_id)
    # 404 rather than 403 for someone else's task: whether it exists is not
    # their business either.
    if task is None or task.user_id != user.id:
        raise NotFound("That task no longer exists.")
    return task


def _scheduled_day(user: User, due_at: datetime | None, explicit: date | None) -> date:
    """Which local day a task belongs to.

    An explicit date wins. Otherwise a timed task belongs to the local day its
    due time falls on, and an "Anytime" task lands on today.
    """
    if explicit is not None:
        return explicit
    if due_at is not None:
        return local_date_of(due_at, user.timezone)
    return local_today(user.timezone)


async def create_task(session: AsyncSession, user: User, data: dict) -> Task:
    category = CategoryKey(data.get("category") or CategoryKey.none)
    requires_proof = bool(data.get("requires_proof", False))
    due_at = data.get("due_at")

    task = Task(
        user_id=user.id,
        title=data["title"].strip(),
        category=category.value,
        # The server decides XP, never the client — otherwise a modified app
        # awards itself whatever it likes.
        xp=gamification.base_xp_for(category, requires_proof),
        scheduled_on=_scheduled_day(user, due_at, data.get("date")),
        due_at=due_at,
        all_day=bool(data.get("all_day", due_at is None)),
        requires_proof=requires_proof,
        share_to_feed=bool(data.get("share_to_feed", True)),
        climb_id=data.get("climb_id"),
    )
    session.add(task)
    await session.flush()
    return task


async def update_task(session: AsyncSession, user: User, task_id: str, changes: dict) -> Task:
    task = await get_task(session, user, task_id)

    for field in ("title", "all_day", "share_to_feed", "climb_id"):
        if field in changes:
            value = changes[field]
            setattr(task, field, value.strip() if isinstance(value, str) else value)

    if "due_at" in changes:
        task.due_at = changes["due_at"]

    # XP depends on category and proof, so recompute whenever either moves.
    if "category" in changes and changes["category"] is not None:
        task.category = CategoryKey(changes["category"]).value
    if "requires_proof" in changes and changes["requires_proof"] is not None:
        task.requires_proof = changes["requires_proof"]
    if "category" in changes or "requires_proof" in changes:
        # Already-completed tasks keep the value they were awarded at.
        if not task.completed:
            task.xp = gamification.base_xp_for(CategoryKey(task.category), task.requires_proof)

    if "date" in changes and changes["date"] is not None:
        task.scheduled_on = changes["date"]
    elif "due_at" in changes and changes["due_at"] is not None and "date" not in changes:
        task.scheduled_on = local_date_of(changes["due_at"], user.timezone)

    await session.flush()
    return task


async def delete_task(session: AsyncSession, user: User, task_id: str) -> None:
    task = await get_task(session, user, task_id)
    # Deleting a completed task does not claw back XP or break the streak: the
    # work happened, and punishing tidiness would be perverse.
    await session.delete(task)
    await session.flush()


async def list_day(session: AsyncSession, user: User, day: date | None) -> dict:
    """The Today list. Pending and completed together; the client splits them."""
    day = day or local_today(user.timezone)

    result = await session.execute(
        select(Task)
        .where(Task.user_id == user.id, Task.scheduled_on == day)
        .order_by(Task.completed, Task.due_at.nulls_last(), Task.created_at)
    )
    tasks = list(result.scalars())

    completed = [t for t in tasks if t.completed]
    xp_earned = await _xp_earned_on(session, user, day)
    multiplier = gamification.combo_multiplier(len(completed))

    return {
        "date": day,
        "tasks": tasks,
        "summary": {
            "total": len(tasks),
            "completed": len(completed),
            "xp_earned": xp_earned,
            "combo_multiplier": multiplier,
            # Null when no combo is running, per the contract.
            "combo_expires_at": (
                gamification.combo_expires_at(day, user.timezone) if multiplier > 1 else None
            ),
        },
    }


AGENDA_LIMIT = 100


async def agenda(session: AsyncSession, user: User) -> dict:
    """Everything pending outside of today, split at the caller's local day.

    Both sides are pending-only (completed tasks have nothing left to act on)
    and capped — a personal task list that runs past a hundred overdue items
    has bigger problems than pagination.
    """
    today = local_today(user.timezone)

    overdue_result = await session.execute(
        select(Task)
        .where(Task.user_id == user.id, Task.completed.is_(False), Task.scheduled_on < today)
        .order_by(Task.scheduled_on.desc())
        .limit(AGENDA_LIMIT)
    )
    upcoming_result = await session.execute(
        select(Task)
        .where(Task.user_id == user.id, Task.completed.is_(False), Task.scheduled_on > today)
        .order_by(Task.scheduled_on.asc())
        .limit(AGENDA_LIMIT)
    )
    return {"overdue": list(overdue_result.scalars()), "upcoming": list(upcoming_result.scalars())}


async def _xp_earned_on(session: AsyncSession, user: User, day: date) -> int:
    from app.modules.tasks.models import TaskCompletion

    result = await session.execute(
        select(func.coalesce(func.sum(TaskCompletion.xp_awarded), 0)).where(
            TaskCompletion.user_id == user.id,
            TaskCompletion.local_date == day,
            TaskCompletion.reversed_at.is_(None),
        )
    )
    return int(result.scalar() or 0)


async def completed_count_on(session: AsyncSession, user: User, day: date) -> int:
    from app.modules.tasks.models import TaskCompletion

    result = await session.execute(
        select(func.count())
        .select_from(TaskCompletion)
        .where(
            TaskCompletion.user_id == user.id,
            TaskCompletion.local_date == day,
            TaskCompletion.reversed_at.is_(None),
        )
    )
    return int(result.scalar() or 0)


async def to_out(session: AsyncSession, task: Task) -> dict:
    """Resolve the embedded partner on a shared task."""
    shared_with = None
    if task.shared_with_user_id:
        shared_with = await session.get(User, task.shared_with_user_id)
    return {"task": task, "shared_with": shared_with}


def touch(task: Task) -> None:
    task.updated_at = utcnow()
