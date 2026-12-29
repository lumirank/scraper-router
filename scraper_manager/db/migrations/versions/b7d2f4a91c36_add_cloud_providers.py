"""add cloud providers and key limits

Revision ID: b7d2f4a91c36
Revises: ec491824b8d8
Create Date: 2026-12-29 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b7d2f4a91c36"
down_revision: str | Sequence[str] | None = "ec491824b8d8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_PROVIDERS = "'firecrawl', 'crawl4ai', 'firecrawl_cloud'"
NEW_PROVIDERS = OLD_PROVIDERS + ", 'tavily_cloud', 'exa_cloud', 'tinyfish_cloud'"
# Checks that name the cloud API: table, column, and values around it
SERVER_CHECKS = (
    ("calls", "served_by", "'worker', 'self_hosted', '{}', 'cache'"),
    ("calls", "stage", "'worker', 'self_hosted', '{}', 'cache'"),
    ("crawl_jobs", "served_by", "'self_hosted', '{}'"),
)
CREDIT_AMOUNT = sa.Numeric(precision=16, scale=6, asdecimal=False)
CREDIT_COLUMNS = ("credits_remaining", "plan_credits")


def _rename_server(old: str, new: str):
    """Rename a served_by value in the rows and the checks."""
    for table, column, values in SERVER_CHECKS:
        name = f"ck_{table}_{column}"
        op.drop_constraint(name, table, type_="check")
        op.execute(f"UPDATE {table} SET {column} = '{new}' WHERE {column} = '{old}'")
        op.create_check_constraint(name, table, f"{column} IN ({values.format(new)})")


def _set_providers(providers: str):
    """Recreate the check on a call's provider."""
    op.drop_constraint("ck_calls_provider", "calls", type_="check")
    op.create_check_constraint(
        "ck_calls_provider", "calls", f"provider IN ({providers})"
    )


def upgrade() -> None:
    """Add 3 providers and key limits; served_by firecrawl_api becomes cloud_api."""
    for column in CREDIT_COLUMNS:
        op.alter_column(
            "provider_keys",
            column,
            existing_type=sa.Integer(),
            type_=CREDIT_AMOUNT,
            existing_nullable=True,
        )
    op.add_column("provider_keys", sa.Column("credit_limit", CREDIT_AMOUNT))
    op.add_column(
        "provider_keys",
        sa.Column(
            "limit_period",
            sa.String(length=16),
            server_default="monthly",
            nullable=False,
        ),
    )
    op.add_column(
        "provider_keys",
        sa.Column("credits_used", CREDIT_AMOUNT, server_default="0", nullable=False),
    )
    op.add_column(
        "provider_keys",
        sa.Column(
            "credits_used_since",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_check_constraint(
        "ck_provider_keys_limit_period",
        "provider_keys",
        "limit_period IN ('monthly', 'total')",
    )
    _set_providers(NEW_PROVIDERS)
    _rename_server("firecrawl_api", "cloud_api")


def downgrade() -> None:
    """Drop them; calls of the 3 providers and their keys and cache entries go too."""
    _rename_server("cloud_api", "firecrawl_api")
    for table in ("calls", "provider_keys", "response_cache"):
        op.execute(f"DELETE FROM {table} WHERE provider NOT IN ({OLD_PROVIDERS})")
    _set_providers(OLD_PROVIDERS)
    op.drop_constraint("ck_provider_keys_limit_period", "provider_keys", type_="check")
    for column in (
        "credits_used_since",
        "credits_used",
        "limit_period",
        "credit_limit",
    ):
        op.drop_column("provider_keys", column)
    for column in CREDIT_COLUMNS:
        op.alter_column(
            "provider_keys",
            column,
            existing_type=CREDIT_AMOUNT,
            type_=sa.Integer(),
            existing_nullable=True,
            postgresql_using=f"round({column})::integer",
        )
