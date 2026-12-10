"""Persist multi-horizon scenario outlooks.

Revision ID: 0007_scenario_outlooks
Revises: 0006_daily_briefs
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0007_scenario_outlooks"
down_revision = "0006_daily_briefs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "scenario_outlooks",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("asset_id", sa.String(128), nullable=False),
        sa.Column("asset_symbol", sa.String(40), nullable=False),
        sa.Column("as_of", sa.DateTime(timezone=True), nullable=False),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("strategy_version", sa.String(64), nullable=False),
        sa.Column("input_snapshot", postgresql.JSONB, nullable=False),
        sa.Column("horizons", postgresql.JSONB, nullable=False),
    )
    op.create_index(
        "scenario_outlooks_asset_generated_idx",
        "scenario_outlooks",
        ["asset_id", "generated_at"],
    )


def downgrade() -> None:
    op.drop_index("scenario_outlooks_asset_generated_idx", table_name="scenario_outlooks")
    op.drop_table("scenario_outlooks")
