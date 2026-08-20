"""Climbs: progress, pace, partners and watchers."""

import logging
import math
from datetime import date, datetime

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import utcnow
from app.core.errors import Forbidden, NotFound, ValidationFailed
from app.core.events import bus
from app.modules.climbs.models import (
    Climb,
    ClimbMilestone,
    ClimbPartner,
    ClimbSession,
    ClimbWatcher,
)
from app.modules.users.models import User

log = logging.getLogger(__name__)

# How far ahead or behind schedule counts as off-pace rather than on it.
PACE_TOLERANCE = 0.10


async def _partner_row(session: AsyncSession, climb_id: str) -> ClimbPartner | None:
    result = await session.execute(select(ClimbPartner).where(ClimbPartner.climb_id == climb_id))
    return result.scalars().first()


async def participants(session: AsyncSession, climb: Climb) -> set[str]:
    """Who may see and log to this climb."""
    ids = {climb.owner_id}
    if climb.group_id:
        # Read live, like the group's own weekly goal — whoever is in the
        # group right now can contribute, no separate invite/accept step.
        from app.modules.groups.service import member_ids

        ids.update(await member_ids(session, climb.group_id))
    else:
        partner = await _partner_row(session, climb.id)
        if partner is not None and partner.status == "accepted":
            ids.add(partner.user_id)
    return ids


async def can_view(session: AsyncSession, climb: Climb, viewer: User) -> bool:
    if viewer.id in await participants(session, climb):
        return True
    if climb.visibility == "private":
        return False
    if climb.visibility == "partner":
        # An invited-but-unanswered partner still needs to see what they were
        # invited to.
        partner = await _partner_row(session, climb.id)
        return partner is not None and partner.user_id == viewer.id
    # "friends" widens in phase 6 once the follow graph exists.
    from app.modules.social.service import is_following

    return await is_following(session, viewer.id, climb.owner_id)


async def get_climb(session: AsyncSession, climb: Climb | str, viewer: User) -> Climb:
    climb_obj = climb if isinstance(climb, Climb) else await session.get(Climb, climb)
    # 404 rather than 403 where existence itself is private.
    if climb_obj is None or not await can_view(session, climb_obj, viewer):
        raise NotFound("That climb no longer exists.")
    return climb_obj


def weeks_left(finish_by: date | None, today: date) -> int | None:
    if finish_by is None:
        return None
    return max(0, math.ceil((finish_by - today).days / 7))


def pace(climb: Climb, today: date) -> str | None:
    """Progress against elapsed time. Null without a deadline — there is
    nothing to be ahead or behind of."""
    if climb.finish_by is None or climb.target <= 0:
        return None

    start = climb.created_at.date()
    total_days = (climb.finish_by - start).days
    if total_days <= 0:
        return "ahead" if climb.current >= climb.target else "behind"

    elapsed = max(0, min(total_days, (today - start).days))
    expected = elapsed / total_days
    actual = climb.current / climb.target

    if actual >= expected + PACE_TOLERANCE:
        return "ahead"
    if actual <= expected - PACE_TOLERANCE:
        return "behind"
    return "on pace"


