"""group owner

Revision ID: f74769058662
Revises: c843df132d6c
Create Date: 2026-08-19 13:10:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f74769058662"
down_revision: str | None = "c843df132d6c"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("groups", sa.Column("owner_id", sa.String(length=36), nullable=True))
    op.create_index(op.f("ix_groups_owner_id"), "groups", ["owner_id"], unique=False)
    op.create_foreign_key(
        op.f("fk_groups_owner_id_users"),
        "groups",
        "users",
        ["owner_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("fk_groups_owner_id_users"), "groups", type_="foreignkey")
    op.drop_index(op.f("ix_groups_owner_id"), table_name="groups")
    op.drop_column("groups", "owner_id")
