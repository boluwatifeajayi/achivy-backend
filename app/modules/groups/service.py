"""Groups: membership, weekly goals and the member leaderboard."""

import logging
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Forbidden, NotFound
from app.core.security import new_id
from app.modules.groups.models import Group, GroupGoal, GroupMember
from app.modules.tasks.models import TaskCompletion
from app.modules.users.models import User

log = logging.getLogger(__name__)

MEMBER_PREVIEW = 8
LEADERBOARD_SIZE = 5


def week_bounds(today: date | None = None) -> tuple[datetime, datetime]:
    """Monday-first, in UTC.

    Group weeks are shared, so they cannot follow any one member's timezone —
    the alternative is a leaderboard where members disagree about when the week
    ended.
    """
    today = today or datetime.now(UTC).date()
    monday = today - timedelta(days=today.weekday())
    start = datetime.combine(monday, time.min, tzinfo=UTC)
    return start, start + timedelta(days=7)


async def get_group(session: AsyncSession, group_id: str) -> Group:
    group = await session.get(Group, group_id)
    if group is None:
        raise NotFound("That group no longer exists.")
    return group


async def is_member(session: AsyncSession, group_id: str, user_id: str) -> bool:
    result = await session.execute(
        select(GroupMember.id).where(
            GroupMember.group_id == group_id, GroupMember.user_id == user_id
        )
    )
    return result.scalar_one_or_none() is not None


async def member_ids(session: AsyncSession, group_id: str) -> list[str]:
    result = await session.execute(
        select(GroupMember.user_id).where(GroupMember.group_id == group_id)
    )
    return list(result.scalars())


async def my_group_ids(session: AsyncSession, user_id: str) -> list[str]:
    result = await session.execute(
        select(GroupMember.group_id).where(GroupMember.user_id == user_id)
    )
    return list(result.scalars())


async def list_groups(
    session: AsyncSession, user: User, filter_: str, q: str | None = None
) -> list[Group]:
    mine = await my_group_ids(session, user.id)

    if filter_ == "mine":
        if not mine:
            return []
        query = select(Group).where(Group.id.in_(mine))
    else:
        query = select(Group).where(Group.is_public.is_(True))
        if q and q.strip():
            pattern = f"%{q.strip().lower()}%"
            query = query.where(
                func.lower(Group.name).like(pattern) | func.lower(Group.description).like(pattern)
            )

    result = await session.execute(query.order_by(Group.member_count.desc(), Group.name))
    return list(result.scalars())


async def create(
    session: AsyncSession, user: User, *, name: str, description: str | None, icon_key: str
) -> Group:
    """User-created groups are public by default — same as the editorial
    ones — so they show up in discover for anyone to find and join. The
    creator becomes its first member, with `role="owner"` marking who can
    eventually manage it (no owner-only actions exist yet beyond that flag)."""
    group = Group(
        id=new_id(),
        name=name.strip(),
        description=description.strip() if description else None,
        icon_key=icon_key,
        member_count=1,
        is_public=True,
        owner_id=user.id,
    )
    session.add(group)
    await session.flush()
    session.add(GroupMember(group_id=group.id, user_id=user.id, role="owner"))
    await session.flush()
    return group


async def weekly_goal(session: AsyncSession, group: Group) -> dict | None:
    goal = (
        await session.execute(
            select(GroupGoal)
            .where(GroupGoal.group_id == group.id)
            .order_by(GroupGoal.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if goal is None:
        return None

    members = await member_ids(session, group.id)
    if not members:
        return {"done": 0, "target": goal.target, "label": goal.label}

    start, end = week_bounds()
    conditions = [
        TaskCompletion.user_id.in_(members),
        TaskCompletion.completed_at >= start,
        TaskCompletion.completed_at < end,
        TaskCompletion.reversed_at.is_(None),
    ]
    if goal.metric == "completions_before_hour" and goal.metric_param is not None:
        # Approximated in UTC. Doing it per-member-timezone needs a stored
        # local hour on the completion; noted as a product decision.
        conditions.append(func.extract("hour", TaskCompletion.completed_at) < goal.metric_param)

    done = await session.execute(
        select(func.count()).select_from(TaskCompletion).where(*conditions)
    )
    return {"done": int(done.scalar() or 0), "target": goal.target, "label": goal.label}


async def leaderboard(session: AsyncSession, group_id: str) -> list[dict]:
    """Top members by XP earned this week — same shape as the league."""
    members = await member_ids(session, group_id)
    if not members:
        return []

    start, end = week_bounds()
    rows = (
        await session.execute(
            select(User, func.coalesce(func.sum(TaskCompletion.xp_awarded), 0).label("xp"))
            .join(
                TaskCompletion,
                (TaskCompletion.user_id == User.id)
                & (TaskCompletion.completed_at >= start)
                & (TaskCompletion.completed_at < end)
                & (TaskCompletion.reversed_at.is_(None)),
                isouter=True,
            )
            .where(User.id.in_(members))
            .group_by(User.id)
            .order_by(func.coalesce(func.sum(TaskCompletion.xp_awarded), 0).desc(), User.name)
            .limit(LEADERBOARD_SIZE)
        )
    ).all()

    return [{"rank": i + 1, "user": user, "xp": int(xp)} for i, (user, xp) in enumerate(rows)]


async def member_preview(
    session: AsyncSession, group_id: str, limit: int = MEMBER_PREVIEW
) -> list[User]:
    result = await session.execute(
        select(User)
        .join(GroupMember, GroupMember.user_id == User.id)
        .where(GroupMember.group_id == group_id)
        .order_by(GroupMember.created_at)
        .limit(limit)
    )
    return list(result.scalars())


async def join(session: AsyncSession, user: User, group_id: str) -> dict:
    group = await get_group(session, group_id)

    if not await is_member(session, group_id, user.id):
        try:
            session.add(GroupMember(group_id=group_id, user_id=user.id))
            await session.flush()
            group.member_count += 1
        except IntegrityError:
            await session.rollback()  # joining twice is not an error

    return {"joined": True, "member_count": group.member_count}


async def leave(session: AsyncSession, user: User, group_id: str) -> dict:
    group = await get_group(session, group_id)

    row = (
        await session.execute(
            select(GroupMember).where(
                GroupMember.group_id == group_id, GroupMember.user_id == user.id
            )
        )
    ).scalar_one_or_none()

    if row is not None:
        await session.delete(row)
        group.member_count = max(0, group.member_count - 1)
        await session.flush()

    return {"joined": False, "member_count": group.member_count}


async def assert_member(session: AsyncSession, user: User, group_id: str) -> Group:
    group = await get_group(session, group_id)
    if not await is_member(session, group_id, user.id):
        raise Forbidden("Join the group to see its feed.")
    return group
