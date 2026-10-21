"""Auth: signup, sessions, refresh rotation, password reset."""

import hmac
import logging
from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.email import get_mailer, messages
from app.core.config import settings
from app.core.database import utcnow
from app.core.deps import get_user_by_email, get_user_by_handle
from app.core.errors import EmailTaken, HandleTaken, InvalidCredentials, TokenInvalid
from app.core.security import (
    create_access_token,
    generate_otp,
    generate_refresh_token,
    hash_password,
    hash_token,
    new_id,
    verify_password,
)
from app.modules.auth.models import PasswordResetToken, RefreshToken
from app.modules.users.models import User, UserSettings

log = logging.getLogger(__name__)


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


RESET_CODE_MAX_ATTEMPTS = 5
PURPOSE_PASSWORD_RESET = "password_reset"
PURPOSE_ACCOUNT_DELETE = "account_delete"


def _code_hash(user_id: str, purpose: str, code: str) -> str:
    # Bound to the user and the purpose: with only a million possible codes,
    # two people will share one, and a bare hash would let one person's code
    # match the other's row — or a reset code authorise a deletion.
    return hash_token(f"{purpose}:{user_id}:{code}")


async def _issue_code(session: AsyncSession, user: User, purpose: str) -> str:
    # One live code per purpose at a time — asking again retires the earlier
    # one, so a stale email can't be used once a fresh code is on its way.
    await session.execute(
        update(PasswordResetToken)
        .where(
            PasswordResetToken.user_id == user.id,
            PasswordResetToken.purpose == purpose,
            PasswordResetToken.used_at.is_(None),
        )
        .values(used_at=utcnow())
    )

    code = generate_otp()
    session.add(
        PasswordResetToken(
            user_id=user.id,
            purpose=purpose,
            token_hash=_code_hash(user.id, purpose, code),
            expires_at=utcnow() + timedelta(minutes=settings.password_reset_ttl_minutes),
        )
    )
    await session.flush()
    return code


async def _check_code(
    session: AsyncSession, user: User, purpose: str, code: str
) -> PasswordResetToken:
    # One message for every failure — wrong code, expired, locked out — so the
    # response says nothing beyond "that didn't work".
    invalid = TokenInvalid("That code isn't right, or it has expired. Ask for a new one.")

    result = await session.execute(
        select(PasswordResetToken)
        .where(
            PasswordResetToken.user_id == user.id,
            PasswordResetToken.purpose == purpose,
            PasswordResetToken.used_at.is_(None),
        )
        .order_by(PasswordResetToken.created_at.desc())
        .limit(1)
    )
    token = result.scalar_one_or_none()
    if token is None or token.expires_at <= utcnow() or token.attempts >= RESET_CODE_MAX_ATTEMPTS:
        raise invalid

    if not hmac.compare_digest(token.token_hash, _code_hash(user.id, purpose, code.strip())):
        token.attempts += 1
        # The request is about to fail, and the session rolls back on an
        # exception — commit first or the wrong guess is never counted and the
        # cap is decoration.
        await session.commit()
        raise invalid

    return token


async def start_password_reset(session: AsyncSession, email: str) -> None:
    """Always silent about whether the address exists."""
    user = await get_user_by_email(session, email)
    if user is None or not user.is_active:
        return

    code = await _issue_code(session, user, PURPOSE_PASSWORD_RESET)
    await get_mailer().send(messages.password_reset(to=user.email, name=user.name, code=code))


async def _reset_user_and_token(
    session: AsyncSession, email: str, code: str
) -> tuple[User, PasswordResetToken]:
    user = await get_user_by_email(session, email)
    if user is None or not user.is_active:
        # Same answer as a wrong code — nothing here says whether the address exists.
        raise TokenInvalid("That code isn't right, or it has expired. Ask for a new one.")
    return user, await _check_code(session, user, PURPOSE_PASSWORD_RESET, code)


