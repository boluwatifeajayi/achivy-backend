from datetime import date

from sqlalchemy import JSON, Date, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, TimestampMixin


class LegalDocument(Base, TimestampMixin):
    """Terms, privacy and guidelines.

    Served from the API rather than bundled with the app, so a policy change
    does not need an App Store release.
    """

    __tablename__ = "legal_documents"

    slug: Mapped[str] = mapped_column(String(20), primary_key=True)
    title: Mapped[str] = mapped_column(String(80), nullable=False)
    updated_on: Mapped[date] = mapped_column(Date, nullable=False)
    # Plain text bodies, no markup — the client styles them.
    sections: Mapped[list] = mapped_column(JSON, nullable=False)
