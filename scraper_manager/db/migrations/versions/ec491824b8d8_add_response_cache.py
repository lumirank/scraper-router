"""add response cache

Revision ID: ec491824b8d8
Revises: d4a7e9b2c613
Create Date: 2026-12-29 01:27:49.996975

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "ec491824b8d8"
down_revision: str | Sequence[str] | None = "d4a7e9b2c613"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Who can serve a call, before and after this migration
OLD_SERVERS = "'worker', 'self_hosted', 'firecrawl_api'"
NEW_SERVERS = OLD_SERVERS + ", 'cache'"


def _set_servers(servers: str):
    """Recreate the checks on who serves a call."""
    for column in ("served_by", "stage"):
        name = f"ck_calls_{column}"
        op.drop_constraint(name, "calls", type_="check")
        op.create_check_constraint(name, "calls", f"{column} IN ({servers})")


def upgrade() -> None:
    """Add the response cache, settings, and cache columns of calls."""
    op.create_table(
        "response_cache",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("cache_key", sa.String(length=64), nullable=False),
        sa.Column("provider", sa.String(length=16), nullable=False),
        sa.Column("operation", sa.String(length=16), nullable=False),
        sa.Column("url", sa.String(length=2000), nullable=False),
        sa.Column("data", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "cache_key", "provider", name="uq_response_cache_cache_key_provider"
        ),
    )
    op.create_index(
        op.f("ix_response_cache_created_at"),
        "response_cache",
        ["created_at"],
        unique=False,
    )
    op.create_table(
        "settings",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("value", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name", name="uq_settings_name"),
    )
    op.add_column(
        "calls", sa.Column("cache_status", sa.String(length=16), nullable=True)
    )
    op.create_check_constraint(
        "ck_calls_cache_status", "calls", "cache_status IN ('hit', 'miss', 'ignored')"
    )
    _set_servers(NEW_SERVERS)


def downgrade() -> None:
    """Drop them; calls the cache served lose who served them."""
    op.execute("UPDATE calls SET served_by = NULL WHERE served_by = 'cache'")
    op.execute("UPDATE calls SET stage = NULL WHERE stage = 'cache'")
    _set_servers(OLD_SERVERS)
    op.drop_constraint("ck_calls_cache_status", "calls", type_="check")
    op.drop_column("calls", "cache_status")
    op.drop_table("settings")
    op.drop_index(op.f("ix_response_cache_created_at"), table_name="response_cache")
    op.drop_table("response_cache")
