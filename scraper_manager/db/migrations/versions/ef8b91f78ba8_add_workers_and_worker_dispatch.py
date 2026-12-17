"""add workers and worker dispatch

Revision ID: ef8b91f78ba8
Revises: 8b3ca539ad15
Create Date: 2026-12-04 20:30:41.569374

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "ef8b91f78ba8"
down_revision: str | Sequence[str] | None = "8b3ca539ad15"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "workers",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("api_key_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column(
            "online", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column(
            "enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False
        ),
        sa.Column("concurrency", sa.Integer(), server_default="0", nullable=False),
        sa.Column("jobs_completed", sa.Integer(), server_default="0", nullable=False),
        sa.Column("jobs_failed", sa.Integer(), server_default="0", nullable=False),
        sa.Column("jobs_rejected", sa.Integer(), server_default="0", nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("connected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["api_key_id"],
            ["api_keys.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("api_key_id", "name", name="uq_workers_api_key_id_name"),
    )
    op.create_index(
        op.f("ix_workers_api_key_id"), "workers", ["api_key_id"], unique=False
    )
    op.add_column("firecrawl_calls", sa.Column("worker_id", sa.Uuid(), nullable=True))
    op.add_column(
        "firecrawl_calls", sa.Column("worker_error", sa.Text(), nullable=True)
    )
    op.create_foreign_key(
        "firecrawl_calls_worker_id_fkey",
        "firecrawl_calls",
        "workers",
        ["worker_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.drop_constraint("ck_firecrawl_calls_served_by", "firecrawl_calls", type_="check")
    op.create_check_constraint(
        "ck_firecrawl_calls_served_by",
        "firecrawl_calls",
        "served_by IN ('worker', 'self_hosted', 'firecrawl_api')",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint("ck_firecrawl_calls_served_by", "firecrawl_calls", type_="check")
    op.execute("UPDATE firecrawl_calls SET served_by = NULL WHERE served_by = 'worker'")
    op.create_check_constraint(
        "ck_firecrawl_calls_served_by",
        "firecrawl_calls",
        "served_by IN ('self_hosted', 'firecrawl_api')",
    )
    op.drop_constraint(
        "firecrawl_calls_worker_id_fkey", "firecrawl_calls", type_="foreignkey"
    )
    op.drop_column("firecrawl_calls", "worker_error")
    op.drop_column("firecrawl_calls", "worker_id")
    op.drop_index(op.f("ix_workers_api_key_id"), table_name="workers")
    op.drop_table("workers")
