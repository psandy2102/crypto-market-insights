"""Append-only persistence and historical outcome queries."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    JSON,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    MetaData,
    Numeric,
    String,
    Table,
    UniqueConstraint,
    Uuid,
    select,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Engine

from crypto_market_insights.candle_storage import candles
from crypto_market_insights.performance import (
    PerformanceCall,
    PerformanceCaptureRequest,
    PerformanceEvaluation,
    PerformanceReport,
    build_performance_call,
    build_performance_report,
    evaluate_call,
)
from crypto_market_insights.universe_storage import UniverseRepository

performance_metadata = MetaData()
json_type = JSON().with_variant(JSONB(), "postgresql")

performance_calls = Table(
    "performance_calls",
    performance_metadata,
    Column("id", Uuid(as_uuid=True), primary_key=True),
    Column("brief_id", Uuid(as_uuid=True), nullable=False),
    Column("asset_id", String(128), nullable=False),
    Column("asset_symbol", String(40), nullable=False),
    Column("venue", String(40), nullable=False),
    Column("market_pair", String(80), nullable=False),
    Column("signal_as_of", DateTime(timezone=True), nullable=False),
    Column("recorded_at", DateTime(timezone=True), nullable=False),
    Column("decision", String(20), nullable=False),
    Column("bias", String(16), nullable=False),
    Column("strategy_version", String(64), nullable=False),
    Column("interval", String(16), nullable=False),
    Column("holding_period_hours", Integer, nullable=False),
    Column("execution_delay_minutes", Integer, nullable=False),
    Column("fee_bps", Numeric(12, 4), nullable=False),
    Column("spread_bps", Numeric(12, 4), nullable=False),
    Column("slippage_bps", Numeric(12, 4), nullable=False),
    Column("input_snapshot", json_type, nullable=False),
    Column("brief_snapshot", json_type, nullable=False),
    Column("universe_snapshot", json_type),
    UniqueConstraint(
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

performance_evaluations = Table(
    "performance_evaluations",
    performance_metadata,
    Column("id", Uuid(as_uuid=True), primary_key=True),
    Column(
        "call_id",
        Uuid(as_uuid=True),
        ForeignKey("performance_calls.id", ondelete="RESTRICT"),
        nullable=False,
    ),
    Column("status", String(24), nullable=False),
    Column("evaluated_at", DateTime(timezone=True), nullable=False),
    Column("result_snapshot", json_type, nullable=False),
)


class PerformanceRepository:
    """Capture immutable calls, append evaluations, and aggregate honest metrics."""

    def __init__(self, engine: Engine, universe_repository: UniverseRepository) -> None:
        self._engine = engine
        self._universe_repository = universe_repository

    def capture(
        self,
        brief: dict[str, Any],
        request: PerformanceCaptureRequest,
        *,
        recorded_at: datetime | None = None,
    ) -> PerformanceCall:
        universe_snapshot = None
        universe_run_id = brief.get("universe_run_id")
        if universe_run_id is not None:
            universe_snapshot = self._universe_repository.get_by_id(UUID(str(universe_run_id)))
            if universe_snapshot is None:
                raise ValueError("The brief's referenced universe snapshot is unavailable.")
        call = build_performance_call(
            brief=brief,
            universe_snapshot=universe_snapshot,
            request=request,
            recorded_at=recorded_at or datetime.now(UTC),
        )
        with self._engine.begin() as connection:
            existing = connection.execute(
                select(performance_calls.c.id).where(
                    performance_calls.c.brief_id == call.brief_id,
                    performance_calls.c.interval == call.interval,
                    performance_calls.c.holding_period_hours == call.holding_period_hours,
                    performance_calls.c.execution_delay_minutes == call.execution_delay_minutes,
                    performance_calls.c.fee_bps == call.fee_bps,
                    performance_calls.c.spread_bps == call.spread_bps,
                    performance_calls.c.slippage_bps == call.slippage_bps,
                )
            ).first()
            if existing is not None:
                raise ValueError("This brief already has a snapshot with the selected cost policy.")
            json_snapshot = call.model_dump(mode="json")
            connection.execute(
                performance_calls.insert().values(
                    id=call.id,
                    brief_id=call.brief_id,
                    asset_id=call.asset_id,
                    asset_symbol=call.asset_symbol,
                    venue=call.venue,
                    market_pair=call.market_pair,
                    signal_as_of=call.signal_as_of,
                    recorded_at=call.recorded_at,
                    decision=call.decision,
                    bias=call.bias,
                    strategy_version=call.strategy_version,
                    interval=call.interval,
                    holding_period_hours=call.holding_period_hours,
                    execution_delay_minutes=call.execution_delay_minutes,
                    fee_bps=call.fee_bps,
                    spread_bps=call.spread_bps,
                    slippage_bps=call.slippage_bps,
                    input_snapshot=json_snapshot["input_snapshot"],
                    brief_snapshot=json_snapshot["brief_snapshot"],
                    universe_snapshot=json_snapshot["universe_snapshot"],
                )
            )
        return call

    def get_calls(
        self,
        *,
        asset_id: str | None = None,
        limit: int | None = None,
    ) -> list[PerformanceCall]:
        if limit is not None and (limit < 1 or limit > 10000):
            raise ValueError("limit must be between 1 and 10000.")
        query = select(performance_calls).order_by(
            performance_calls.c.recorded_at,
            performance_calls.c.id,
        )
        if asset_id is not None:
            normalized_asset_id = asset_id.strip()
            if not normalized_asset_id:
                raise ValueError("asset_id cannot be blank.")
            query = query.where(performance_calls.c.asset_id == normalized_asset_id)
        with self._engine.connect() as connection:
            statement = query.limit(limit) if limit is not None else query
            rows = connection.execute(statement).mappings().all()
        return [PerformanceCall.model_validate(_normalize_row(dict(row))) for row in rows]

    def evaluate_pending(
        self,
        *,
        evaluated_at: datetime | None = None,
    ) -> list[PerformanceEvaluation]:
        now = evaluated_at or datetime.now(UTC)
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("evaluated_at must include a timezone.")
        now = now.astimezone(UTC)
        calls = self.get_calls()
        latest = self._latest_evaluations()
        results: list[PerformanceEvaluation] = []
        for call in calls:
            previous = latest.get(str(call.id))
            if previous is not None and previous["status"] == "COMPLETE":
                continue
            with self._engine.connect() as connection:
                rows = (
                    connection.execute(
                        select(candles)
                        .where(
                            candles.c.venue == call.venue.strip().lower(),
                            candles.c.venue_pair == call.market_pair.strip(),
                            candles.c.interval == call.interval,
                            candles.c.open_time >= call.signal_as_of,
                            candles.c.close_time <= now,
                            candles.c.retrieved_at <= now,
                            candles.c.is_complete.is_(True),
                        )
                        .order_by(candles.c.open_time)
                        .limit(10000)
                    )
                    .mappings()
                    .all()
                )
            evaluation = evaluate_call(
                call,
                [_normalize_row(dict(row)) for row in rows],
                evaluated_at=now,
            )
            if evaluation is not None:
                self._record_evaluation(evaluation)
                results.append(evaluation)
        return results

    def get_report(self, *, generated_at: datetime | None = None) -> PerformanceReport:
        calls = self.get_calls()
        return build_performance_report(
            [call.model_dump(mode="json") for call in calls],
            list(self._latest_evaluations().values()),
            generated_at=generated_at or datetime.now(UTC),
        )

    def _record_evaluation(self, evaluation: PerformanceEvaluation) -> None:
        with self._engine.begin() as connection:
            connection.execute(
                performance_evaluations.insert().values(
                    id=evaluation.id,
                    call_id=evaluation.call_id,
                    status=evaluation.status,
                    evaluated_at=evaluation.evaluated_at,
                    result_snapshot=evaluation.model_dump(mode="json"),
                )
            )

    def _latest_evaluations(self) -> dict[str, dict[str, Any]]:
        with self._engine.connect() as connection:
            rows = (
                connection.execute(
                    select(performance_evaluations).order_by(
                        performance_evaluations.c.evaluated_at.desc(),
                        performance_evaluations.c.id.desc(),
                    )
                )
                .mappings()
                .all()
            )
        latest: dict[str, dict[str, Any]] = {}
        for row in rows:
            normalized = _normalize_row(dict(row))
            key = str(normalized["call_id"])
            if key not in latest:
                latest[key] = PerformanceEvaluation.model_validate(
                    normalized["result_snapshot"]
                ).model_dump(mode="python")
        return latest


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
