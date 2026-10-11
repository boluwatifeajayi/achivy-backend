"""password reset codes: attempt counter

Revision ID: a7d3e91b4c02
Revises: c4f2e5203cbf
Create Date: 2026-10-11 21:30:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a7d3e91b4c02"
down_revision: str | None = "c4f2e5203cbf"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "password_reset_tokens",
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
    )
    # Link-based tokens issued before this change can't be used with a code
    # form, so retire them rather than leave live credentials nobody can spend.
    op.execute("UPDATE password_reset_tokens SET used_at = now() WHERE used_at IS NULL")


def downgrade() -> None:
    op.drop_column("password_reset_tokens", "attempts")
