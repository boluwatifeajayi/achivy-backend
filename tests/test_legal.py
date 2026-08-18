"""Legal documents — public, cacheable, plain text."""

import pytest


@pytest.fixture
async def documents(session):
    from app.modules.legal.models import LegalDocument
    from app.seeds import LEGAL_DOCUMENTS

    for spec in LEGAL_DOCUMENTS:
        session.add(LegalDocument(**spec))
    await session.commit()


@pytest.mark.parametrize("slug", ["terms", "privacy", "guidelines"])
async def test_each_document_is_public(client, documents, slug):
    """No Authorization header: the signup screen links here before anyone
    has an account."""
    response = await client.get(f"/v1/legal/{slug}")

    assert response.status_code == 200
    body = response.json()
    assert body["slug"] == slug
    assert body["title"]
    assert body["sections"]


async def test_documents_are_cacheable(client, documents):
    response = await client.get("/v1/legal/terms")

    assert response.headers["Cache-Control"] == "public, max-age=3600"


async def test_sections_are_plain_text(client, documents):
    """The client styles them, so no markup comes back."""
    sections = (await client.get("/v1/legal/terms")).json()["sections"]

    for section in sections:
        assert set(section) == {"heading", "body"}
        assert "<" not in section["body"]
        assert "**" not in section["body"]


async def test_an_unknown_slug_is_404(client, documents):
    assert (await client.get("/v1/legal/refunds")).status_code == 404


async def test_a_missing_document_is_404_not_500(client):
    """Nothing seeded at all."""
    assert (await client.get("/v1/legal/terms")).status_code == 404
