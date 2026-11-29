"""Append-only persistence for immutable daily briefs."""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Column,
    Date,
    DateTime,
    MetaData,
    String,
    Table,
    Uuid,
    select,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Engine

from crypto_market_insights.daily_briefs import DailyBriefInput

brief_metadata = MetaData()
json_type = JSON().with_variant(JSONB(), "postgresql")

daily_briefs = Table(
    "daily_briefs",
    brief_metadata,
    Column("id", Uuid(as_uuid=True), primary_key=True),
    Column("brief_date", Date, nullable=False),
    Column("asset_id", String(128), nullable=False),
    Column("asset_symbol", String(40), nullable=False),
    Column("venue", String(40), nullable=False),
    Column("market_pair", String(80), nullable=False),
    Column("as_of", DateTime(timezone=True), nullable=False),
    Column("published_at", DateTime(timezone=True), nullable=False),
    Column("outcome", String(20), nullable=False),
    Column("bias", String(16), nullable=False),
    Column("thesis", String(4000), nullable=False),
    Column("setup", json_type),
    Column("suppression_reasons", json_type, nullable=False),
    Column("input_snapshot", json_type, nullable=False),
    Column("universe_run_id", Uuid(as_uuid=True)),
    Column("risk_decision_id", Uuid(as_uuid=True)),
    Column("strategy_version", String(64), nullable=False),
    Column("model_identity", String(200)),
    Column("prompt_version", String(80)),
)


class BriefRepository:
    """Publish briefs append-only and expose latest/historical snapshots."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def publish(self, brief: DailyBriefInput) -> uuid.UUID:
        brief_id = uuid.uuid4()
        as_of = brief.as_of
        brief_date = as_of.date()
        with self._engine.begin() as connection:
            existing = connection.execute(
                select(daily_briefs.c.id).where(
                    daily_briefs.c.asset_id == brief.asset_id,
                    daily_briefs.c.brief_date == brief_date,
                )
            ).first()
            if existing is not None:
                raise ValueError(
                    "An immutable daily brief is already published for this asset and date."
                )
            published_at = datetime.now(UTC)
            connection.execute(
                daily_briefs.insert().values(
                    id=brief_id,
                    brief_date=brief_date,
                    asset_id=brief.asset_id,
                    asset_symbol=brief.asset_symbol,
                    venue=brief.venue,
                    market_pair=brief.market_pair,
                    as_of=as_of,
                    published_at=published_at,
                    outcome=brief.outcome,
                    bias=brief.bias,
                    thesis=brief.thesis,
                    setup=brief.setup.model_dump(mode="json") if brief.setup else None,
                    suppression_reasons=list(brief.suppression_reasons),
                    input_snapshot=brief.input_snapshot,
                    universe_run_id=brief.universe_run_id,
                    risk_decision_id=brief.risk_decision_id,
                    strategy_version=brief.strategy_version,
                    model_identity=brief.model_identity,
                    prompt_version=brief.prompt_version,
                )
            )
        return brief_id

    def get_latest(self) -> dict[str, Any] | None:
        with self._engine.connect() as connection:
            row = (
                connection.execute(
                    select(daily_briefs).order_by(
                        daily_briefs.c.as_of.desc(),
                        daily_briefs.c.published_at.desc(),
                    )
                )
                .mappings()
                .first()
            )
            return _normalize_row(dict(row)) if row is not None else None

    def get_by_id(self, brief_id: uuid.UUID) -> dict[str, Any] | None:
        with self._engine.connect() as connection:
            row = (
                connection.execute(select(daily_briefs).where(daily_briefs.c.id == brief_id))
                .mappings()
                .first()
            )
            return _normalize_row(dict(row)) if row is not None else None

    def get_by_date(self, brief_date: Any) -> list[dict[str, Any]]:
        with self._engine.connect() as connection:
            rows = (
                connection.execute(
                    select(daily_briefs)
                    .where(daily_briefs.c.brief_date == brief_date)
                    .order_by(daily_briefs.c.published_at.desc())
                )
                .mappings()
                .all()
            )
            return [_normalize_row(dict(row)) for row in rows]

    def get_history(self, asset_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        if limit < 1:
            raise ValueError("limit must be at least 1.")
        with self._engine.connect() as connection:
            query = select(daily_briefs).order_by(daily_briefs.c.as_of.desc())
            if asset_id is not None:
                query = query.where(daily_briefs.c.asset_id == asset_id.strip())
            rows = connection.execute(query.limit(limit)).mappings().all()
            return [_normalize_row(dict(row)) for row in rows]


def _normalize_row(row: dict[str, Any]) -> dict[str, Any]:
    return {
        key: (
            value.replace(tzinfo=UTC)
            if isinstance(value, datetime) and value.tzinfo is None
            else value.astimezone(UTC)
            if isinstance(value, datetime)
            else value
        )
        for key, value in row.items()
    }
