"""Profile, avatar and settings."""

import asyncio
import hashlib
import logging
from datetime import timedelta
from urllib.parse import urlparse

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.storage import get_storage
from app.core.config import settings
from app.core.database import utcnow
from app.core.errors import (
    FileTooLarge,
    HandleTaken,
    RateLimited,
    UnsupportedMediaType,
    ValidationFailed,
)
from app.core.images import process_avatar
from app.modules.media.models import MediaObject
from app.modules.users.models import HandleChange, PushToken, User, UserSettings

log = logging.getLogger(__name__)

HANDLE_CHANGE_LIMIT = 2
HANDLE_CHANGE_WINDOW_DAYS = 30
AVATAR_CONTENT_TYPES = {"image/jpeg", "image/png", "image/heic", "image/heif"}


async def get_settings_row(session: AsyncSession, user: User) -> UserSettings:
    """Older accounts, and OAuth signups, may predate a settings row."""
    row = await session.get(UserSettings, user.id)
    if row is None:
        row = UserSettings(user_id=user.id)
        session.add(row)
        await session.flush()
    return row


# --------------------------------------------------------------------------
# Profile
# --------------------------------------------------------------------------


async def profile_summary(session: AsyncSession, user: User) -> dict:
    """The counters the You tab shows above the fold.

    Climbs and groups land in phases 5 and 8; until then these are honestly
    zero rather than invented.
    """
    from app.modules.social import service as social_service

    return {
        "stats": {
            "goals_completed": user.goals_completed,
            "streak": user.streak,
            "level": user.level,
            "xp": user.xp,
            "coins": user.coins,
        },
        "climbs_in_progress": {"count": 0, "titles": []},
        "group_count": 0,
        "follower_count": await social_service.follower_count(session, user.id),
        "following_count": await social_service.following_count(session, user.id),
    }


async def _assert_handle_change_allowed(session: AsyncSession, user: User) -> None:
    since = utcnow() - timedelta(days=HANDLE_CHANGE_WINDOW_DAYS)
    result = await session.execute(
        select(func.count())
        .select_from(HandleChange)
        .where(HandleChange.user_id == user.id, HandleChange.created_at >= since)
    )
    if (result.scalar() or 0) >= HANDLE_CHANGE_LIMIT:
        raise RateLimited(retry_after=HANDLE_CHANGE_WINDOW_DAYS * 86400)


async def _resolve_avatar(
    session: AsyncSession, user: User, url: str | None
) -> tuple[str | None, str | None]:
    """Turn a client-supplied avatarUrl into (url, blurhash).

    Two things are checked. The host must be ours, or this endpoint becomes an
    open image proxy pointing at arbitrary third-party URLs. And the object
    must be one this user uploaded, or anyone can borrow anyone else's picture.
    """
    if url is None:
        return None, None

    host = urlparse(url).netloc
    if host not in settings.allowed_media_hosts:
        raise ValidationFailed("That image is not hosted here.", field="avatarUrl")

    result = await session.execute(
        select(MediaObject)
        .where(
            MediaObject.url == url,
            MediaObject.owner_id == user.id,
            MediaObject.kind == "avatar",
        )
        .order_by(MediaObject.created_at)
    )
    # first(), not scalar_one_or_none(): rows already written before the
    # deduplication above can still be duplicated, and a 500 on save is a far
    # worse outcome than picking the older of two identical records.
    media = result.scalars().first()
    if media is None:
        raise ValidationFailed("That image was not found.", field="avatarUrl")

    if not media.attached:
        media.attached = True
        media.attached_at = utcnow()

    return media.url, media.blurhash


async def update_profile(session: AsyncSession, user: User, changes: dict) -> User:
    if "handle" in changes and changes["handle"] and changes["handle"] != user.handle:
        new_handle = changes["handle"]
        await _assert_handle_change_allowed(session, user)

        existing = await session.execute(select(User.id).where(User.handle == new_handle))
        if existing.scalar_one_or_none() is not None:
            raise HandleTaken()

        session.add(HandleChange(user_id=user.id, from_handle=user.handle, to_handle=new_handle))
        user.handle = new_handle

    if "avatar_url" in changes:
        url, blurhash = await _resolve_avatar(session, user, changes["avatar_url"])
        user.avatar_url = url
        user.avatar_blurhash = blurhash

    for field in ("name", "bio", "avatar_tint", "phone_number", "timezone"):
        if field in changes:
            value = changes[field]
            if field == "timezone" and value is None:
                continue  # a user always has a zone; clearing it is meaningless
            setattr(user, field, value.strip() if isinstance(value, str) else value)

    await session.flush()
    return user


