"""add env keys and self hosted fallback

Revision ID: b094184ce92c
Revises: 45f7f2ae3fb7
Create Date: 2026-12-02 22:22:08.290506

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b094184ce92c"
down_revision: str | Sequence[str] | None = "45f7f2ae3fb7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "firecrawl_calls", sa.Column("served_by", sa.String(length=16), nullable=True)
    )
    op.add_column(
        "firecrawl_calls", sa.Column("self_hosted_error", sa.Text(), nullable=True)
    )
    op.create_check_constraint(
        "ck_firecrawl_calls_served_by",
        "firecrawl_calls",
        "served_by IN ('self_hosted', 'firecrawl_api')",
    )
    op.add_column(
        "firecrawl_keys",
        sa.Column(
            "from_env", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("firecrawl_keys", "from_env")
    op.drop_constraint("ck_firecrawl_calls_served_by", "firecrawl_calls", type_="check")
    op.drop_column("firecrawl_calls", "self_hosted_error")
    op.drop_column("firecrawl_calls", "served_by")
