"""Persist append-only daily Coin of the Day and No Trade briefs.

Revision ID: 0005_daily_briefs
Revises: 0004_news_ingestion
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0005_daily_briefs"
down_revision = "0004_news_ingestion"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "daily_briefs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("brief_date", sa.Date, nullable=False),
        sa.Column("asset_id", sa.String(128), nullable=False),
        sa.Column("asset_symbol", sa.String(40), nullable=False),
        sa.Column("venue", sa.String(40), nullable=False),
        sa.Column("market_pair", sa.String(80), nullable=False),
        sa.Column("as_of", sa.DateTime(timezone=True), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("outcome", sa.String(20), nullable=False),
        sa.Column("bias", sa.String(16), nullable=False),
        sa.Column("thesis", sa.String(4000), nullable=False),
        sa.Column("setup", postgresql.JSONB),
        sa.Column("suppression_reasons", postgresql.JSONB, nullable=False),
        sa.Column("input_snapshot", postgresql.JSONB, nullable=False),
        sa.Column("universe_run_id", postgresql.UUID(as_uuid=True)),
        sa.Column("risk_decision_id", postgresql.UUID(as_uuid=True)),
        sa.Column("strategy_version", sa.String(64), nullable=False),
        sa.Column("model_identity", sa.String(200)),
        sa.Column("prompt_version", sa.String(80)),
        sa.UniqueConstraint("asset_id", "brief_date", name="daily_briefs_asset_date_unique"),
        sa.CheckConstraint(
            "outcome IN ('COIN_OF_THE_DAY', 'NO_TRADE')",
            name="daily_briefs_outcome_check",
        ),
        sa.CheckConstraint(
            "bias IN ('long', 'short', 'neutral')",
            name="daily_briefs_bias_check",
        ),
        sa.CheckConstraint(
            "(outcome = 'COIN_OF_THE_DAY' AND setup IS NOT NULL)"
            " OR (outcome = 'NO_TRADE' AND setup IS NULL)",
            name="daily_briefs_setup_consistency_check",
        ),
    )
    op.create_index(
        "daily_briefs_as_of_idx",
        "daily_briefs",
        ["as_of", "published_at"],
    )


def downgrade() -> None:
    op.drop_index("daily_briefs_as_of_idx", table_name="daily_briefs")
    op.drop_table("daily_briefs")
