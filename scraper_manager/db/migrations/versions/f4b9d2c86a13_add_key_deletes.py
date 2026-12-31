"""add key deletes

Revision ID: f4b9d2c86a13
Revises: c3e8a5d17f42
Create Date: 2026-12-31 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f4b9d2c86a13"
down_revision: str | Sequence[str] | None = "c3e8a5d17f42"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ("api_keys", "provider_keys")


def upgrade() -> None:
    """Add the time a key was deleted; its row stays for the call log."""
    for table in TABLES:
        op.add_column(
            table, sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True)
        )


def downgrade() -> None:
    """Drop the column; deleted keys show again, disabled and without their secret."""
    for table in TABLES:
        op.drop_column(table, "deleted_at")
