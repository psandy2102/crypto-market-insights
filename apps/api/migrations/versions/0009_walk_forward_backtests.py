"""Persist chronological walk-forward backtest reports.

Revision ID: 0009_walk_forward_backtests
Revises: 0008_performance_ledger
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0009_walk_forward_backtests"
down_revision = "0008_performance_ledger"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "walk_forward_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("strategy_version", sa.String(64), nullable=False),
        sa.Column("request_snapshot", postgresql.JSONB, nullable=False),
        sa.Column("report_snapshot", postgresql.JSONB, nullable=False),
    )
    op.create_index(
        "walk_forward_runs_generated_idx",
        "walk_forward_runs",
        ["generated_at"],
    )


def downgrade() -> None:
    op.drop_index("walk_forward_runs_generated_idx", table_name="walk_forward_runs")
    op.drop_table("walk_forward_runs")
