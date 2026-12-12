"""Persistence and benchmark data access for walk-forward backtests."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    Column,
    DateTime,
    Index,
    MetaData,
    String,
    Table,
    Uuid,
    select,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Engine

from crypto_market_insights.backtesting import (
    WalkForwardReport,
    WalkForwardRequest,
    build_walk_forward_report,
)
from crypto_market_insights.candle_storage import candles
from crypto_market_insights.performance import PerformanceEvaluation
from crypto_market_insights.performance_storage import (
    PerformanceRepository,
    performance_evaluations,
)

backtest_metadata = MetaData()
json_type = JSON().with_variant(JSONB(), "postgresql")

walk_forward_runs = Table(
    "walk_forward_runs",
    backtest_metadata,
    Column("id", Uuid(as_uuid=True), primary_key=True),
    Column("generated_at", DateTime(timezone=True), nullable=False),
    Column("strategy_version", String(64), nullable=False),
    Column("request_snapshot", json_type, nullable=False),
    Column("report_snapshot", json_type, nullable=False),
    Index("walk_forward_runs_generated_idx", "generated_at"),
)


class WalkForwardRepository:
    """Run reproducible folds over captured calls and append each complete report."""

    def __init__(self, engine: Engine, performance_repository: PerformanceRepository) -> None:
        self._engine = engine
        self._performance_repository = performance_repository

    def run(
        self,
        request: WalkForwardRequest,
        *,
        generated_at: datetime | None = None,
    ) -> WalkForwardReport:
        now = generated_at or datetime.now(UTC)
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("generated_at must include a timezone.")
        now = now.astimezone(UTC)
        as_of = request.report_as_of or now
        if as_of > now:
            raise ValueError("report_as_of cannot be later than generated_at.")

        calls = self._performance_repository.get_calls()
        evaluations = self._get_evaluations(as_of)
        call_by_id = {str(call.id): call for call in calls}
        latest = self._latest_evaluations(evaluations)
        baseline_returns: dict[str, dict[str, Decimal | None]] = {}
        for call_id, evaluation in latest.items():
            call = call_by_id.get(call_id)
            if call is None or evaluation.get("status") != "COMPLETE":
                continue
            baseline_returns[call_id] = self._benchmarks(call, evaluation, request, as_of)

        report = build_walk_forward_report(
            [call.model_dump(mode="python") for call in calls],
            evaluations,
            baseline_returns,
            request,
            generated_at=now,
        )
        with self._engine.begin() as connection:
            connection.execute(
                walk_forward_runs.insert().values(
                    id=report.id,
                    generated_at=report.generated_at,
                    strategy_version=report.strategy_version,
                    request_snapshot=request.model_dump(mode="json"),
                    report_snapshot=report.model_dump(mode="json"),
                )
            )
        return report

    def get_latest(self) -> dict[str, Any] | None:
        with self._engine.connect() as connection:
            row = (
                connection.execute(
                    select(walk_forward_runs)
                    .order_by(
                        walk_forward_runs.c.generated_at.desc(),
                        walk_forward_runs.c.id.desc(),
                    )
                    .limit(1)
                )
                .mappings()
                .first()
            )
        return _normalize_row(dict(row)) if row is not None else None

    def _get_evaluations(self, as_of: datetime) -> list[dict[str, Any]]:
        with self._engine.connect() as connection:
            rows = (
                connection.execute(
                    select(performance_evaluations)
                    .where(performance_evaluations.c.evaluated_at <= as_of)
                    .order_by(performance_evaluations.c.evaluated_at)
                )
                .mappings()
                .all()
            )
        return [
            PerformanceEvaluation.model_validate(
                _normalize_row(dict(row))["result_snapshot"]
            ).model_dump(mode="python")
            for row in rows
        ]

    @staticmethod
    def _latest_evaluations(
        evaluations: list[dict[str, Any]],
    ) -> dict[str, dict[str, Any]]:
        latest: dict[str, dict[str, Any]] = {}
        for evaluation in evaluations:
            key = str(evaluation["call_id"])
            previous = latest.get(key)
            if previous is None or _utc(evaluation["evaluated_at"]) > _utc(
                previous["evaluated_at"]
            ):
                latest[key] = evaluation
        return latest

    def _benchmarks(
        self,
        call: Any,
        evaluation: dict[str, Any],
        request: WalkForwardRequest,
        as_of: datetime,
    ) -> dict[str, Decimal | None]:
        entry_at = evaluation.get("entry_at")
        exit_at = evaluation.get("exit_at")
        if entry_at is None or exit_at is None:
            return _empty_benchmarks()

        btc_return = self._market_return(
            venue=call.venue,
            venue_pair=request.btc_venue_pair,
            interval=call.interval,
            fill_not_before=call.signal_as_of + timedelta(minutes=call.execution_delay_minutes),
            exit_not_before=_utc(exit_at),
            call=call,
            as_of=as_of,
        )

        watchlist_returns: list[Decimal] = []
        universe = call.universe_snapshot
        if universe is not None:
            selected = [
                candidate
                for candidate in universe.get("candidates", [])
                if candidate.get("selected") is True
                and candidate.get("canonical_asset_id") != request.btc_asset_id
            ]
            if selected and all(candidate.get("venue_pair") for candidate in selected):
                for candidate in selected:
                    result = self._market_return(
                        venue=call.venue,
                        venue_pair=candidate["venue_pair"],
                        interval=call.interval,
                        fill_not_before=call.signal_as_of
                        + timedelta(minutes=call.execution_delay_minutes),
                        exit_not_before=_utc(exit_at),
                        call=call,
                        as_of=as_of,
                    )
                    if result is None:
                        watchlist_returns = []
                        break
                    watchlist_returns.append(result)
        equal_weight = (
            sum(watchlist_returns, Decimal(0)) / Decimal(len(watchlist_returns))
            if watchlist_returns
            else None
        )

        trend_return = self._trend_return(call, _utc(entry_at), _utc(exit_at), as_of)
        return {
            "btc_buy_hold": btc_return,
            "equal_weight_watchlist": equal_weight,
            "simple_trend": trend_return,
        }

    def _market_return(
        self,
        *,
        venue: str,
        venue_pair: str,
        interval: str,
        fill_not_before: datetime,
        exit_not_before: datetime,
        call: Any,
        as_of: datetime,
    ) -> Decimal | None:
        bars = self._load_candles(
            venue=venue,
            venue_pair=venue_pair,
            interval=interval,
            start=fill_not_before,
            end=exit_not_before,
            retrieved_by=as_of,
        )
        entry = next(
            (bar for bar in bars if _utc(bar["open_time"]) >= fill_not_before),
            None,
        )
        if entry is None:
            return None
        exit_bar = next(
            (bar for bar in bars if _utc(bar["close_time"]) >= exit_not_before),
            None,
        )
        if exit_bar is None:
            return None
        return _net_buy_hold_return(
            Decimal(entry["open"]),
            Decimal(exit_bar["close"]),
            call.fee_bps,
            call.spread_bps,
            call.slippage_bps,
        )

    def _trend_return(
        self,
        call: Any,
        entry_at: datetime,
        exit_at: datetime,
        as_of: datetime,
    ) -> Decimal | None:
        history = self._load_candles(
            venue=call.venue,
            venue_pair=call.market_pair,
            interval=call.interval,
            end=call.signal_as_of,
            retrieved_by=call.signal_as_of,
            limit=50,
        )
        if len(history) < 50:
            return None
        closes = [Decimal(bar["close"]) for bar in history]
        fast_average = sum(closes[-20:], Decimal(0)) / Decimal(20)
        slow_average = sum(closes, Decimal(0)) / Decimal(50)
        if fast_average <= slow_average:
            return Decimal(0)
        return self._market_return(
            venue=call.venue,
            venue_pair=call.market_pair,
            interval=call.interval,
            fill_not_before=entry_at,
            exit_not_before=exit_at,
            call=call,
            as_of=as_of,
        )

    def _load_candles(
        self,
        *,
        venue: str,
        venue_pair: str,
        interval: str,
        end: datetime,
        retrieved_by: datetime,
        start: datetime | None = None,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        query = select(candles).where(
            candles.c.venue == venue.strip().lower(),
            candles.c.venue_pair == venue_pair.strip(),
            candles.c.interval == interval,
            candles.c.close_time <= end,
            candles.c.retrieved_at <= retrieved_by,
            candles.c.is_complete.is_(True),
        )
        if start is not None:
            query = query.where(candles.c.open_time >= start)
        query = query.order_by(
            candles.c.open_time.desc()
            if limit is not None and start is None
            else candles.c.open_time
        )
        if limit is not None:
            query = query.limit(limit)
        with self._engine.connect() as connection:
            rows = connection.execute(query).mappings().all()
        if limit is not None and start is None:
            rows = list(reversed(rows))
        return [_normalize_row(dict(row)) for row in rows]


def _net_buy_hold_return(
    entry: Decimal,
    exit: Decimal,
    fee_bps: Decimal,
    spread_bps: Decimal,
    slippage_bps: Decimal,
) -> Decimal | None:
    if entry <= 0:
        return None
    gross = (exit - entry) / entry * Decimal(100)
    cost = Decimal(2) * (fee_bps + spread_bps + slippage_bps) / Decimal(100)
    return gross - cost


def _empty_benchmarks() -> dict[str, Decimal | None]:
    return {
        "btc_buy_hold": None,
        "equal_weight_watchlist": None,
        "simple_trend": None,
    }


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


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)
