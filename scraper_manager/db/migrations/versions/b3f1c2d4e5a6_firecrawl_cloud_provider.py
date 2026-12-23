"""firecrawl_cloud provider and served_by_instance_id

Revision ID: b3f1c2d4e5a6
Revises: 6746747afb6e
Create Date: 2026-12-22 23:30:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b3f1c2d4e5a6"
down_revision: str | Sequence[str] | None = "6746747afb6e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add firecrawl_cloud and served_by_instance_id; move pool calls to it."""
    op.add_column(
        "calls",
        sa.Column("served_by_instance_id", sa.String(length=200), nullable=True),
    )
    op.drop_constraint("ck_calls_provider", "calls", type_="check")
    op.create_check_constraint(
        "ck_calls_provider",
        "calls",
        "provider IN ('firecrawl', 'crawl4ai', 'firecrawl_cloud')",
    )
    # A firecrawl call the pool served, or last ran on the pool, is firecrawl_cloud now
    op.execute(
        "UPDATE calls SET provider = 'firecrawl_cloud' WHERE provider = 'firecrawl' "
        "AND (served_by = 'firecrawl_api' "
        "OR (served_by IS NULL AND stage = 'firecrawl_api'))"
    )
    op.execute(
        "UPDATE calls SET served_by_instance_id = firecrawl_key_id::text "
        "WHERE served_by = 'firecrawl_api' AND firecrawl_key_id IS NOT NULL"
    )
    op.execute(
        "UPDATE calls SET served_by_instance_id = workers.name FROM workers "
        "WHERE calls.served_by = 'worker' AND calls.worker_id = workers.id"
    )


def downgrade() -> None:
    """Move firecrawl_cloud calls back to firecrawl; drop served_by_instance_id."""
    op.execute(
        "UPDATE calls SET provider = 'firecrawl' WHERE provider = 'firecrawl_cloud'"
    )
    op.drop_constraint("ck_calls_provider", "calls", type_="check")
    op.create_check_constraint(
        "ck_calls_provider", "calls", "provider IN ('firecrawl', 'crawl4ai')"
    )
    op.drop_column("calls", "served_by_instance_id")
