"""Chronological walk-forward evaluation of persisted point-in-time calls."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator

BACKTEST_STRATEGY_VERSION = "walk-forward-v1"
MINIMUM_TUNING_TRADES = 5
THRESHOLD_CANDIDATES = (Decimal(0), Decimal(20), Decimal(40), Decimal(60), Decimal(80))
MINIMUM_BACKTEST_TEST_TRADES = 30


class WalkForwardRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    train_days: int = Field(default=180, ge=30, le=3650)
    validation_days: int = Field(default=60, ge=14, le=730)
    test_days: int = Field(default=60, ge=14, le=730)
    step_days: int = Field(default=60, ge=7, le=730)
    minimum_validation_trades: int = Field(default=MINIMUM_TUNING_TRADES, ge=1, le=500)
    btc_venue_pair: str = Field(default="XBT/USD", min_length=3, max_length=80)
    btc_asset_id: str = Field(default="bitcoin", min_length=1, max_length=128)
    report_as_of: datetime | None = None

    @field_validator("report_as_of")
    @classmethod
    def require_timezone(cls, value: datetime | None) -> datetime | None:
        if value is not None:
            if value.tzinfo is None or value.utcoffset() is None:
                raise ValueError("report_as_of must include a timezone.")
            return value.astimezone(UTC)
        return value


class PeriodMetrics(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    start: datetime
    end: datetime
    calls: int
    matured_calls: int
    trade_calls: int
    executed_trades: int
    no_trade_calls: int
    filtered_calls: int
    coverage_pct: Decimal | None
    no_trade_frequency_pct: Decimal | None
    expectancy_after_costs_pct: Decimal | None
    directional_accuracy_pct: Decimal | None


class CalibrationBucket(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    score_range: str
    sample_size: int
    mean_score_pct: Decimal
    directional_accuracy_pct: Decimal
    limitations: tuple[str, ...]


class CostSensitivity(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    base_cost_expectancy_pct: Decimal | None
    double_cost_expectancy_pct: Decimal | None
    triple_cost_expectancy_pct: Decimal | None


class BenchmarkMetrics(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    btc_buy_hold_expectancy_pct: Decimal | None
    btc_buy_hold_coverage: int
    equal_weight_watchlist_expectancy_pct: Decimal | None
    equal_weight_watchlist_coverage: int
    simple_trend_expectancy_pct: Decimal | None
    simple_trend_coverage: int


class WalkForwardFold(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    fold: int
    train: PeriodMetrics
    validation: PeriodMetrics
    test: PeriodMetrics
    selected_score_threshold: Decimal
    threshold_tuning: str
    calibration: tuple[CalibrationBucket, ...]
    cost_sensitivity: CostSensitivity
    benchmarks: BenchmarkMetrics


class WalkForwardReport(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: UUID
    generated_at: datetime
    strategy_version: str
    request: WalkForwardRequest
    total_calls: int
    complete_outcomes: int
    eligible_test_trades: int
    folds: tuple[WalkForwardFold, ...]
    test_expectancy_after_costs_pct: Decimal | None
    test_btc_buy_hold_expectancy_pct: Decimal | None
    test_equal_weight_watchlist_expectancy_pct: Decimal | None
    test_simple_trend_expectancy_pct: Decimal | None
    test_coverage_pct: Decimal | None
    test_no_trade_frequency_pct: Decimal | None
    calibration: tuple[CalibrationBucket, ...]
    insufficient_sample: bool
    limitations: tuple[str, ...]


def build_walk_forward_report(
    calls: list[dict[str, Any]],
    evaluations: list[dict[str, Any]],
    baseline_returns: dict[str, dict[str, Decimal | None]],
    request: WalkForwardRequest,
    *,
    generated_at: datetime,
) -> WalkForwardReport:
    """Make expanding chronological folds with validation-only threshold selection."""
    if generated_at.tzinfo is None or generated_at.utcoffset() is None:
        raise ValueError("generated_at must include a timezone.")
    generated_at = generated_at.astimezone(UTC)
    as_of = request.report_as_of or generated_at
    if as_of > generated_at:
        raise ValueError("report_as_of cannot be later than generated_at.")

    calls_by_id = {str(call["id"]): call for call in calls}
    latest: dict[str, dict[str, Any]] = {}
    for evaluation in evaluations:
        call_id = str(evaluation["call_id"])
        if call_id not in calls_by_id:
            continue
        evaluated_at = _utc(evaluation["evaluated_at"])
        if evaluated_at > as_of:
            continue
        previous = latest.get(call_id)
        if previous is None or (evaluated_at, str(evaluation["id"])) > (
            _utc(previous["evaluated_at"]),
            str(previous["id"]),
        ):
            latest[call_id] = evaluation

    completed = [
        (calls_by_id[call_id], evaluation)
        for call_id, evaluation in latest.items()
        if evaluation["status"] == "COMPLETE"
        and evaluation.get("exit_at") is not None
        and _utc(evaluation["exit_at"]) <= as_of
    ]
    completed.sort(key=lambda pair: (_utc(pair[0]["signal_as_of"]), str(pair[0]["id"])))
    folds = _walk_forward_folds(
        completed,
        baseline_returns,
        request,
        as_of=as_of,
    )
    test_rows_by_call: dict[str, tuple[dict[str, Any], dict[str, Any], Decimal]] = {}
    for _, period_rows in folds:
        for call, evaluation, threshold in period_rows:
            test_rows_by_call.setdefault(str(call["id"]), (call, evaluation, threshold))
    test_rows = list(test_rows_by_call.values())
    test_trades = [
        (call, evaluation)
        for call, evaluation, threshold in test_rows
        if _is_executed(call, threshold)
    ]
    all_test_rows = [(call, evaluation) for call, evaluation, _ in test_rows]
    aggregate_calibration = _calibration(all_test_rows)
    unique_test_ids = {str(call["id"]) for call, _ in all_test_rows}
    selected_fold_results = [result for result, _ in folds]
    limitations = [
        "Score calibration is an empirical directional hit-rate by ranking-score bucket; ranking "
        "scores are not predicted probabilities and no probabilistic Brier score is claimed.",
        "Historical candle records may have been ingested after the original signal; only "
        "captured inputs and features use the as-known-at-signal boundary.",
        "Universe survivorship is bounded by the recorded point-in-time candidate snapshot; "
        "assets absent from that source universe cannot be evaluated.",
        "Equal-weight watchlist coverage requires a complete point-in-time selected universe "
        "snapshot and outcome bars for every selected asset.",
    ]
    if len(test_trades) < MINIMUM_BACKTEST_TEST_TRADES:
        limitations.append(
            f"Only {len(test_trades)} out-of-sample directional trades; at least "
            f"{MINIMUM_BACKTEST_TEST_TRADES} are required for an informative test estimate."
        )
    if not folds:
        limitations.append(
            "Not enough matured chronological data for at least one full train, validation, "
            "and untouched test window."
        )
    if request.step_days < request.test_days and folds:
        limitations.append(
            "Test windows overlap; headline out-of-sample metrics count each call only at its "
            "first test occurrence."
        )

    return WalkForwardReport(
        id=uuid4(),
        generated_at=generated_at,
        strategy_version=BACKTEST_STRATEGY_VERSION,
        request=request,
        total_calls=len(calls),
        complete_outcomes=len(completed),
        eligible_test_trades=len(test_trades),
        folds=tuple(selected_fold_results),
        test_expectancy_after_costs_pct=_mean(
            [Decimal(evaluation["strategy_net_return_pct"]) for _, evaluation in test_trades]
        ),
        test_btc_buy_hold_expectancy_pct=_baseline_mean(
            all_test_rows, baseline_returns, "btc_buy_hold"
        ),
        test_equal_weight_watchlist_expectancy_pct=_baseline_mean(
            all_test_rows, baseline_returns, "equal_weight_watchlist"
        ),
        test_simple_trend_expectancy_pct=_baseline_mean(
            all_test_rows, baseline_returns, "simple_trend"
        ),
        test_coverage_pct=(
            Decimal(len(test_trades)) / Decimal(len(unique_test_ids)) * Decimal(100)
            if unique_test_ids
            else None
        ),
        test_no_trade_frequency_pct=(
            Decimal(sum(1 for call, _, threshold in test_rows if not _is_executed(call, threshold)))
            / Decimal(len(test_rows))
            * Decimal(100)
            if test_rows
            else None
        ),
        calibration=aggregate_calibration,
        insufficient_sample=len(test_trades) < MINIMUM_BACKTEST_TEST_TRADES,
        limitations=tuple(limitations),
    )


def _walk_forward_folds(
    completed: list[tuple[dict[str, Any], dict[str, Any]]],
    baseline_returns: dict[str, dict[str, Decimal | None]],
    request: WalkForwardRequest,
    *,
    as_of: datetime,
) -> list[tuple[WalkForwardFold, list[tuple[dict[str, Any], dict[str, Any], Decimal]]]]:
    if not completed:
        return []
    first_signal = min(_utc(call["signal_as_of"]) for call, _ in completed)
    last_outcome = max(_utc(evaluation["exit_at"]) for _, evaluation in completed)
    train_days = timedelta(days=request.train_days)
    validation_days = timedelta(days=request.validation_days)
    test_days = timedelta(days=request.test_days)
    step = timedelta(days=request.step_days)
    train_end = first_signal + train_days
    results: list[tuple[WalkForwardFold, list[tuple[dict[str, Any], dict[str, Any], Decimal]]]] = []
    fold_number = 1

    while True:
        validation_end = train_end + validation_days
        test_end = validation_end + test_days
        if test_end > as_of or test_end > last_outcome + timedelta(days=1):
            break
        train_rows = _period_rows(completed, first_signal, train_end)
        validation_rows = _period_rows(completed, train_end, validation_end)
        test_rows = _period_rows(completed, validation_end, test_end)
        if not train_rows or not validation_rows or not test_rows:
            train_end += step
            continue

        selected_threshold, tuning = _select_threshold(
            validation_rows,
            request.minimum_validation_trades,
        )
        test_policy = [(call, evaluation, selected_threshold) for call, evaluation in test_rows]
        fold_report = WalkForwardFold(
            fold=fold_number,
            train=_period_metrics(train_rows, first_signal, train_end, Decimal(0)),
            validation=_period_metrics(
                validation_rows,
                train_end,
                validation_end,
                selected_threshold,
            ),
            test=_period_metrics(test_rows, validation_end, test_end, selected_threshold),
            selected_score_threshold=selected_threshold,
            threshold_tuning=tuning,
            calibration=_calibration(test_rows),
            cost_sensitivity=_cost_sensitivity(test_policy),
            benchmarks=_benchmark_metrics(test_rows, baseline_returns),
        )
        results.append((fold_report, test_policy))
        fold_number += 1
        train_end += step
    return results


def _period_rows(
    completed: list[tuple[dict[str, Any], dict[str, Any]]],
    start: datetime,
    end: datetime,
) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    return [
        (call, evaluation)
        for call, evaluation in completed
        if start <= _utc(call["signal_as_of"]) < end and _utc(evaluation["exit_at"]) <= end
    ]


def _select_threshold(
    validation: list[tuple[dict[str, Any], dict[str, Any]]],
    minimum_trades: int,
) -> tuple[Decimal, str]:
    eligible = [
        threshold
        for threshold in THRESHOLD_CANDIDATES
        if sum(1 for call, _ in validation if _is_executed(call, threshold)) >= minimum_trades
    ]
    if not eligible:
        return Decimal(0), (
            f"No threshold retained {minimum_trades} validation trades; defaulted to 0."
        )
    scored: list[tuple[Decimal, Decimal]] = []
    for threshold in eligible:
        returns = [
            Decimal(evaluation["strategy_net_return_pct"])
            for call, evaluation in validation
            if _is_executed(call, threshold)
        ]
        expectancy = _mean(returns)
        if expectancy is not None:
            scored.append((expectancy, threshold))
    best_return = max(value for value, _ in scored)
    best_threshold = min(threshold for value, threshold in scored if value == best_return)
    return best_threshold, (
        "Selected the validation-only score threshold maximizing mean net return; "
        "training and test outcomes did not select this threshold."
    )


def _period_metrics(
    rows: list[tuple[dict[str, Any], dict[str, Any]]],
    start: datetime,
    end: datetime,
    threshold: Decimal,
) -> PeriodMetrics:
    executed = [(call, evaluation) for call, evaluation in rows if _is_executed(call, threshold)]
    directional = [
        (call, evaluation)
        for call, evaluation in executed
        if call["decision"] == "COIN_OF_THE_DAY" and call["bias"] in {"long", "short"}
    ]
    accuracy = [_is_directionally_correct(call, evaluation) for call, evaluation in directional]
    no_trades = sum(1 for call, _ in rows if call["decision"] == "NO_TRADE")
    filtered = sum(
        1
        for call, _ in rows
        if call["decision"] == "COIN_OF_THE_DAY" and not _is_executed(call, threshold)
    )
    return PeriodMetrics(
        start=start,
        end=end,
        calls=len(rows),
        matured_calls=len(rows),
        trade_calls=sum(1 for call, _ in rows if call["decision"] == "COIN_OF_THE_DAY"),
        executed_trades=len(executed),
        no_trade_calls=no_trades,
        filtered_calls=filtered,
        coverage_pct=Decimal(len(executed)) / Decimal(len(rows)) * 100 if rows else None,
        no_trade_frequency_pct=(
            Decimal(no_trades + filtered) / Decimal(len(rows)) * 100 if rows else None
        ),
        expectancy_after_costs_pct=_mean(
            [Decimal(evaluation["strategy_net_return_pct"]) for _, evaluation in executed]
        ),
        directional_accuracy_pct=(
            Decimal(sum(accuracy)) / Decimal(len(accuracy)) * 100 if accuracy else None
        ),
    )


def _calibration(
    rows: list[tuple[dict[str, Any], dict[str, Any]]],
) -> tuple[CalibrationBucket, ...]:
    bands = (
        (Decimal(0), Decimal(20), "0-20"),
        (Decimal(20), Decimal(40), "20-40"),
        (Decimal(40), Decimal(60), "40-60"),
        (Decimal(60), Decimal(80), "60-80"),
        (Decimal(80), Decimal(100), "80-100"),
    )
    scored = [
        (call, evaluation, score)
        for call, evaluation in rows
        if (score := _ranking_score(call)) is not None
        and call["decision"] == "COIN_OF_THE_DAY"
        and call["bias"] in {"long", "short"}
    ]
    buckets: list[CalibrationBucket] = []
    for low, high, label in bands:
        selected = [
            (call, evaluation, score)
            for call, evaluation, score in scored
            if low <= score < high or (high == 100 and score == 100)
        ]
        if not selected:
            continue
        accuracies = [
            _is_directionally_correct(call, evaluation) for call, evaluation, _ in selected
        ]
        mean_score = _mean([score for _, _, score in selected])
        assert mean_score is not None
        limitations = (
            ("Fewer than 30 observations; bucket accuracy is highly uncertain.",)
            if len(selected) < 30
            else ()
        )
        buckets.append(
            CalibrationBucket(
                score_range=label,
                sample_size=len(selected),
                mean_score_pct=mean_score,
                directional_accuracy_pct=Decimal(sum(accuracies)) / Decimal(len(accuracies)) * 100,
                limitations=limitations,
            )
        )
    return tuple(buckets)


def _cost_sensitivity(
    rows: list[tuple[dict[str, Any], dict[str, Any], Decimal]],
) -> CostSensitivity:
    executed = [
        evaluation
        for call, evaluation, threshold in rows
        if _is_executed(call, threshold)
        and call["decision"] == "COIN_OF_THE_DAY"
        and call["bias"] in {"long", "short"}
    ]

    def expectancy(multiplier: Decimal) -> Decimal | None:
        adjusted = []
        for evaluation in executed:
            costs = sum(
                (
                    Decimal(evaluation.get("fee_cost_pct") or 0),
                    Decimal(evaluation.get("spread_cost_pct") or 0),
                    Decimal(evaluation.get("slippage_cost_pct") or 0),
                ),
                Decimal(0),
            )
            adjusted.append(Decimal(evaluation["strategy_gross_return_pct"]) - costs * multiplier)
        return _mean(adjusted)

    return CostSensitivity(
        base_cost_expectancy_pct=expectancy(Decimal(1)),
        double_cost_expectancy_pct=expectancy(Decimal(2)),
        triple_cost_expectancy_pct=expectancy(Decimal(3)),
    )


def _benchmark_metrics(
    rows: list[tuple[dict[str, Any], dict[str, Any]]],
    baseline_returns: dict[str, dict[str, Decimal | None]],
) -> BenchmarkMetrics:
    def values_for(name: str) -> list[Decimal]:
        values = []
        for call, _ in rows:
            value = baseline_returns.get(str(call["id"]), {}).get(name)
            if value is not None:
                values.append(value)
        return values

    values = {
        name: values_for(name)
        for name in ("btc_buy_hold", "equal_weight_watchlist", "simple_trend")
    }
    return BenchmarkMetrics(
        btc_buy_hold_expectancy_pct=_mean(values["btc_buy_hold"]),
        btc_buy_hold_coverage=len(values["btc_buy_hold"]),
        equal_weight_watchlist_expectancy_pct=_mean(values["equal_weight_watchlist"]),
        equal_weight_watchlist_coverage=len(values["equal_weight_watchlist"]),
        simple_trend_expectancy_pct=_mean(values["simple_trend"]),
        simple_trend_coverage=len(values["simple_trend"]),
    )


def _baseline_mean(
    rows: list[tuple[dict[str, Any], dict[str, Any]]],
    baseline_returns: dict[str, dict[str, Decimal | None]],
    key: str,
) -> Decimal | None:
    return _mean(
        [
            value
            for call, _ in rows
            if (value := baseline_returns.get(str(call["id"]), {}).get(key)) is not None
        ]
    )


def _ranking_score(call: dict[str, Any]) -> Decimal | None:
    universe = call.get("universe_snapshot")
    if not isinstance(universe, dict):
        return None
    rankings = universe.get("rankings")
    if not isinstance(rankings, list):
        return None
    for ranking in rankings:
        if (
            isinstance(ranking, dict)
            and ranking.get("canonical_asset_id") == call.get("asset_id")
            and ranking.get("total_score") is not None
        ):
            score = Decimal(str(ranking["total_score"]))
            if Decimal(0) <= score <= Decimal(100):
                return score
    return None


def _is_executed(call: dict[str, Any], threshold: Decimal) -> bool:
    if call["decision"] != "COIN_OF_THE_DAY" or call["bias"] not in {"long", "short"}:
        return False
    score = _ranking_score(call)
    return score is None if threshold == 0 else score is not None and score >= threshold


def _is_directionally_correct(
    call: dict[str, Any],
    evaluation: dict[str, Any],
) -> bool:
    gross = Decimal(evaluation["strategy_gross_return_pct"])
    return gross > 0


def _mean(values: list[Decimal]) -> Decimal | None:
    return sum(values, Decimal(0)) / Decimal(len(values)) if values else None


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)
