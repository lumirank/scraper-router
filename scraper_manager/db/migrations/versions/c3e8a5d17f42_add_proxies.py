"""add proxies

Revision ID: c3e8a5d17f42
Revises: b7d2f4a91c36
Create Date: 2026-12-30 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c3e8a5d17f42"
down_revision: str | Sequence[str] | None = "b7d2f4a91c36"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

WORKER_COLUMNS = ("proxy_revision", "proxy_error", "proxy_state", "proxy_id")


def upgrade() -> None:
    """Add the proxies table and each worker's assigned proxy."""
    op.create_table(
        "proxies",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("server", sa.String(length=300), nullable=False),
        sa.Column("username", sa.String(length=300), server_default="", nullable=False),
        sa.Column("password", sa.String(length=300), server_default="", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("proxies_pkey")),
        sa.UniqueConstraint("name", name="uq_proxies_name"),
    )
    op.add_column("workers", sa.Column("proxy_id", sa.Uuid()))
    op.add_column("workers", sa.Column("proxy_state", sa.String(length=16)))
    op.add_column("workers", sa.Column("proxy_error", sa.Text()))
    op.add_column(
        "workers",
        sa.Column("proxy_revision", sa.Integer(), server_default="0", nullable=False),
    )
    op.create_index("ix_workers_proxy_id", "workers", ["proxy_id"])
    op.create_foreign_key(
        "workers_proxy_id_fkey",
        "workers",
        "proxies",
        ["proxy_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_check_constraint(
        "ck_workers_proxy_state",
        "workers",
        "proxy_state IN ('pending', 'applied', 'failed')",
    )


def downgrade() -> None:
    """Drop them; workers keep the proxy in their own settings."""
    op.drop_constraint("ck_workers_proxy_state", "workers", type_="check")
    op.drop_constraint("workers_proxy_id_fkey", "workers", type_="foreignkey")
    op.drop_index("ix_workers_proxy_id", table_name="workers")
    for column in WORKER_COLUMNS:
        op.drop_column("workers", column)
    op.drop_table("proxies")