async def verify_password_reset_code(session: AsyncSession, email: str, code: str) -> None:
    """Checks a code without spending it, so the app can confirm it before
    asking for the new password. Wrong guesses still count."""
    await _reset_user_and_token(session, email, code)


async def finish_password_reset(
    session: AsyncSession, email: str, code: str, password: str
) -> None:
    user, token = await _reset_user_and_token(session, email, code)

    user.password_hash = hash_password(password)
    token.used_at = utcnow()
    await revoke_all_sessions(session, user.id)


async def start_account_deletion(session: AsyncSession, user: User) -> None:
    """Emails the code that confirms a deletion. Signed-in only — and still
    needs the code, so a borrowed unlocked phone can't delete the account."""
    code = await _issue_code(session, user, PURPOSE_ACCOUNT_DELETE)
    await get_mailer().send(messages.account_delete_code(to=user.email, name=user.name, code=code))


async def handle_suggestions(session: AsyncSession, handle: str) -> list[str]:
    """Only suggest handles that are actually free — offering a taken one just
    moves the error one tap later."""
    base = handle[:16]
    candidates = [f"{base}1", f"{base}_", f"{base}22", f"the{base}"[:20], f"{base}x"]

    result = await session.execute(select(User.handle).where(User.handle.in_(candidates)))
    taken = set(result.scalars())
    return [c for c in candidates if c not in taken][:3]


async def _erase_account(session: AsyncSession, user: User) -> None:
    """Deletes the account for good — shared by the in-app and web flows.

    The row goes and every table that points at it cascades (sessions, posts,
    messages, follows, blocks…), which also frees the email and handle. The
    person's photos are removed from storage too, rather than left for the
    bucket's lifecycle rule to collect weeks later, so "deleted" means deleted.
    """
    from app.adapters.storage import get_storage
    from app.modules.media.models import MediaObject

    # Read before the row goes — the confirmation mail still quotes them.
    to, name = user.email, user.name
    goals_completed, best_streak, xp = user.goals_completed, user.best_streak, user.xp

    paths = list(
        (
            await session.execute(select(MediaObject.path).where(MediaObject.owner_id == user.id))
        ).scalars()
    )

    await session.delete(user)
    await session.flush()

    # After the row is gone, and best effort: a storage hiccup must never undo a
    # deletion that has already happened. Anything missed is still collected by
    # the bucket lifecycle rule.
    storage = get_storage()
    for path in paths:
        try:
            await storage.delete(path)
        except Exception as exc:
            log.warning("could not delete %s after account deletion: %s", path, exc)

    # Written confirmation, and the way someone learns their account was deleted
    # by a person who should not have had access. Same rule: a mail failure is
    # logged, not raised.
    try:
        await get_mailer().send(
            messages.account_deleted(
                to=to,
                name=name,
                goals_completed=goals_completed,
                best_streak=best_streak,
                xp=xp,
            )
        )
    except Exception as exc:
        log.warning("account deletion confirmation not sent: %s", exc)


async def delete_account(session: AsyncSession, user: User, code: str) -> None:
    """The Danger Zone row in Settings. The emailed code is the confirmation, so
    there is no grace window to recover from."""
    token = await _check_code(session, user, PURPOSE_ACCOUNT_DELETE, code)
    token.used_at = utcnow()
    await _erase_account(session, user)


async def start_account_deletion_by_email(session: AsyncSession, email: str) -> None:
    """The public web page: someone who can't open the app asks for a code by
    email. Always silent about whether the address has an account."""
    user = await get_user_by_email(session, email)
    if user is None or not user.is_active:
        return
    await start_account_deletion(session, user)


async def delete_account_by_email(session: AsyncSession, email: str, code: str) -> None:
    """Confirms a web deletion. Possession of the inbox is the identity check,
    exactly as for a password reset; every failure reads the same."""
    user = await get_user_by_email(session, email)
    if user is None or not user.is_active:
        raise TokenInvalid("That code isn't right, or it has expired. Ask for a new one.")
    await delete_account(session, user, code)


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
