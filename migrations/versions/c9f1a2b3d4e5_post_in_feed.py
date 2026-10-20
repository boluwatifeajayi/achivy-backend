"""posts: in_feed flag

Revision ID: c9f1a2b3d4e5
Revises: b8e4f2a1c7d3
Create Date: 2026-10-21 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c9f1a2b3d4e5"
down_revision: str | None = "b8e4f2a1c7d3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Every existing post was created because it was shared, so they all start
    # in the feed.
    op.add_column(
        "posts",
        sa.Column("in_feed", sa.Boolean(), server_default=sa.true(), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("posts", "in_feed")