async def build_out(session: AsyncSession, climb: Climb, viewer: User, today: date) -> dict:
    """Everything the client needs, with the computed fields resolved."""
    milestones = (
        (
            await session.execute(
                select(ClimbMilestone)
                .where(ClimbMilestone.climb_id == climb.id)
                .order_by(ClimbMilestone.position, ClimbMilestone.at_value)
            )
        )
        .scalars()
        .all()
    )

    next_id = next((m.id for m in milestones if not m.done), None)
    milestone_out = [
        {"id": m.id, "label": m.label, "done": m.done, "next": m.id == next_id} for m in milestones
    ]

    watchers = (
        (
            await session.execute(
                select(User)
                .join(ClimbWatcher, ClimbWatcher.user_id == User.id)
                .where(ClimbWatcher.climb_id == climb.id)
            )
        )
        .scalars()
        .all()
    )

    shared = None
    group_out = None
    if climb.group_id:
        from app.modules.groups.service import get_group, member_ids

        group = await get_group(session, climb.group_id)
        contributors = []
        for member_id in await member_ids(session, climb.group_id):
            member_user = await session.get(User, member_id)
            if member_user is None:
                continue
            contributors.append(
                {
                    "user": member_user,
                    "contribution": await contribution(session, climb.id, member_id),
                }
            )
        contributors.sort(key=lambda c: c["contribution"], reverse=True)
        group_out = {
            "group_id": climb.group_id,
            "group_name": group.name,
            "contributors": contributors,
            "recent": await recent_logs(session, climb.id),
        }
    else:
        partner_row = await _partner_row(session, climb.id)
        if partner_row is not None:
            partner_user = await session.get(User, partner_row.user_id)
            other_id = climb.owner_id if viewer.id == partner_row.user_id else partner_row.user_id
            shared = {
                "partner": partner_user
                if viewer.id != partner_row.user_id
                else await session.get(User, climb.owner_id),
                "mine": await contribution(session, climb.id, viewer.id),
                "theirs": await contribution(session, climb.id, other_id),
                "status": partner_row.status,
                "recent": await recent_logs(session, climb.id),
            }

    return {
        "climb": climb,
        "milestones": milestone_out,
        "watchers": watchers,
        "shared": shared,
        "group": group_out,
        "weeks_left": weeks_left(climb.finish_by, today),
        "on_pace": pace(climb, today),
    }


async def contribution(session: AsyncSession, climb_id: str, user_id: str) -> int:
    result = await session.execute(
        select(func.coalesce(func.sum(ClimbSession.amount), 0)).where(
            ClimbSession.climb_id == climb_id, ClimbSession.user_id == user_id
        )
    )
    return int(result.scalar() or 0)


async def recent_logs(session: AsyncSession, climb_id: str, limit: int = 5) -> list[dict]:
    rows = (
        await session.execute(
            select(ClimbSession, User.name)
            .join(User, User.id == ClimbSession.user_id)
            .where(ClimbSession.climb_id == climb_id)
            .order_by(ClimbSession.logged_at.desc())
            .limit(limit)
        )
    ).all()
    return [
        {
            "user_id": s.user_id,
            "name": name,
            "note": s.note,
            "logged_at": s.logged_at,
        }
        for s, name in rows
    ]


async def create_climb(session: AsyncSession, user: User, data: dict) -> Climb:
    if data.get("visibility") == "partner" and not data.get("partner_user_id"):
        raise ValidationFailed("Choose someone to climb with.", field="partnerUserId")

    group_id = data.get("group_id")
    if data.get("visibility") == "group":
        if not group_id:
            raise ValidationFailed("Choose a group to climb with.", field="groupId")
        from app.modules.groups.service import get_group, is_member

        await get_group(session, group_id)  # 404s if it doesn't exist
        if not await is_member(session, group_id, user.id):
            raise ValidationFailed("Join the group first.", field="groupId")
    else:
        group_id = None

    climb = Climb(
        owner_id=user.id,
        title=data["title"].strip(),
        description=(data.get("description") or None),
        category=str(data.get("category") or "none"),
        measure=data.get("measure", "count"),
        target=data["target"],
        unit=data.get("unit", "sessions"),
        visibility=data.get("visibility", "friends"),
        finish_by=data.get("finish_by"),
        group_id=group_id,
    )
    session.add(climb)
    await session.flush()

    for position, milestone in enumerate(data.get("milestones") or []):
        session.add(
            ClimbMilestone(
                climb_id=climb.id,
                label=milestone["label"],
                at_value=milestone["at_value"],
                position=position,
            )
        )

    partner_id = data.get("partner_user_id")
    if partner_id:
        if partner_id == user.id:
            raise ValidationFailed("Pick someone else to climb with.", field="partnerUserId")
        if await session.get(User, partner_id) is None:
            raise ValidationFailed("That person was not found.", field="partnerUserId")
        # Invitation, not fait accompli: theirs stays 0 until they accept.
        session.add(ClimbPartner(climb_id=climb.id, user_id=partner_id, status="invited"))
        await bus.emit(
            "climb.invited",
            session=session,
            target_id=partner_id,
            actor_id=user.id,
            climb_id=climb.id,
            title=climb.title,
        )

    await session.flush()
    return climb


