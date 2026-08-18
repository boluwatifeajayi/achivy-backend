"""Proof photo ingest."""

import hashlib
import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.storage import get_storage
from app.core.config import settings
from app.core.errors import FileTooLarge, UnsupportedMediaType
from app.core.images import process_proof
from app.modules.media.models import MediaObject
from app.modules.users.models import User

log = logging.getLogger(__name__)

PROOF_CONTENT_TYPES = {"image/jpeg", "image/png", "image/heic", "image/heif"}


async def store_proof(
    session: AsyncSession, user: User, raw: bytes, content_type: str
) -> MediaObject:
    max_bytes = settings.media_max_proof_mb * 1024 * 1024
    if len(raw) > max_bytes:
        raise FileTooLarge(f"Proof photos must be under {settings.media_max_proof_mb}MB.")

    if content_type not in PROOF_CONTENT_TYPES:
        raise UnsupportedMediaType("Use a JPEG, PNG or HEIC image.")

    try:
        # Downscaling here is what makes the 5GB storage tier hold: a 12MB
        # iPhone HEIC lands at roughly 200KB.
        processed = process_proof(raw, settings.proof_max_edge_px, settings.proof_jpeg_quality)
    except Exception as exc:
        log.warning("proof processing failed for %s: %s", user.id, exc)
        raise UnsupportedMediaType("That image could not be read.") from exc

    digest = hashlib.sha256(processed.data).hexdigest()[:16]
    path = f"proof/{user.id}/{digest}.jpg"
    stored = await get_storage().put(path, processed.data, processed.content_type)

    media = MediaObject(
        owner_id=user.id,
        kind="proof",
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
