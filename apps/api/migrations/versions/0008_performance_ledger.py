"""Persist point-in-time performance calls and append-only evaluations.

Revision ID: 0008_performance_ledger
Revises: 0007_scenario_outlooks
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0008_performance_ledger"
down_revision = "0007_scenario_outlooks"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "performance_calls",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("brief_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("asset_id", sa.String(128), nullable=False),
        sa.Column("asset_symbol", sa.String(40), nullable=False),
        sa.Column("venue", sa.String(40), nullable=False),
        sa.Column("market_pair", sa.String(80), nullable=False),
        sa.Column("signal_as_of", sa.DateTime(timezone=True), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decision", sa.String(20), nullable=False),
        sa.Column("bias", sa.String(16), nullable=False),
        sa.Column("strategy_version", sa.String(64), nullable=False),
        sa.Column("interval", sa.String(16), nullable=False),
        sa.Column("holding_period_hours", sa.Integer, nullable=False),
        sa.Column("execution_delay_minutes", sa.Integer, nullable=False),
        sa.Column("fee_bps", sa.Numeric(12, 4), nullable=False),
        sa.Column("spread_bps", sa.Numeric(12, 4), nullable=False),
        sa.Column("slippage_bps", sa.Numeric(12, 4), nullable=False),
        sa.Column("input_snapshot", postgresql.JSONB, nullable=False),
        sa.Column("brief_snapshot", postgresql.JSONB, nullable=False),
        sa.Column("universe_snapshot", postgresql.JSONB),
        sa.CheckConstraint(
            "decision IN ('COIN_OF_THE_DAY', 'NO_TRADE')",
            name="performance_calls_decision_check",
        ),
        sa.CheckConstraint(
            "bias IN ('long', 'short', 'neutral')",
            name="performance_calls_bias_check",
        ),
        sa.CheckConstraint(
            "interval IN ('1h', '4h', '1d') AND holding_period_hours BETWEEN 1 AND 8760 "
            "AND execution_delay_minutes BETWEEN 0 AND 1440",
            name="performance_calls_horizon_check",
        ),
        sa.CheckConstraint(
            "fee_bps BETWEEN 0 AND 1000 AND spread_bps BETWEEN 0 AND 1000 "
            "AND slippage_bps BETWEEN 0 AND 1000",
            name="performance_calls_costs_check",
        ),
        sa.UniqueConstraint(
            "brief_id",
            "interval",
            "holding_period_hours",
            "execution_delay_minutes",
            "fee_bps",
            "spread_bps",
            "slippage_bps",
            name="performance_calls_capture_unique",
        ),
    )
    op.create_index(
        "performance_calls_recorded_idx",
        "performance_calls",
        ["recorded_at", "asset_id"],
    )
    op.create_table(
        "performance_evaluations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("call_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("evaluated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("result_snapshot", postgresql.JSONB, nullable=False),
        sa.ForeignKeyConstraint(
            ["call_id"],
            ["performance_calls.id"],
            ondelete="RESTRICT",
            name="performance_evaluations_call_fk",
        ),
        sa.CheckConstraint(
            "status IN ('COMPLETE', 'INSUFFICIENT_DATA')",
            name="performance_evaluations_status_check",
        ),
    )
    op.create_index(
        "performance_evaluations_call_time_idx",
        "performance_evaluations",
        ["call_id", "evaluated_at"],
    )


def downgrade() -> None:
    op.drop_index("performance_evaluations_call_time_idx", table_name="performance_evaluations")
    op.drop_table("performance_evaluations")
    op.drop_index("performance_calls_recorded_idx", table_name="performance_calls")
    op.drop_table("performance_calls")