# --------------------------------------------------------------------------
# Avatar
# --------------------------------------------------------------------------


async def store_avatar(
    session: AsyncSession, user: User, raw: bytes, content_type: str
) -> MediaObject:
    """Upload-then-save: this records the image but does not set it on the
    user. PATCH /me does that, which is why the row starts unattached and the
    hourly sweep deletes it if the form is abandoned."""
    max_bytes = settings.media_max_avatar_mb * 1024 * 1024
    if len(raw) > max_bytes:
        raise FileTooLarge(f"Avatars must be under {settings.media_max_avatar_mb}MB.")

    if content_type not in AVATAR_CONTENT_TYPES:
        raise UnsupportedMediaType("Use a JPEG, PNG or HEIC image.")

    try:
        processed = await asyncio.to_thread(
            process_avatar, raw, settings.avatar_size_px, settings.avatar_thumb_px
        )
    except Exception as exc:
        log.warning("avatar processing failed for %s: %s", user.id, exc)
        raise UnsupportedMediaType("That image could not be read.") from exc

    # Content-addressed: a new upload gets a new URL, so no CDN or client cache
    # can serve a stale picture for the lifetime of its TTL.
    digest = hashlib.sha256(processed.data).hexdigest()[:16]
    path = f"av/{user.id}/{digest}.jpg"
    thumb_path = f"av/{user.id}/{digest}_{settings.avatar_thumb_px}.jpg"

    # Two independent network writes; doing them one after the other doubles
    # the slowest part of the request for no reason.
    storage = get_storage()
    writes = [storage.put(path, processed.data, processed.content_type)]
    if processed.thumb:
        writes.append(storage.put(thumb_path, processed.thumb, processed.content_type))
    stored = (await asyncio.gather(*writes))[0]

    # Content-addressed: the same bytes are the same object, so uploading a
    # photo twice must return the existing record. Inserting a second row with
    # an identical url used to make the lookup in _resolve_avatar ambiguous,
    # and saving the avatar then failed with a 500.
    existing = await session.execute(
        select(MediaObject).where(MediaObject.owner_id == user.id, MediaObject.path == stored.path)
    )
    already = existing.scalars().first()
    if already is not None:
        return already

    media = MediaObject(
        owner_id=user.id,
        kind="avatar",
        path=stored.path,
        url=stored.url,
        blurhash=processed.blurhash,
        width=processed.width,
        height=processed.height,
        bytes_size=len(processed.data),
    )
    session.add(media)
    await session.flush()
    return media


async def clear_avatar(session: AsyncSession, user: User) -> User:
    """Idempotent: removing an avatar that is not set is a success, not a 404.

    The stored object is left in place. It is content-addressed and immutable,
    other clients may still be showing it from cache, and the bucket lifecycle
    rule collects it later — deleting now would only produce broken images.
    """
    if user.avatar_url:
        result = await session.execute(
            select(MediaObject).where(
                MediaObject.url == user.avatar_url, MediaObject.owner_id == user.id
            )
        )
        media = result.scalar_one_or_none()
        if media is not None:
            media.attached = False

    user.avatar_url = None
    user.avatar_blurhash = None
    await session.flush()
    return user


# --------------------------------------------------------------------------
# Settings and push tokens
# --------------------------------------------------------------------------


async def update_settings(session: AsyncSession, user: User, patch: dict) -> UserSettings:
    row = await get_settings_row(session, user)

    for group in ("notifications", "privacy"):
        for field, value in (patch.get(group) or {}).items():
            setattr(row, field, value)

    # privateAccount lives on the user as well: every read of another profile
    # would otherwise need to join settings.
    if "private_account" in (patch.get("privacy") or {}):
        user.is_private = row.private_account

    await session.flush()
    return row


async def register_push_token(
    session: AsyncSession, user: User, token: str, platform: str
) -> PushToken:
    """Idempotent per token.

    A token can move between accounts — one phone, two people, or a sign-out
    and sign-in — so an existing row is reassigned rather than duplicated.
    Nothing sends to it yet.
    """
    result = await session.execute(select(PushToken).where(PushToken.token == token))
    row = result.scalar_one_or_none()

    if row is None:
        row = PushToken(user_id=user.id, token=token, platform=platform)
        session.add(row)
    else:
        row.user_id = user.id
        row.platform = platform

    row.last_seen_at = utcnow()
    await session.flush()
    return row
