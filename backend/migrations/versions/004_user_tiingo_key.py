"""user tiingo key: let each user save their own Tiingo API key (stored encrypted).

Expand-only (a new nullable column), so it is backward compatible: older code never reads it, and
existing users simply have no key (they keep using the server's prices).

Revision ID: 004
Revises: 003
Create Date: 2026-11-28 20:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "004"
down_revision: str | Sequence[str] | None = "003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add users.tiingo_key_sealed (the key encrypted with HINDSIGHT_ENCRYPTION_KEY, never plain text)."""
    op.add_column("users", sa.Column("tiingo_key_sealed", sa.Text(), nullable=True))


def downgrade() -> None:
    """Drop the column: saved keys are gone, and everyone is back on the server's prices."""
    op.drop_column("users", "tiingo_key_sealed")
