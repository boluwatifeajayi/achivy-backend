from fastapi import APIRouter, File, UploadFile

from app.core.deps import CurrentUser, DbSession
from app.modules.media import service
from app.modules.tasks.schemas import ProofOut

router = APIRouter(prefix="/media", tags=["media"])


@router.post("/proof", response_model=ProofOut)
async def upload_proof(
    user: CurrentUser, session: DbSession, file: UploadFile = File(...)
) -> ProofOut:
    """Upload a proof photo, then pass the returned mediaId to completion.

    Media not attached to a completion within an hour is swept.
    """
    raw = await file.read()
    media = await service.store_proof(session, user, raw, (file.content_type or "").lower())
    return ProofOut(
        media_id=media.id,
        url=media.url,
        blurhash=media.blurhash or "",
        width=media.width,
        height=media.height,
    )
