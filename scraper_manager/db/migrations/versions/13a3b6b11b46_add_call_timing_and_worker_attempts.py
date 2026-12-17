"""add_call_timing_and_worker_attempts

Revision ID: 13a3b6b11b46
Revises: ef8b91f78ba8
Create Date: 2026-12-10 21:53:32.268631

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "13a3b6b11b46"
down_revision: str | Sequence[str] | None = "ef8b91f78ba8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "firecrawl_calls",
        sa.Column(
            "worker_attempts",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(
        "firecrawl_calls",
        sa.Column("queued_ms", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "firecrawl_calls",
        sa.Column("retries", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "firecrawl_calls", sa.Column("status", sa.String(length=16), nullable=True)
    )
    op.add_column(
        "firecrawl_calls", sa.Column("stage", sa.String(length=16), nullable=True)
    )
    op.add_column(
        "firecrawl_calls",
        sa.Column("queued_at", sa.DateTime(timezone=True), nullable=True),
    )
    for column in ("started_at", "finished_at", "updated_at"):
        op.add_column(
            "firecrawl_calls",
            sa.Column(column, sa.DateTime(timezone=True), nullable=True),
        )
    # Old rows ended: the row was written as the reply went out
    op.execute(
        "UPDATE firecrawl_calls SET finished_at = created_at, updated_at = created_at, "
        "started_at = created_at - duration_ms * interval '1 millisecond', "
        "status = CASE WHEN status_code < 400 THEN 'completed' ELSE 'failed' END"
    )
    for column in ("status", "started_at", "updated_at"):
        op.alter_column("firecrawl_calls", column, nullable=False)
    op.alter_column(
        "firecrawl_calls", "status_code", existing_type=sa.INTEGER(), nullable=True
    )
    op.alter_column(
        "firecrawl_calls", "duration_ms", existing_type=sa.INTEGER(), nullable=True
    )
    op.create_index(
        op.f("ix_firecrawl_calls_started_at"),
        "firecrawl_calls",
        ["started_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_firecrawl_calls_updated_at"),
        "firecrawl_calls",
        ["updated_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_firecrawl_calls_status"), "firecrawl_calls", ["status"], unique=False
    )
    op.create_check_constraint(
        "ck_firecrawl_calls_stage",
        "firecrawl_calls",
        "stage IN ('worker', 'self_hosted', 'firecrawl_api')",
    )
    op.create_check_constraint(
        "ck_firecrawl_calls_status",
        "firecrawl_calls",
        "status IN ('queued', 'running', 'completed', 'failed')",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint("ck_firecrawl_calls_status", "firecrawl_calls", type_="check")
    op.drop_constraint("ck_firecrawl_calls_stage", "firecrawl_calls", type_="check")
    op.drop_index(op.f("ix_firecrawl_calls_status"), table_name="firecrawl_calls")
    op.drop_index(op.f("ix_firecrawl_calls_started_at"), table_name="firecrawl_calls")
    op.drop_index(op.f("ix_firecrawl_calls_updated_at"), table_name="firecrawl_calls")
    # Unfinished rows: no reply was logged
    op.execute(
        "UPDATE firecrawl_calls SET status_code = 503, duration_ms = 0 "
        "WHERE status_code IS NULL"
    )
    op.alter_column(
        "firecrawl_calls", "duration_ms", existing_type=sa.INTEGER(), nullable=False
    )
    op.alter_column(
        "firecrawl_calls", "status_code", existing_type=sa.INTEGER(), nullable=False
    )
    op.drop_column("firecrawl_calls", "updated_at")
    op.drop_column("firecrawl_calls", "finished_at")
    op.drop_column("firecrawl_calls", "started_at")
    op.drop_column("firecrawl_calls", "queued_at")
    op.drop_column("firecrawl_calls", "stage")
    op.drop_column("firecrawl_calls", "status")
    op.drop_column("firecrawl_calls", "retries")
    op.drop_column("firecrawl_calls", "queued_ms")
    op.drop_column("firecrawl_calls", "worker_attempts")
