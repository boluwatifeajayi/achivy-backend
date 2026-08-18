import datetime as dt

from fastapi import APIRouter, Response

from app.core.deps import DbSession
from app.core.errors import NotFound
from app.core.schemas import Schema
from app.modules.legal.models import LegalDocument

router = APIRouter(prefix="/legal", tags=["legal"])

CACHE_SECONDS = 3600
SLUGS = ("terms", "privacy", "guidelines")


class SectionOut(Schema):
    heading: str
    body: str


class LegalDocOut(Schema):
    slug: str
    title: str
    updated_at: dt.date
    sections: list[SectionOut]


@router.get("/{slug}", response_model=LegalDocOut)
async def get_document(slug: str, session: DbSession, response: Response) -> LegalDocOut:
    """Public: the signup screen links here before anyone has an account."""
    if slug not in SLUGS:
        raise NotFound("That document does not exist.")

    document = await session.get(LegalDocument, slug)
    if document is None:
        raise NotFound("That document does not exist.")

    response.headers["Cache-Control"] = f"public, max-age={CACHE_SECONDS}"
    return LegalDocOut(
        slug=document.slug,
        title=document.title,
        updated_at=document.updated_on,
        sections=[SectionOut(**s) for s in document.sections],
    )
