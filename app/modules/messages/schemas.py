import datetime as dt
from typing import Literal

from pydantic import Field, model_validator

from app.core.schemas import Schema
from app.modules.users.schemas import UserOut


class ProofRefOut(Schema):
    post_id: str
    title: str
    completed_at: dt.datetime | None = None
    xp: int = 0
    photo_url: str | None = None
    photo_blurhash: str | None = None


class MessageOut(Schema):
    id: str
    # senderId, never from: "me" | "them". Perspective belongs to the reader,
    # and a cached "me" is a data leak waiting to happen.
    sender_id: str
    sent_at: dt.datetime
    type: Literal["text", "proof"]
    text: str | None = None
    proof: ProofRefOut | None = None
    client_id: str | None = None


class LastMessageOut(Schema):
    preview: str
    sender_id: str | None = None
    sent_at: dt.datetime | None = None


class ConversationOut(Schema):
    id: str
    kind: Literal["direct", "group"]
    title: str
    icon_key: str | None = None
    participants: list[UserOut] = []
    last_message: LastMessageOut | None = None
    unread_count: int = 0


class ConversationPage(Schema):
    conversation: ConversationOut
    data: list[MessageOut]
    next_cursor: str | None = None
    # The client polls while a thread is open; realtime is deferred.
    poll_interval_seconds: int = 4


class SendMessageIn(Schema):
    type: Literal["text", "proof"] = "text"
    text: str | None = Field(default=None, max_length=2000)
    post_id: str | None = None
    client_id: str | None = Field(default=None, max_length=64)

    @model_validator(mode="after")
    def _one_payload(self) -> "SendMessageIn":
        if self.type == "text" and not (self.text or "").strip():
            raise ValueError("A text message needs some text.")
        if self.type == "proof" and not self.post_id:
            raise ValueError("A proof message needs a postId.")
        return self


class OpenConversationIn(Schema):
    # Exactly one of these — a direct thread with a person, or the shared
    # thread for a group. New `group_id` path, not yet exercised by a test —
    # see achivy-backend TASKS.md Phase 8/9.
    user_id: str | None = None
    group_id: str | None = None


class MarkReadIn(Schema):
    up_to_message_id: str | None = None
