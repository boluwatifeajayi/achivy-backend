from fastapi import APIRouter, Query, Response, status

from app.core.config import settings
from app.core.deps import CurrentUser, DbSession
from app.core.errors import ValidationFailed
from app.modules.messages import service
from app.modules.messages.schemas import (
    ConversationOut,
    ConversationPage,
    LastMessageOut,
    MarkReadIn,
    MessageOut,
    OpenConversationIn,
    ProofRefOut,
    SendMessageIn,
)
from app.modules.users.schemas import UserOut

router = APIRouter(tags=["messages"])


async def _conversation_out(session, conversation, viewer, unread: int) -> ConversationOut:
    return ConversationOut(
        id=conversation.id,
        kind=conversation.kind,
        title=await service.title_for(session, conversation, viewer),
        icon_key=conversation.icon_key,
        participants=[
            UserOut.from_user(p, viewer=viewer)
            for p in await service.participants_of(session, conversation.id)
        ],
        last_message=(
            LastMessageOut(
                preview=conversation.last_message_preview,
                sender_id=conversation.last_message_sender_id,
                sent_at=conversation.last_message_at,
            )
            if conversation.last_message_preview
            else None
        ),
        unread_count=unread,
    )


def _message_out(message, proofs: dict) -> MessageOut:
    return MessageOut(
        id=message.id,
        sender_id=message.sender_id,
        sent_at=message.sent_at,
        type=message.type,
        text=message.text,
        proof=(
            ProofRefOut(**proofs[message.post_id])
            if message.post_id and message.post_id in proofs
            else None
        ),
        client_id=message.client_id,
    )


@router.get("/conversations", response_model=list[ConversationOut])
async def list_conversations(user: CurrentUser, session: DbSession) -> list[ConversationOut]:
    """Inbox. Reads a denormalised unread counter rather than counting messages."""
    rows = await service.inbox(session, user)
    return [await _conversation_out(session, c, user, unread) for c, unread in rows]


@router.post("/conversations", response_model=ConversationOut)
async def open_conversation(
    payload: OpenConversationIn, user: CurrentUser, session: DbSession
) -> ConversationOut:
    """Body `{ userId }` opens or returns the existing direct thread; `{ groupId }`
    opens or returns the group's shared thread. Never a duplicate either way.
    """
    if payload.group_id:
        conversation = await service.open_group(session, user, payload.group_id)
    elif payload.user_id:
        conversation = await service.open_direct(session, user, payload.user_id)
    else:
        raise ValidationFailed("Provide a userId or a groupId.", field="userId")
    row = await service.participant_row(session, conversation.id, user.id)
    return await _conversation_out(session, conversation, user, row.unread_count if row else 0)


@router.get("/conversations/{conversation_id}/messages", response_model=ConversationPage)
async def list_messages(
    conversation_id: str,
    user: CurrentUser,
    session: DbSession,
    cursor: str | None = Query(None),
    limit: int = Query(30, ge=1, le=50),
) -> ConversationPage:
    page = await service.history(session, user, conversation_id, cursor, limit)
    row = await service.participant_row(session, conversation_id, user.id)
    return ConversationPage(
        conversation=await _conversation_out(
            session, page["conversation"], user, row.unread_count if row else 0
        ),
        data=[_message_out(m, page["proofs"]) for m in page["messages"]],
        next_cursor=page["next_cursor"],
        poll_interval_seconds=settings.poll_interval_seconds_chat,
    )


@router.post(
    "/conversations/{conversation_id}/messages",
    response_model=MessageOut,
    status_code=status.HTTP_201_CREATED,
)
async def send_message(
    conversation_id: str, payload: SendMessageIn, user: CurrentUser, session: DbSession
) -> MessageOut:
    message = await service.send(
        session,
        user,
        conversation_id,
        type_=payload.type,
        text=payload.text,
        post_id=payload.post_id,
        client_id=payload.client_id,
    )
    page = await service.history(session, user, conversation_id, None, 1)
    return _message_out(message, page["proofs"])


@router.post("/conversations/{conversation_id}/read", status_code=status.HTTP_204_NO_CONTENT)
async def mark_read(
    conversation_id: str, payload: MarkReadIn, user: CurrentUser, session: DbSession
) -> Response:
    await service.mark_read(session, user, conversation_id, payload.up_to_message_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
