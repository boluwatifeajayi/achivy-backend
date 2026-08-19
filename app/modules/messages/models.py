from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, TimestampMixin
from app.core.security import new_id


class Conversation(Base, TimestampMixin):
    __tablename__ = "conversations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    kind: Mapped[str] = mapped_column(String(10), default="direct", nullable=False)
    title: Mapped[str | None] = mapped_column(String(80))
    icon_key: Mapped[str | None] = mapped_column(String(30))
    # Unique (like pair_key below) so two members opening a group's chat for
    # the first time at once can't create two threads for the same group.
    group_id: Mapped[str | None] = mapped_column(String(60), unique=True, index=True)

    # Denormalised so the inbox never joins to messages. The header's unread
    # dot reads this on every app open, so it has to be cheap.
    last_message_preview: Mapped[str | None] = mapped_column(String(120))
    last_message_sender_id: Mapped[str | None] = mapped_column(String(36))
    last_message_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)

    # Direct threads are deduplicated on a sorted pair of user ids, so opening
    # a thread twice cannot create two of them.
    pair_key: Mapped[str | None] = mapped_column(String(80), unique=True, index=True)


class ConversationParticipant(Base, TimestampMixin):
    __tablename__ = "conversation_participants"
    __table_args__ = (
        UniqueConstraint(
            "conversation_id",
            "user_id",
            name="uq_conversation_participants_conversation_id_user_id",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    conversation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("conversations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    unread_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Message(Base, TimestampMixin):
    __tablename__ = "messages"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    conversation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("conversations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    sender_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    type: Mapped[str] = mapped_column(String(10), default="text", nullable=False)
    text: Mapped[str | None] = mapped_column(Text)
    post_id: Mapped[str | None] = mapped_column(String(36))

    # Echoed back so the optimistic bubble is replaced rather than duplicated.
    client_id: Mapped[str | None] = mapped_column(String(64), index=True)
