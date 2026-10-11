"""Password hashing, access tokens and refresh-token mechanics."""

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

from app.core.config import settings
from app.core.errors import TokenExpired, TokenInvalid

# Lower memory than the default: Cloud Run gives us 512MB and cold starts
# already cost us a second. Still far above bcrypt in resistance.
_hasher = PasswordHasher(time_cost=2, memory_cost=32 * 1024, parallelism=2)


def hash_password(raw: str) -> str:
    return _hasher.hash(raw)


def verify_password(raw: str, hashed: str) -> bool:
    try:
        _hasher.verify(hashed, raw)
        return True
    except (VerifyMismatchError, InvalidHashError, Exception):
        return False


def needs_rehash(hashed: str) -> bool:
    try:
        return _hasher.check_needs_rehash(hashed)
    except Exception:
        return False


def new_id() -> str:
    """UUIDv7-ish: time-ordered so ids sort by creation and index well.

    Python has no uuid7 in the stdlib yet; this is the RFC 9562 layout built by
    hand — 48 bits of ms timestamp, version 7, then randomness.
    """
    ms = int(datetime.now(UTC).timestamp() * 1000)
    rand = secrets.token_bytes(10)
    raw = ms.to_bytes(6, "big") + rand
    b = bytearray(raw)
    b[6] = (b[6] & 0x0F) | 0x70  # version 7
    b[8] = (b[8] & 0x3F) | 0x80  # variant
    return str(uuid.UUID(bytes=bytes(b)))


def create_access_token(user_id: str) -> tuple[str, int]:
    """Returns (token, expires_in_seconds)."""
    now = datetime.now(UTC)
    ttl = settings.access_token_ttl_seconds
    payload = {
        "sub": user_id,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=ttl)).timestamp()),
        "typ": "access",
    }
    token = jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)
    return token, ttl


def decode_access_token(token: str) -> str:
    """Returns the user id, or raises TokenExpired / TokenInvalid."""
    try:
        payload = jwt.decode(token, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])
    except jwt.ExpiredSignatureError as exc:
        raise TokenExpired() from exc
    except jwt.PyJWTError as exc:
        raise TokenInvalid() from exc
    if payload.get("typ") != "access":
        raise TokenInvalid()
    sub = payload.get("sub")
    if not sub:
        raise TokenInvalid()
    return str(sub)


def generate_refresh_token() -> tuple[str, str]:
    """Returns (plaintext, sha256) — only the hash is ever stored."""
    raw = f"rt_{secrets.token_urlsafe(48)}"
    return raw, hash_token(raw)


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def generate_url_token() -> tuple[str, str]:
    """Single-use token for email links."""
    raw = secrets.token_urlsafe(32)
    return raw, hash_token(raw)


def generate_otp(digits: int = 6) -> str:
    """A short numeric code, zero-padded. Drawn from `secrets`, never `random`."""
    return str(secrets.randbelow(10**digits)).zfill(digits)
