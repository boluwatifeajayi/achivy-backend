"""climb group

Revision ID: 1ebd6bc85291
Revises: c1090956e46c
Create Date: 2026-08-19 13:50:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "1ebd6bc85291"
down_revision: str | None = "c1090956e46c"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("climbs", sa.Column("group_id", sa.String(length=60), nullable=True))
    op.create_index(op.f("ix_climbs_group_id"), "climbs", ["group_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_climbs_group_id"), table_name="climbs")
    op.drop_column("climbs", "group_id")