async def update_climb(session: AsyncSession, user: User, climb_id: str, changes: dict) -> Climb:
    climb = await session.get(Climb, climb_id)
    if climb is None:
        raise NotFound("That climb no longer exists.")
    if climb.owner_id != user.id:
        raise Forbidden("Only the owner can change a climb.")

    if "target" in changes and changes["target"] is not None:
        if changes["target"] < climb.current:
            raise ValidationFailed(
                "That target is below what you have already done.", field="target"
            )
        climb.target = changes["target"]

    for field in ("title", "description", "unit", "visibility", "finish_by"):
        if field in changes:
            value = changes[field]
            setattr(climb, field, value.strip() if isinstance(value, str) else value)

    await session.flush()
    return climb


async def log_session(
    session: AsyncSession,
    user: User,
    climb_id: str,
    *,
    amount: int = 1,
    note: str | None = None,
    media_id: str | None = None,
    logged_at: datetime | None = None,
    source: str = "session",
    task_id: str | None = None,
) -> dict:
    climb = await session.get(Climb, climb_id)
    if climb is None:
        raise NotFound("That climb no longer exists.")

    if user.id not in await participants(session, climb):
        # Logging a session is an acceptance. Someone invited to a climb who
        # goes and does the work has answered the invitation more clearly than
        # any button would, and refusing it loses the session they just did —
        # which is exactly what happened in production: two 403s, and a
        # partner stuck on "invited" because nothing ever calls the accept
        # endpoint.
        invited = await session.execute(
            select(ClimbPartner).where(
                ClimbPartner.climb_id == climb.id,
                ClimbPartner.user_id == user.id,
                ClimbPartner.status == "invited",
            )
        )
        pending = invited.scalar_one_or_none()
        if pending is None:
            raise Forbidden("You are not on that climb.")
        pending.status = "accepted"
        pending.responded_at = utcnow()
        await session.flush()
        log.info("climb %s accepted implicitly by logging a session", climb.id)

    session.add(
        ClimbSession(
            climb_id=climb.id,
            user_id=user.id,
            amount=amount,
            note=note,
            media_id=media_id,
            source=source,
            task_id=task_id,
            logged_at=logged_at or utcnow(),
        )
    )

    # Clamp at target; never exceed it.
    climb.current = min(climb.target, climb.current + amount)
    if climb.current >= climb.target and climb.completed_at is None:
        climb.completed_at = utcnow()

    milestone_reached = None
    milestones = (
        (
            await session.execute(
                select(ClimbMilestone)
                .where(
                    ClimbMilestone.climb_id == climb.id,
                    ClimbMilestone.done.is_(False),
                    ClimbMilestone.at_value <= climb.current,
                )
                .order_by(ClimbMilestone.at_value)
            )
        )
        .scalars()
        .all()
    )
    for milestone in milestones:
        milestone.done = True
        milestone.done_at = utcnow()
        milestone_reached = {
            "id": milestone.id,
            "label": milestone.label,
            "done": True,
            "next": False,
        }

    await session.flush()

    # Watchers are notified when you log — and, from phase 14, when you go quiet.
    recipients = (await participants(session, climb)) | set(
        (
            await session.execute(
                select(ClimbWatcher.user_id).where(ClimbWatcher.climb_id == climb.id)
            )
        ).scalars()
    )
    recipients.discard(user.id)
    if recipients:
        await bus.emit(
            "climb.logged",
            session=session,
            actor_id=user.id,
            climb_id=climb.id,
            title=climb.title,
            recipients=list(recipients),
        )

    return {"climb": climb, "milestone_reached": milestone_reached}


