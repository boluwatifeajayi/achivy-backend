"""emailed code purpose; user reports

Revision ID: b8e4f2a1c7d3
Revises: a7d3e91b4c02
Create Date: 2026-10-11 22:10:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b8e4f2a1c7d3"
down_revision: str | None = "a7d3e91b4c02"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "password_reset_tokens",
        sa.Column("purpose", sa.String(length=30), server_default="password_reset", nullable=False),
    )
    op.create_table(
        "user_reports",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("reporter_id", sa.String(length=36), nullable=False),
        sa.Column("reported_id", sa.String(length=36), nullable=False),
        sa.Column("reason", sa.String(length=120), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["reporter_id"],
            ["users.id"],
            name=op.f("fk_user_reports_reporter_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["reported_id"],
            ["users.id"],
            name=op.f("fk_user_reports_reported_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_user_reports")),
    )
    op.create_index(
        op.f("ix_user_reports_reporter_id"), "user_reports", ["reporter_id"], unique=False
    )
    op.create_index(
        op.f("ix_user_reports_reported_id"), "user_reports", ["reported_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_user_reports_reported_id"), table_name="user_reports")
    op.drop_index(op.f("ix_user_reports_reporter_id"), table_name="user_reports")
    op.drop_table("user_reports")
    op.drop_column("password_reset_tokens", "purpose")
