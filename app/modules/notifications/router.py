from fastapi import APIRouter, Query

from app.core.deps import CurrentUser, DbSession
from app.modules.notifications import service
from app.modules.notifications.schemas import (
    MarkReadIn,
    NotificationOut,
    NotificationPage,
    TargetOut,
    UnreadOut,
)
from app.modules.users.schemas import UserOut

router = APIRouter(prefix="/notifications", tags=["notifications"])


@router.get("", response_model=NotificationPage)
async def list_notifications(
    user: CurrentUser,
    session: DbSession,
    cursor: str | None = Query(None),
    limit: int = Query(20, ge=1, le=50),
) -> NotificationPage:
    """Structured, never pre-rendered: the client owns the sentence and the
    icon, the server owns the facts."""
    result = await service.page(session, user, cursor, limit)
    return NotificationPage(
        data=[
            NotificationOut(
                id=n.id,
                type=n.type,
                actors=[UserOut.from_user(a, viewer=user) for a in result["actors"].get(n.id, [])],
                actor_count=n.actor_count,
                target=TargetOut(type=n.target_type, id=n.target_id, title=n.target_title),
                created_at=n.latest_at,
                read_at=n.read_at,
            )
            for n in result["rows"]
        ],
        unread_count=result["unread_count"],
        next_cursor=result["next_cursor"],
    )


@router.post("/read", response_model=UnreadOut)
async def mark_read(payload: MarkReadIn, user: CurrentUser, session: DbSession) -> UnreadOut:
    remaining = await service.mark_read(session, user, payload.ids, payload.all)
    return UnreadOut(unread_count=remaining)