async def reverse_session(session: AsyncSession, task_id: str) -> None:
    """Undo the increment a task completion made."""
    rows = (
        (await session.execute(select(ClimbSession).where(ClimbSession.task_id == task_id)))
        .scalars()
        .all()
    )
    for row in rows:
        climb = await session.get(Climb, row.climb_id)
        if climb is not None:
            climb.current = max(0, climb.current - row.amount)
            if climb.current < climb.target:
                climb.completed_at = None
        await session.delete(row)
    await session.flush()


async def respond_to_invitation(
    session: AsyncSession, user: User, climb_id: str, accept: bool
) -> Climb:
    """Accept or decline a partner invitation.

    The contract sends a climb_invite notification but never gives a way to
    answer it — contract gap.
    """
    partner = await session.execute(
        select(ClimbPartner).where(
            ClimbPartner.climb_id == climb_id, ClimbPartner.user_id == user.id
        )
    )
    row = partner.scalar_one_or_none()
    if row is None:
        raise NotFound("That invitation no longer exists.")
    if row.status != "invited":
        raise ValidationFailed("You have already answered that invitation.")

    row.status = "accepted" if accept else "declined"
    row.responded_at = utcnow()
    await session.flush()

    climb = await session.get(Climb, climb_id)
    return climb


async def set_watchers(
    session: AsyncSession, user: User, climb_id: str, user_ids: list[str]
) -> None:
    climb = await session.get(Climb, climb_id)
    if climb is None or climb.owner_id != user.id:
        raise NotFound("That climb no longer exists.")

    existing = set(
        (
            await session.execute(
                select(ClimbWatcher.user_id).where(ClimbWatcher.climb_id == climb_id)
            )
        ).scalars()
    )
    for user_id in user_ids:
        if user_id in existing or await session.get(User, user_id) is None:
            continue
        session.add(ClimbWatcher(climb_id=climb_id, user_id=user_id))
    await session.flush()


async def remove_watcher(session: AsyncSession, user: User, climb_id: str, user_id: str) -> None:
    climb = await session.get(Climb, climb_id)
    if climb is None or climb.owner_id != user.id:
        raise NotFound("That climb no longer exists.")
    row = await session.execute(
        select(ClimbWatcher).where(
            ClimbWatcher.climb_id == climb_id, ClimbWatcher.user_id == user_id
        )
    )
    watcher = row.scalar_one_or_none()
    if watcher is not None:
        await session.delete(watcher)
        await session.flush()


async def list_climbs(session: AsyncSession, user: User, filter_: str) -> list[Climb]:
    if filter_ == "roped-in":
        from app.modules.groups.service import my_group_ids

        partner_climbs = select(ClimbPartner.climb_id).where(
            ClimbPartner.user_id == user.id, ClimbPartner.status.in_(("invited", "accepted"))
        )
        owned_shared = select(ClimbPartner.climb_id)
        my_groups = await my_group_ids(session, user.id)
        conditions = [
            Climb.id.in_(partner_climbs),
            (Climb.owner_id == user.id) & (Climb.id.in_(owned_shared)),
        ]
        if my_groups:
            conditions.append(Climb.group_id.in_(my_groups))
        query = select(Climb).where(or_(*conditions))
    elif filter_ == "friends":
        from app.modules.social.service import following_ids

        followed = await following_ids(session, user.id)
        if not followed:
            return []
        query = select(Climb).where(Climb.owner_id.in_(followed), Climb.visibility == "friends")
    else:
        # "mine" excludes anything shared — 1:1 partner or group.
        shared_ids = select(ClimbPartner.climb_id)
        query = select(Climb).where(
            Climb.owner_id == user.id, Climb.id.not_in(shared_ids), Climb.group_id.is_(None)
        )

    result = await session.execute(query.order_by(Climb.created_at.desc()))
    return list(result.scalars())
