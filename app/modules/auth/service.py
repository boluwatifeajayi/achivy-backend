"""Auth: signup, sessions, refresh rotation, password reset."""

import logging
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.email import get_mailer, messages
from app.core.config import settings
from app.core.database import utcnow
from app.core.deps import get_user_by_email, get_user_by_handle
from app.core.errors import EmailTaken, HandleTaken, InvalidCredentials, TokenInvalid
from app.core.security import (
    create_access_token,
    generate_refresh_token,
    generate_url_token,
    hash_password,
    hash_token,
    new_id,
    verify_password,
)
from app.modules.auth.models import PasswordResetToken, RefreshToken
from app.modules.users.models import User, UserSettings

log = logging.getLogger(__name__)

ACCOUNT_GRACE_DAYS = 30


async def create_user(
    session: AsyncSession, *, email: str, name: str, handle: str, password: str | None
) -> User:
    email = email.lower().strip()
    handle = handle.lower().strip()

    if await get_user_by_email(session, email):
        raise EmailTaken()
    if await get_user_by_handle(session, handle):
        raise HandleTaken()

    user = User(
        email=email,
        name=name.strip(),
        handle=handle,
        password_hash=hash_password(password) if password else None,
        agreed_to_terms_at=utcnow(),
    )
    user.settings = UserSettings()
    session.add(user)

    try:
        await session.flush()
    except IntegrityError as exc:
        # The checks above lose to a race: two signups can pass them in the
        # same instant and only the unique index settles it. The contract
        # names this case explicitly for handles.
        await session.rollback()
        constraint = str(getattr(exc.orig, "constraint_name", "") or exc)
        if "handle" in constraint:
            raise HandleTaken() from exc
        if "email" in constraint:
            raise EmailTaken() from exc
        raise

    return user


async def issue_session(
    session: AsyncSession,
    user: User,
    family_id: str | None = None,
    replaces: RefreshToken | None = None,
) -> tuple[str, str, int]:
    """Returns (access_token, refresh_token, expires_in)."""
    access, expires_in = create_access_token(user.id)
    raw_refresh, refresh_hash = generate_refresh_token()

    issued = RefreshToken(
        user_id=user.id,
        token_hash=refresh_hash,
        family_id=family_id or new_id(),
        expires_at=utcnow() + timedelta(days=settings.refresh_token_ttl_days),
    )
    session.add(issued)
    await session.flush()

    # Recording what replaced what is what lets a lost rotation be told apart
    # from a stolen token later.
    if replaces is not None:
        replaces.replaced_by_id = issued.id
        await session.flush()

    return access, raw_refresh, expires_in


async def authenticate(session: AsyncSession, email: str, password: str) -> User:
    user = await get_user_by_email(session, email)
    # Identical failure for an unknown email and a wrong password: revealing
    # which one is wrong turns the login form into a membership oracle.
    if user is None or not user.password_hash or not user.is_active:
        raise InvalidCredentials()
    if not verify_password(password, user.password_hash):
        raise InvalidCredentials()
    return user


async def rotate_refresh_token(session: AsyncSession, raw_token: str) -> tuple[User, str, str, int]:
    token_hash = hash_token(raw_token)
    result = await session.execute(
        select(RefreshToken).where(RefreshToken.token_hash == token_hash)
    )
    token = result.scalar_one_or_none()

    if token is None or token.revoked_at is not None:
        raise TokenInvalid("Please sign in again.")

    if token.used_at is not None:
        # A spent token came back. That is either a theft or a rotation whose
        # response never reached the client, and the difference is visible:
        # whoever holds the replacement is the one who received it.
        replacement = (
            await session.get(RefreshToken, token.replaced_by_id) if token.replaced_by_id else None
        )
        lost_in_transit = (
            replacement is not None
            and replacement.used_at is None
            and replacement.revoked_at is None
        )

        if lost_in_transit:
            # Nobody ever used what we handed out, so nobody else has it. The
            # client is retrying with the last token it managed to store —
            # after a dropped response, a failed write, or being killed before
            # it could persist. Logging that person out costs them their
            # session and protects nothing.
            replacement.revoked_at = utcnow()
            log.info(
                "refresh retried after a lost rotation; recovering family %s",
                token.family_id,
            )
        else:
            # The replacement was used, so two parties hold tokens from this
            # family. Which one is the thief is unknowable, so neither keeps
            # the session.
            #
            # The commit is load-bearing. Raising unwinds the request and the
            # session dependency rolls back on exception, so without it the
            # revocation is discarded and the stolen token keeps working.
            await _revoke_family(session, token.family_id)
            await session.commit()
            log.warning("refresh token reuse detected for family %s", token.family_id)
            raise TokenInvalid("Please sign in again.")

    if token.expires_at <= utcnow():
        raise TokenInvalid("Please sign in again.")

    user = await session.get(User, token.user_id)
    if user is None or not user.is_active:
        raise TokenInvalid("That account is no longer available.")

    token.used_at = utcnow()
    access, raw_refresh, expires_in = await issue_session(
        session, user, family_id=token.family_id, replaces=token
    )
    return user, access, raw_refresh, expires_in


