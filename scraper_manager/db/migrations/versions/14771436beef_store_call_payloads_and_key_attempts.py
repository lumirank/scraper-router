"""store call payloads and key attempts

Revision ID: 14771436beef
Revises: b094184ce92c
Create Date: 2026-12-02 22:46:15.799035

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "14771436beef"
down_revision: str | Sequence[str] | None = "b094184ce92c"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "firecrawl_call_payloads",
        sa.Column("call_id", sa.BigInteger(), nullable=False),
        sa.Column("request", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("response", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["call_id"], ["firecrawl_calls.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("call_id"),
    )
    op.create_index(
        op.f("ix_firecrawl_call_payloads_created_at"),
        "firecrawl_call_payloads",
        ["created_at"],
        unique=False,
    )
    op.add_column(
        "firecrawl_calls",
        sa.Column(
            "key_attempts",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("firecrawl_calls", "key_attempts")
    op.drop_index(
        op.f("ix_firecrawl_call_payloads_created_at"),
        table_name="firecrawl_call_payloads",
    )
    op.drop_table("firecrawl_call_payloads")
