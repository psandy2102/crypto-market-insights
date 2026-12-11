"""Point-in-time performance snapshots and conservative forward evaluation."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

PERFORMANCE_STRATEGY_VERSION = "forward-evaluation-v1"
MINIMUM_SAMPLE_SIZE = 30
MAX_COST_BPS = Decimal("1000")


class PerformanceCaptureRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    brief_id: UUID
    interval: Literal["1h", "4h", "1d"] = "1h"
    holding_period_hours: int = Field(default=24, ge=1, le=8760)
    execution_delay_minutes: int = Field(default=5, ge=0, le=1440)
    fee_bps: Decimal = Field(ge=0, le=MAX_COST_BPS)
    spread_bps: Decimal = Field(ge=0, le=MAX_COST_BPS)
    slippage_bps: Decimal = Field(ge=0, le=MAX_COST_BPS)


class PerformanceCall(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: UUID
    brief_id: UUID
    asset_id: str
    asset_symbol: str
    venue: str
    market_pair: str
    signal_as_of: datetime
    recorded_at: datetime
    decision: Literal["COIN_OF_THE_DAY", "NO_TRADE"]
    bias: Literal["long", "short", "neutral"]
    strategy_version: str
    interval: Literal["1h", "4h", "1d"]
    holding_period_hours: int
    execution_delay_minutes: int
    fee_bps: Decimal
    spread_bps: Decimal
    slippage_bps: Decimal
    input_snapshot: dict[str, Any]
    brief_snapshot: dict[str, Any]
    universe_snapshot: dict[str, Any] | None

    @field_validator("signal_as_of", "recorded_at")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Performance timestamps must include a timezone.")
        return value.astimezone(UTC)


class PerformanceEvaluation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: UUID = Field(default_factory=uuid4)
    call_id: UUID
    status: Literal["COMPLETE", "INSUFFICIENT_DATA"]
    evaluated_at: datetime
    entry_at: datetime | None = None
    exit_at: datetime | None = None
    entry_price: Decimal | None = None
    exit_price: Decimal | None = None
    actual_entry_delay_minutes: Decimal | None = None
    actual_exit_delay_minutes: Decimal | None = None
    strategy_gross_return_pct: Decimal | None = None
    strategy_net_return_pct: Decimal | None = None
    baseline_buy_hold_net_return_pct: Decimal | None = None
    fee_cost_pct: Decimal | None = None
    spread_cost_pct: Decimal | None = None
    slippage_cost_pct: Decimal | None = None
    maximum_favourable_excursion_pct: Decimal | None = None
    maximum_adverse_excursion_pct: Decimal | None = None
    maximum_drawdown_pct: Decimal | None = None
    candle_count: int = 0
    candle_snapshot: tuple[dict[str, Any], ...] = ()
    reason: str | None = None

    @field_validator("evaluated_at", "entry_at", "exit_at")
    @classmethod
    def require_timezone(cls, value: datetime | None) -> datetime | None:
        if value is not None:
            if value.tzinfo is None or value.utcoffset() is None:
                raise ValueError("Evaluation timestamps must include a timezone.")
            return value.astimezone(UTC)
        return value

    @model_validator(mode="after")
    def enforce_complete_metrics(self) -> "PerformanceEvaluation":
        if self.status == "COMPLETE":
            required = (
                self.entry_at,
                self.exit_at,
                self.entry_price,
                self.exit_price,
                self.strategy_gross_return_pct,
                self.strategy_net_return_pct,
                self.baseline_buy_hold_net_return_pct,
                self.maximum_favourable_excursion_pct,
                self.maximum_adverse_excursion_pct,
                self.maximum_drawdown_pct,
            )
            if any(value is None for value in required):
                raise ValueError("Complete evaluations require all return and excursion metrics.")
        return self


class PerformanceReport(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    generated_at: datetime
    sample_size: int
    trade_sample_size: int
    pending_count: int
    insufficient_data_count: int
    abstention_count: int
    outcome_coverage_pct: Decimal | None
    abstention_pct: Decimal | None
    expectancy_after_costs_pct: Decimal | None
    baseline_buy_hold_after_costs_pct: Decimal | None
    average_favourable_excursion_pct: Decimal | None
    average_adverse_excursion_pct: Decimal | None
    worst_drawdown_pct: Decimal | None
    minimum_sample_size: int = MINIMUM_SAMPLE_SIZE
    insufficient_sample: bool
    limitations: tuple[str, ...]
    evaluations: tuple[dict[str, Any], ...]


def build_performance_call(
    *,
    brief: dict[str, Any],
    universe_snapshot: dict[str, Any] | None,
    request: PerformanceCaptureRequest,
    recorded_at: datetime,
) -> PerformanceCall:
    """Freeze a persisted brief and its referenced point-in-time universe before outcomes."""
    if recorded_at.tzinfo is None or recorded_at.utcoffset() is None:
        raise ValueError("recorded_at must include a timezone.")
    recorded_at = recorded_at.astimezone(UTC)
    signal_as_of = _to_utc(brief["as_of"])
    published_at = _to_utc(brief["published_at"])
    if signal_as_of > recorded_at or published_at > recorded_at:
        raise ValueError("The brief must be published and as-of by the snapshot time.")
    fill_not_before = signal_as_of + timedelta(minutes=request.execution_delay_minutes)
    outcome_deadline = fill_not_before + timedelta(hours=request.holding_period_hours)
    if recorded_at >= outcome_deadline:
        raise ValueError("Performance snapshots must be recorded before the outcome window ends.")
    if fill_not_before < recorded_at:
        raise ValueError("The configured delayed fill must not precede the recorded snapshot.")
    if (
        universe_snapshot is not None
        and _to_utc(universe_snapshot["run"]["evaluated_at"]) > signal_as_of
    ):
        raise ValueError("The referenced universe snapshot was evaluated after the brief.")
    if universe_snapshot is not None:
        universe_snapshot = _universe_as_known_at(universe_snapshot, signal_as_of)
    if brief["outcome"] == "COIN_OF_THE_DAY" and brief.get("setup") is None:
        raise ValueError("Trade calls require the persisted brief setup.")
    bias = brief["setup"]["bias"] if brief["outcome"] == "COIN_OF_THE_DAY" else brief["bias"]
    return PerformanceCall(
        id=uuid4(),
        brief_id=request.brief_id,
        asset_id=brief["asset_id"],
        asset_symbol=brief["asset_symbol"],
        venue=brief["venue"],
        market_pair=brief["market_pair"],
        signal_as_of=signal_as_of,
        recorded_at=recorded_at,
        decision=brief["outcome"],
        bias=bias,
        strategy_version=brief["strategy_version"],
        interval=request.interval,
        holding_period_hours=request.holding_period_hours,
        execution_delay_minutes=request.execution_delay_minutes,
        fee_bps=request.fee_bps,
        spread_bps=request.spread_bps,
        slippage_bps=request.slippage_bps,
        input_snapshot=brief["input_snapshot"],
        brief_snapshot=brief,
        universe_snapshot=universe_snapshot,
    )


def evaluate_call(
    call: PerformanceCall,
    candles: list[dict[str, Any]],
    *,
    evaluated_at: datetime,
) -> PerformanceEvaluation | None:
    """Evaluate only complete, recorded candles; return None while the window is open."""
    if evaluated_at.tzinfo is None or evaluated_at.utcoffset() is None:
        raise ValueError("evaluated_at must include a timezone.")
    evaluated_at = evaluated_at.astimezone(UTC)
    horizon = timedelta(hours=call.holding_period_hours)
    eligible = [
        candle
        for candle in candles
        if candle["is_complete"]
        and _to_utc(candle["close_time"]) <= evaluated_at
        and _to_utc(candle["retrieved_at"]) <= evaluated_at
        and _to_utc(candle["open_time"]) >= call.signal_as_of
    ]
    eligible.sort(key=lambda candle: _to_utc(candle["open_time"]))
    fill_not_before = call.signal_as_of + timedelta(minutes=call.execution_delay_minutes)
    entry_candle = next(
        (candle for candle in eligible if _to_utc(candle["open_time"]) >= fill_not_before),
        None,
    )
    fallback_entry_at = call.signal_as_of + timedelta(minutes=call.execution_delay_minutes)
    deadline = fallback_entry_at + horizon
    if entry_candle is None:
        if evaluated_at < deadline:
            return None
        return _insufficient(
            call,
            evaluated_at,
            "No complete candle was available for delayed entry.",
        )

    entry_at = _to_utc(entry_candle["open_time"])
    exit_deadline = entry_at + horizon
    path = [
        candle
        for candle in eligible
        if entry_at <= _to_utc(candle["open_time"])
        and _to_utc(candle["close_time"]) <= evaluated_at
    ]
    exit_candle = next(
        (candle for candle in path if _to_utc(candle["close_time"]) >= exit_deadline),
        None,
    )
    if exit_candle is None:
        if evaluated_at < exit_deadline:
            return None
        return _insufficient(
            call,
            evaluated_at,
            "The completed candle window does not cover the configured holding period.",
        )

    exit_at = _to_utc(exit_candle["close_time"])
    evaluated_path = [
        candle
        for candle in path
        if _to_utc(candle["open_time"]) <= _to_utc(exit_candle["open_time"])
    ]
    if not _has_contiguous_candles(evaluated_path):
        return _insufficient(
            call,
            evaluated_at,
            "A candle gap prevents reliable return and excursion measurement.",
        )

    entry_price = Decimal(entry_candle["open"])
    exit_price = Decimal(exit_candle["close"])
    if entry_price <= 0:
        return _insufficient(call, evaluated_at, "Entry price is not positive.")
    direction = Decimal(
        1
        if call.decision == "COIN_OF_THE_DAY" and call.bias == "long"
        else -1
        if call.decision == "COIN_OF_THE_DAY" and call.bias == "short"
        else 0
    )
    gross_return = direction * (exit_price - entry_price) / entry_price * Decimal(100)
    round_trip_cost_bps = Decimal(2) * (call.fee_bps + call.spread_bps + call.slippage_bps)
    fee_cost = Decimal(2) * call.fee_bps / Decimal(100)
    spread_cost = Decimal(2) * call.spread_bps / Decimal(100)
    slippage_cost = Decimal(2) * call.slippage_bps / Decimal(100)
    total_cost_pct = round_trip_cost_bps / Decimal(100)
    net_return = gross_return - total_cost_pct if direction else Decimal(0)
    baseline_return = (exit_price - entry_price) / entry_price * Decimal(100) - total_cost_pct
    highs = [Decimal(candle["high"]) for candle in evaluated_path]
    lows = [Decimal(candle["low"]) for candle in evaluated_path]
    if direction > 0:
        favourable = (max(highs) - entry_price) / entry_price * Decimal(100)
        adverse = (min(lows) - entry_price) / entry_price * Decimal(100)
    elif direction < 0:
        favourable = (entry_price - min(lows)) / entry_price * Decimal(100)
        adverse = (entry_price - max(highs)) / entry_price * Decimal(100)
    else:
        favourable = Decimal(0)
        adverse = Decimal(0)
    max_drawdown = _maximum_drawdown(evaluated_path, entry_price, direction)
    return PerformanceEvaluation(
        call_id=call.id,
        status="COMPLETE",
        evaluated_at=evaluated_at,
        entry_at=entry_at,
        exit_at=exit_at,
        entry_price=entry_price,
        exit_price=exit_price,
        actual_entry_delay_minutes=Decimal(
            str((entry_at - call.signal_as_of).total_seconds() / 60)
        ),
        actual_exit_delay_minutes=Decimal(str((exit_at - exit_deadline).total_seconds() / 60)),
        strategy_gross_return_pct=gross_return,
        strategy_net_return_pct=net_return,
        baseline_buy_hold_net_return_pct=baseline_return,
        fee_cost_pct=fee_cost,
        spread_cost_pct=spread_cost,
        slippage_cost_pct=slippage_cost,
        maximum_favourable_excursion_pct=favourable,
        maximum_adverse_excursion_pct=adverse,
        maximum_drawdown_pct=max_drawdown,
        candle_count=len(evaluated_path),
        candle_snapshot=tuple(
            {
                key: value
                for key, value in candle.items()
                if key
                in {
                    "open_time",
                    "close_time",
                    "open",
                    "high",
                    "low",
                    "close",
                    "retrieved_at",
                }
            }
            for candle in evaluated_path
        ),
    )


def build_performance_report(
    calls: list[dict[str, Any]],
    evaluations: list[dict[str, Any]],
    *,
    generated_at: datetime,
) -> PerformanceReport:
    latest_by_call: dict[str, dict[str, Any]] = {}
    for evaluation in evaluations:
        call_id = str(evaluation["call_id"])
        previous = latest_by_call.get(call_id)
        if previous is None or _to_utc(evaluation["evaluated_at"]) > _to_utc(
            previous["evaluated_at"]
        ):
            latest_by_call[call_id] = evaluation

    complete = [
        evaluation for evaluation in latest_by_call.values() if evaluation["status"] == "COMPLETE"
    ]
    call_by_id = {str(call["id"]): call for call in calls}
    complete_calls = [
        call_by_id[key]
        for key in latest_by_call
        if key in call_by_id and latest_by_call[key]["status"] == "COMPLETE"
    ]
    trade_results = [
        evaluation
        for evaluation in complete
        if call_by_id.get(str(evaluation["call_id"]), {}).get("decision") == "COIN_OF_THE_DAY"
        and call_by_id.get(str(evaluation["call_id"]), {}).get("bias") in {"long", "short"}
    ]
    abstentions = sum(
        1 for call in complete_calls if call["decision"] == "NO_TRADE" or call["bias"] == "neutral"
    )
    matured_count = sum(1 for item in latest_by_call.values() if item["status"] != "PENDING")
    completed_count = len(complete)
    pending_count = len(calls) - len(latest_by_call)
    insufficient_data_count = sum(
        1 for item in latest_by_call.values() if item["status"] == "INSUFFICIENT_DATA"
    )
    minimum_sample = MINIMUM_SAMPLE_SIZE
    limitations: list[str] = []
    if len(trade_results) < minimum_sample:
        limitations.append(
            f"Only {len(trade_results)} completed trade outcomes; at least "
            f"{minimum_sample} are required for a minimally informative expectancy estimate."
        )
    if pending_count:
        limitations.append(f"{pending_count} snapshot outcome window(s) are still pending.")
    if insufficient_data_count:
        limitations.append(
            f"{insufficient_data_count} matured snapshot(s) lack sufficient candle coverage."
        )
    report_evaluations: list[dict[str, Any]] = []
    for call_id, evaluation in latest_by_call.items():
        call = call_by_id.get(call_id)
        if call is None:
            continue
        report_evaluations.append(
            {
                **evaluation,
                "asset_id": call["asset_id"],
                "asset_symbol": call["asset_symbol"],
                "decision": call["decision"],
                "bias": call["bias"],
                "strategy_version": call["strategy_version"],
                "recorded_at": call["recorded_at"],
            }
        )

    return PerformanceReport(
        generated_at=generated_at,
        sample_size=completed_count,
        trade_sample_size=len(trade_results),
        pending_count=pending_count,
        insufficient_data_count=insufficient_data_count,
        abstention_count=abstentions,
        outcome_coverage_pct=(
            Decimal(completed_count) / Decimal(matured_count) * Decimal(100)
            if matured_count
            else None
        ),
        abstention_pct=(
            Decimal(abstentions) / Decimal(completed_count) * Decimal(100)
            if completed_count
            else None
        ),
        expectancy_after_costs_pct=_mean(
            [Decimal(item["strategy_net_return_pct"]) for item in trade_results]
        ),
        baseline_buy_hold_after_costs_pct=_mean(
            [Decimal(item["baseline_buy_hold_net_return_pct"]) for item in complete]
        ),
        average_favourable_excursion_pct=_mean(
            [Decimal(item["maximum_favourable_excursion_pct"]) for item in trade_results]
        ),
        average_adverse_excursion_pct=_mean(
            [Decimal(item["maximum_adverse_excursion_pct"]) for item in trade_results]
        ),
        worst_drawdown_pct=(
            min(Decimal(item["maximum_drawdown_pct"]) for item in trade_results)
            if trade_results
            else None
        ),
        insufficient_sample=len(trade_results) < minimum_sample,
        limitations=tuple(limitations),
        evaluations=tuple(report_evaluations[:100]),
    )


def _insufficient(
    call: PerformanceCall,
    evaluated_at: datetime,
    reason: str,
) -> PerformanceEvaluation:
    return PerformanceEvaluation(
        call_id=call.id,
        status="INSUFFICIENT_DATA",
        evaluated_at=evaluated_at,
        reason=reason,
    )


def _has_contiguous_candles(candles: list[dict[str, Any]]) -> bool:
    if not candles:
        return False
    for previous, current in zip(candles, candles[1:], strict=False):
        previous_close = _to_utc(previous["close_time"])
        current_open = _to_utc(current["open_time"])
        if abs(current_open - previous_close) > timedelta(seconds=1):
            return False
    return True


def _maximum_drawdown(
    candles: list[dict[str, Any]],
    entry_price: Decimal,
    direction: Decimal,
) -> Decimal:
    if direction == 0:
        return Decimal(0)
    peak = Decimal(0)
    maximum = Decimal(0)
    for candle in candles:
        close = Decimal(candle["close"])
        return_pct = direction * (close - entry_price) / entry_price * Decimal(100)
        peak = max(peak, return_pct)
        maximum = min(maximum, return_pct - peak)
    return maximum


def _mean(values: list[Decimal]) -> Decimal | None:
    return sum(values, Decimal(0)) / Decimal(len(values)) if values else None


def _to_utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _universe_as_known_at(
    snapshot: dict[str, Any],
    signal_as_of: datetime,
) -> dict[str, Any]:
    candidates = []
    for candidate in snapshot["candidates"]:
        frozen_candidate = dict(candidate)
        for field in (
            "metadata_source_timestamp",
            "metadata_retrieved_at",
            "history_as_of",
            "effective_from",
        ):
            timestamp = frozen_candidate.get(field)
            if timestamp is not None and _to_utc(timestamp) > signal_as_of:
                raise ValueError(f"The referenced universe candidate has future {field} data.")
        effective_to = frozen_candidate.get("effective_to")
        if effective_to is not None and _to_utc(effective_to) > signal_as_of:
            frozen_candidate["effective_to"] = None
        candidates.append(frozen_candidate)
    return {**snapshot, "candidates": candidates}
