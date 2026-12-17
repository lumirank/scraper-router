"""add call operation and firecrawl jobs

Revision ID: 8b3ca539ad15
Revises: 824c07139870
Create Date: 2026-12-03 23:42:54.732863

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "8b3ca539ad15"
down_revision: str | Sequence[str] | None = "824c07139870"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "firecrawl_jobs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("api_key_id", sa.Uuid(), nullable=False),
        sa.Column("firecrawl_job_id", sa.String(length=100), nullable=False),
        sa.Column("served_by", sa.String(length=16), nullable=False),
        sa.Column("firecrawl_key_id", sa.Uuid(), nullable=True),
        sa.Column(
            "status", sa.String(length=16), server_default="scraping", nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "served_by IN ('self_hosted', 'firecrawl_api')",
            name="ck_firecrawl_jobs_served_by",
        ),
        sa.ForeignKeyConstraint(
            ["api_key_id"],
            ["api_keys.id"],
        ),
        sa.ForeignKeyConstraint(
            ["firecrawl_key_id"], ["firecrawl_keys.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_firecrawl_jobs_api_key_id"),
        "firecrawl_jobs",
        ["api_key_id"],
        unique=False,
    )
    op.add_column(
        "firecrawl_calls",
        sa.Column(
            "operation", sa.String(length=16), server_default="scrape", nullable=False
        ),
    )
    op.create_check_constraint(
        "ck_firecrawl_calls_operation",
        "firecrawl_calls",
        "operation IN ('scrape', 'search', 'map', 'crawl')",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint("ck_firecrawl_calls_operation", "firecrawl_calls", type_="check")
    op.drop_column("firecrawl_calls", "operation")
    op.drop_index(op.f("ix_firecrawl_jobs_api_key_id"), table_name="firecrawl_jobs")
    op.drop_table("firecrawl_jobs")
