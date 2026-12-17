"""store full api keys

Revision ID: 824c07139870
Revises: 14771436beef
Create Date: 2026-12-03 19:46:52.892418

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "824c07139870"
down_revision: str | Sequence[str] | None = "14771436beef"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("api_keys", sa.Column("key", sa.String(length=64), nullable=True))
    op.create_unique_constraint("api_keys_key_key", "api_keys", ["key"])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint("api_keys_key_key", "api_keys", type_="unique")
    op.drop_column("api_keys", "key")
