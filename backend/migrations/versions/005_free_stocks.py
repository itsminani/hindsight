"""free stocks: each user may price a few stocks with the server's Tiingo key; demo prices switch.

Expand-only (a new table and a column with a default), so it is backward compatible.

Revision ID: 005
Revises: 004
Create Date: 2026-11-29 12:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "005"
down_revision: str | Sequence[str] | None = "004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add users.use_demo_prices and the free_stocks table (one row per user and stock)."""
    op.add_column(
        "users", sa.Column("use_demo_prices", sa.Boolean(), server_default=sa.text("false"), nullable=False)
    )
    op.create_table(
        "free_stocks",
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column("ticker", sa.Text(), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_free_stocks_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("user_id", "ticker", name=op.f("pk_free_stocks")),
    )


def downgrade() -> None:
    """Drop both: everyone is back to unlimited use of the server's key."""
    op.drop_table("free_stocks")
    op.drop_column("users", "use_demo_prices")
