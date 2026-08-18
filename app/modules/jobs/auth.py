"""Authentication for the internal job endpoint.

Cloud Scheduler authenticates with an OIDC token minted for its service
account. A shared token is accepted as a fallback so the endpoint can be
exercised locally and in tests, where no Google identity exists.
"""

import logging
import secrets
from typing import Annotated

import jwt
from fastapi import Header
from jwt import PyJWKClient

from app.core.config import settings
from app.core.errors import Forbidden

log = logging.getLogger(__name__)

GOOGLE_JWKS = "https://www.googleapis.com/oauth2/v3/certs"
_jwks: PyJWKClient | None = None


def _google_jwks() -> PyJWKClient:
    global _jwks
    if _jwks is None:
        _jwks = PyJWKClient(GOOGLE_JWKS, cache_keys=True)
    return _jwks


def _verify_oidc(token: str) -> bool:
    """Verify a Google-signed OIDC token belongs to the scheduler account."""
    expected = settings.internal_job_service_account
    if not expected:
        return False
    try:
        signing_key = _google_jwks().get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256"],
            options={"verify_aud": False},
            issuer="https://accounts.google.com",
        )
    except jwt.PyJWTError as exc:
        log.warning("job OIDC verification failed: %s", exc)
        return False

    return bool(claims.get("email_verified")) and claims.get("email") == expected


async def require_job_caller(
    authorization: Annotated[str | None, Header()] = None,
    x_internal_token: Annotated[str | None, Header()] = None,
) -> str:
    """Either a valid scheduler OIDC token, or the shared secret."""
    if authorization and authorization.lower().startswith("bearer "):
        if _verify_oidc(authorization.split(" ", 1)[1].strip()):
            return "oidc"

    expected = settings.internal_job_token
    # compare_digest so a wrong token cannot be found one character at a time.
    if expected and x_internal_token and secrets.compare_digest(x_internal_token, expected):
        return "token"

    raise Forbidden("That endpoint is not for you.")
