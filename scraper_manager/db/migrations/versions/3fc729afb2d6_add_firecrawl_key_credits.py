"""add_firecrawl_key_credits

Revision ID: 3fc729afb2d6
Revises: 13a3b6b11b46
Create Date: 2026-12-10 23:14:07.665281

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "3fc729afb2d6"
down_revision: str | Sequence[str] | None = "13a3b6b11b46"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "firecrawl_keys", sa.Column("credits_remaining", sa.Integer(), nullable=True)
    )
    op.add_column(
        "firecrawl_keys", sa.Column("plan_credits", sa.Integer(), nullable=True)
    )
    op.add_column(
        "firecrawl_keys",
        sa.Column("billing_period_end", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "firecrawl_keys",
        sa.Column("credits_checked_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "firecrawl_keys", sa.Column("credits_error", sa.Text(), nullable=True)
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("firecrawl_keys", "credits_error")
    op.drop_column("firecrawl_keys", "credits_checked_at")
    op.drop_column("firecrawl_keys", "billing_period_end")
    op.drop_column("firecrawl_keys", "plan_credits")
    op.drop_column("firecrawl_keys", "credits_remaining")