async def revoke_refresh_token(session: AsyncSession, raw_token: str) -> None:
    result = await session.execute(
        select(RefreshToken).where(RefreshToken.token_hash == hash_token(raw_token))
    )
    token = result.scalar_one_or_none()
    if token and token.revoked_at is None:
        token.revoked_at = utcnow()


async def _revoke_family(session: AsyncSession, family_id: str) -> None:
    result = await session.execute(
        select(RefreshToken).where(
            RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None)
        )
    )
    for token in result.scalars():
        token.revoked_at = utcnow()


async def revoke_all_sessions(session: AsyncSession, user_id: str) -> None:
    result = await session.execute(
        select(RefreshToken).where(
            RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None)
        )
    )
    for token in result.scalars():
        token.revoked_at = utcnow()


async def start_password_reset(session: AsyncSession, email: str) -> None:
    """Always silent about whether the address exists."""
    user = await get_user_by_email(session, email)
    if user is None or not user.is_active:
        return

    raw, token_hash = generate_url_token()
    session.add(
        PasswordResetToken(
            user_id=user.id,
            token_hash=token_hash,
            expires_at=utcnow() + timedelta(minutes=settings.password_reset_ttl_minutes),
        )
    )
    await session.flush()

    link = settings.password_reset_link_template.format(token=raw)
    await get_mailer().send(messages.password_reset(to=user.email, name=user.name, reset_url=link))


async def finish_password_reset(session: AsyncSession, raw_token: str, password: str) -> None:
    result = await session.execute(
        select(PasswordResetToken).where(PasswordResetToken.token_hash == hash_token(raw_token))
    )
    token = result.scalar_one_or_none()
    if token is None or token.used_at is not None or token.expires_at <= utcnow():
        raise TokenInvalid("That reset link is no longer valid.")

    user = await session.get(User, token.user_id)
    if user is None or not user.is_active:
        raise TokenInvalid("That reset link is no longer valid.")

    user.password_hash = hash_password(password)
    token.used_at = utcnow()
    await revoke_all_sessions(session, user.id)


async def handle_suggestions(session: AsyncSession, handle: str) -> list[str]:
    """Only suggest handles that are actually free — offering a taken one just
    moves the error one tap later."""
    base = handle[:16]
    candidates = [f"{base}1", f"{base}_", f"{base}22", f"the{base}"[:20], f"{base}x"]

    result = await session.execute(select(User.handle).where(User.handle.in_(candidates)))
    taken = set(result.scalars())
    return [c for c in candidates if c not in taken][:3]


async def soft_delete_account(session: AsyncSession, user: User) -> datetime:
    """The Danger Zone row in Settings.

    Disappears everywhere immediately, is recoverable by support during the
    grace window, and is hard-deleted by the daily purge job afterwards.
    """
    now = utcnow()
    purge_at = now + timedelta(days=ACCOUNT_GRACE_DAYS)
    user.deleted_at = now
    user.purge_at = purge_at
    await revoke_all_sessions(session, user.id)

    # Destructive and irreversible after the window, so it is confirmed in
    # writing — and that mail is also how someone learns their account was
    # deleted by a person who should not have had access.
    await get_mailer().send(
        messages.account_deleted(
            to=user.email,
            name=user.name,
            purge_at=purge_at,
            goals_completed=user.goals_completed,
            best_streak=user.best_streak,
            xp=user.xp,
        )
    )
    return purge_at


async def send_welcome(email: str, name: str) -> None:
    """Fire-and-forget: a welcome email must never cost someone their signup.

    Runs after the response, so the new user is not made to wait on SMTP, and
    every failure is swallowed and logged. Someone who joined and got no email
    still has an account; someone who got a 500 does not.
    """
    try:
        await get_mailer().send(messages.welcome(to=email, name=name))
    except Exception as exc:
        log.warning("welcome email failed for %s: %s", email, exc)
