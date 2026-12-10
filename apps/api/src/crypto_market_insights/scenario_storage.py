"""Append-only persistence for generated scenario outlooks."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import JSON, Column, DateTime, MetaData, String, Table, Uuid, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Engine

from crypto_market_insights.scenarios import ScenarioOutlook

scenario_metadata = MetaData()
json_type = JSON().with_variant(JSONB(), "postgresql")

scenario_outlooks = Table(
    "scenario_outlooks",
    scenario_metadata,
    Column("id", Uuid(as_uuid=True), primary_key=True),
    Column("asset_id", String(128), nullable=False),
    Column("asset_symbol", String(40), nullable=False),
    Column("as_of", DateTime(timezone=True), nullable=False),
    Column("generated_at", DateTime(timezone=True), nullable=False),
    Column("strategy_version", String(64), nullable=False),
    Column("input_snapshot", json_type, nullable=False),
    Column("horizons", json_type, nullable=False),
)


class ScenarioOutlookRepository:
    """Persist immutable outlooks and expose the newest stored result."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def publish(self, outlook: ScenarioOutlook) -> UUID:
        with self._engine.begin() as connection:
            connection.execute(
                scenario_outlooks.insert().values(
                    id=outlook.id,
                    asset_id=outlook.asset_id,
                    asset_symbol=outlook.asset_symbol,
                    as_of=outlook.as_of,
                    generated_at=outlook.generated_at,
                    strategy_version=outlook.strategy_version,
                    input_snapshot=outlook.input_snapshot.model_dump(mode="json"),
                    horizons=[item.model_dump(mode="json") for item in outlook.horizons],
                )
            )
        return outlook.id

    def get_by_id(self, outlook_id: UUID) -> dict[str, Any] | None:
        with self._engine.connect() as connection:
            row = (
                connection.execute(
                    select(scenario_outlooks).where(scenario_outlooks.c.id == outlook_id)
                )
                .mappings()
                .first()
            )
        return _normalize_row(dict(row)) if row is not None else None

    def get_latest(self, asset_id: str | None = None) -> dict[str, Any] | None:
        query = select(scenario_outlooks).order_by(
            scenario_outlooks.c.generated_at.desc(),
            scenario_outlooks.c.id.desc(),
        )
        if asset_id is not None:
            normalized_asset_id = asset_id.strip()
            if not normalized_asset_id:
                raise ValueError("asset_id cannot be blank.")
            query = query.where(scenario_outlooks.c.asset_id == normalized_asset_id)
        with self._engine.connect() as connection:
            row = connection.execute(query.limit(1)).mappings().first()
        return _normalize_row(dict(row)) if row is not None else None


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
