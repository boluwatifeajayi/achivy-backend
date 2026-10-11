from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, TimestampMixin
from app.core.security import new_id


class RefreshToken(Base, TimestampMixin):
    """Rotating refresh tokens with reuse detection.

    A token may be redeemed exactly once. Presenting a spent token means it
    leaked, so the whole family is revoked and the user must sign in again.
    Only the sha256 is stored — a database dump does not yield live sessions.
    """

    __tablename__ = "refresh_tokens"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    family_id: Mapped[str] = mapped_column(String(36), index=True, nullable=False)

    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # What this token was rotated into. Whether that replacement was ever used
    # is how a lost response is told apart from a stolen token: a thief uses
    # what they were given, a client that never received it cannot.
    replaced_by_id: Mapped[str | None] = mapped_column(String(36))


class PasswordResetToken(Base, TimestampMixin):
    __tablename__ = "password_reset_tokens"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # What the code unlocks. One table serves every emailed-code flow; the
    # purpose keeps a password-reset code from authorising an account deletion.
    purpose: Mapped[str] = mapped_column(
        String(30), default="password_reset", server_default="password_reset", nullable=False
    )
    # Wrong guesses against this code. A six-digit code has only a million
    # values, so the attempt cap — not the hash — is what protects it.
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)


class OAuthIdentity(Base, TimestampMixin):
    """Apple / Google account links. Written now, exercised later."""

    __tablename__ = "oauth_identities"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    provider: Mapped[str] = mapped_column(String(20), nullable=False)
    subject: Mapped[str] = mapped_column(String(255), index=True, nullable=False)
