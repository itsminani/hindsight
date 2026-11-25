"""price cache: keep the provider's daily prices so valuations don't call it on every request.

Expand-only (a new table), so it is backward compatible: older code simply never reads it.

Revision ID: 003
Revises: 002
Create Date: 2026-11-24 21:30:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "003"
down_revision: str | Sequence[str] | None = "002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create price_cache, one row per (ticker, source)."""
    op.create_table(
        "price_cache",
        sa.Column("ticker", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("start_day", sa.Date(), nullable=False),
        sa.Column("end_day", sa.Date(), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("bars", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        # Written by hand: autogenerate does not see CHECK constraints.
        sa.CheckConstraint("source IN ('demo', 'tiingo')", name=op.f("ck_price_cache_source")),
        sa.PrimaryKeyConstraint("ticker", "source", name=op.f("pk_price_cache")),
    )


def downgrade() -> None:
    """Drop the cache (it only holds copies of the provider's data, so nothing is lost)."""
    op.drop_table("price_cache")
