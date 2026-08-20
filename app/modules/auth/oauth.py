"""Apple and Google native sign-in.

Both flows hand the client an identity token that we verify against the
provider's public JWKS — so there is no client secret to store. Nothing here is
tested yet: it needs the client IDs that come with the mobile build.
"""

import logging
import re
import secrets

import httpx
import jwt
from jwt import PyJWKClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.errors import AppError, TokenInvalid
from app.modules.auth.models import OAuthIdentity
from app.modules.users.models import User, UserSettings

log = logging.getLogger(__name__)

APPLE_JWKS = "https://appleid.apple.com/auth/keys"
GOOGLE_JWKS = "https://www.googleapis.com/oauth2/v3/certs"

_jwks_clients: dict[str, PyJWKClient] = {}


class OAuthNotConfigured(AppError):
    status_code = 501
    code = "oauth_not_configured"
    message = "Social sign-in is not configured on this server yet."


def _audiences(provider: str) -> list[str]:
    if provider == "apple":
        return [a for a in [settings.apple_bundle_id] if a]
    return [
        a
        for a in [
            settings.google_oauth_ios_client_id,
            settings.google_oauth_android_client_id,
            settings.google_oauth_web_client_id,
        ]
        if a
    ]


def _jwks(provider: str) -> PyJWKClient:
    url = APPLE_JWKS if provider == "apple" else GOOGLE_JWKS
    if url not in _jwks_clients:
        _jwks_clients[url] = PyJWKClient(url, cache_keys=True)
    return _jwks_clients[url]


def verify_identity_token(provider: str, identity_token: str) -> dict:
    audiences = _audiences(provider)
    if not audiences:
        raise OAuthNotConfigured()

    issuer = "https://appleid.apple.com" if provider == "apple" else "https://accounts.google.com"
    try:
        signing_key = _jwks(provider).get_signing_key_from_jwt(identity_token)
        return jwt.decode(
            identity_token,
            signing_key.key,
            algorithms=["RS256", "ES256"],
            audience=audiences,
            issuer=issuer,
        )
    except (jwt.PyJWTError, httpx.HTTPError) as exc:
        log.warning("oauth verification failed for %s: %s", provider, exc)
        raise TokenInvalid("That sign-in could not be verified.") from exc


async def _unique_handle(session: AsyncSession, email: str, name: str) -> str:
    """Build a handle nobody else has.

    The first attempt derives something recognisable from the email or name;
    after that it appends random digits. It must not be derived from the id:
    a UUIDv7 opens with a millisecond timestamp, so two sign-ins in the same
    millisecond would produce the same handle and the second would fail on the
    unique index.
    """
    seed = (email.split("@")[0] if email else "") or name or "achiver"
    base = re.sub(r"[^a-z0-9_]", "", seed.lower())[:14]
    if len(base) < 3:
        base = f"{base}achiver"[:14]

    for attempt in range(10):
        candidate = base if attempt == 0 else f"{base}{secrets.randbelow(10000):04d}"
        taken = await session.execute(select(User.id).where(User.handle == candidate))
        if taken.scalar_one_or_none() is None:
            return candidate

    return f"achiver{secrets.token_hex(6)}"


async def sign_in(
    session: AsyncSession, provider: str, identity_token: str, client_name: str | None = None
) -> tuple[User, bool]:
    if provider not in ("apple", "google"):
        raise TokenInvalid("Unknown sign-in provider.")

    claims = verify_identity_token(provider, identity_token)
    subject = claims.get("sub")
    email = (claims.get("email") or "").lower()
    if not subject:
        raise TokenInvalid("That sign-in could not be verified.")

    result = await session.execute(
        select(OAuthIdentity).where(
            OAuthIdentity.provider == provider, OAuthIdentity.subject == subject
        )
    )
    identity = result.scalar_one_or_none()
    if identity:
        user = await session.get(User, identity.user_id)
        if user:
            return user, False

    # Link to an existing account with the same verified email, if there is one.
    user = None
    if email:
        result = await session.execute(select(User).where(User.email == email))
        user = result.scalar_one_or_none()

    is_new = user is None
    if user is None:
        # Apple returns a name only on FIRST authorisation, and only in the
        # native response — never in the identity token — so client_name is
        # the one chance to capture it. Persist it now or it is gone
        # permanently. Google's identity token carries "name" directly.
        name = (
            client_name or claims.get("name") or (email.split("@")[0] if email else "Achiver")
        ).strip()
        user = User(
            email=email or f"{subject}@{provider}.local",
            name=name[:80],
            handle=await _unique_handle(session, email, name),
        )
        user.settings = UserSettings()
        session.add(user)
        await session.flush()

    session.add(OAuthIdentity(user_id=user.id, provider=provider, subject=subject))
    await session.flush()
    return user, is_new
