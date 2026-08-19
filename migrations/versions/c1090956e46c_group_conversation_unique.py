"""group conversation unique

Revision ID: c1090956e46c
Revises: f74769058662
Create Date: 2026-08-19 13:35:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "c1090956e46c"
down_revision: str | None = "f74769058662"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_index(op.f("ix_conversations_group_id"), table_name="conversations")
    op.create_index(
        op.f("ix_conversations_group_id"), "conversations", ["group_id"], unique=True
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_conversations_group_id"), table_name="conversations")
    op.create_index(
        op.f("ix_conversations_group_id"), "conversations", ["group_id"], unique=False
    )
