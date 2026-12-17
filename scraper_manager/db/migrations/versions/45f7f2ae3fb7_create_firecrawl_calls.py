"""create firecrawl calls

Revision ID: 45f7f2ae3fb7
Revises: 10ec64aebdbb
Create Date: 2026-12-02 22:12:53.792344

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "45f7f2ae3fb7"
down_revision: str | Sequence[str] | None = "10ec64aebdbb"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "firecrawl_calls",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("api_key_id", sa.Uuid(), nullable=False),
        sa.Column("url", sa.String(length=2000), nullable=True),
        sa.Column("firecrawl_key_id", sa.Uuid(), nullable=True),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("status_code", sa.Integer(), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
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
        sa.ForeignKeyConstraint(
            ["firecrawl_key_id"], ["firecrawl_keys.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_firecrawl_calls_api_key_id"),
        "firecrawl_calls",
        ["api_key_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_firecrawl_calls_created_at"),
        "firecrawl_calls",
        ["created_at"],
        unique=False,
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f("ix_firecrawl_calls_created_at"), table_name="firecrawl_calls")
    op.drop_index(op.f("ix_firecrawl_calls_api_key_id"), table_name="firecrawl_calls")
    op.drop_table("firecrawl_calls")
