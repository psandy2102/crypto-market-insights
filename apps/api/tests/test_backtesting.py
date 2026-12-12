from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

from fastapi.encoders import jsonable_encoder
from fastapi.testclient import TestClient

from crypto_market_insights.backtest_storage import (
    WalkForwardRepository,
    backtest_metadata,
)
from crypto_market_insights.backtesting import WalkForwardRequest, build_walk_forward_report
from crypto_market_insights.candle_storage import (
    create_database_engine,
)
from crypto_market_insights.candle_storage import (
    metadata as candle_metadata,
)
from crypto_market_insights.dependencies import get_walk_forward_repository
from crypto_market_insights.main import app
from crypto_market_insights.performance import PerformanceEvaluation
from crypto_market_insights.performance_storage import (
    PerformanceRepository,
    performance_calls,
    performance_evaluations,
    performance_metadata,
)
from crypto_market_insights.universe_storage import UniverseRepository, universe_metadata

START = datetime(2026, 1, 1, 0, 0, tzinfo=UTC)
AS_OF = START + timedelta(days=180)


def make_call(index: int, *, score: str = "50") -> dict[str, object]:
    signal_as_of = START + timedelta(days=index)
    brief_id = uuid4()
    call_id = uuid4()
    return {
        "id": call_id,
        "brief_id": brief_id,
        "asset_id": "bitcoin",
        "asset_symbol": "BTC",
        "venue": "kraken",
        "market_pair": "XBT/USD",
        "signal_as_of": signal_as_of,
        "recorded_at": signal_as_of + timedelta(minutes=2),
        "decision": "COIN_OF_THE_DAY",
        "bias": "long",
        "strategy_version": "daily-brief-v1",
        "interval": "1h",
        "holding_period_hours": 1,
        "execution_delay_minutes": 5,
        "fee_bps": Decimal("10"),
        "spread_bps": Decimal("5"),
        "slippage_bps": Decimal("8"),
        "input_snapshot": {"rsi_14": "55"},
        "brief_snapshot": {"id": str(brief_id), "outcome": "COIN_OF_THE_DAY"},
        "universe_snapshot": {
            "run": {"evaluated_at": signal_as_of - timedelta(minutes=1)},
            "candidates": [],
            "rankings": [
                {"canonical_asset_id": "bitcoin", "total_score": score},
            ],
        },
    }


def make_evaluation(call: dict[str, object], *, return_pct: str = "1") -> dict[str, object]:
    signal_as_of = call["signal_as_of"]
    assert isinstance(signal_as_of, datetime)
    evaluated_at = signal_as_of + timedelta(hours=2)
    exit_at = signal_as_of + timedelta(hours=1)
    return {
        "id": uuid4(),
        "call_id": call["id"],
        "status": "COMPLETE",
        "evaluated_at": evaluated_at,
        "entry_at": signal_as_of + timedelta(minutes=5),
        "exit_at": exit_at,
        "entry_price": Decimal("100"),
        "exit_price": Decimal("101"),
        "actual_entry_delay_minutes": Decimal(5),
        "actual_exit_delay_minutes": Decimal(0),
        "strategy_gross_return_pct": Decimal(return_pct),
        "strategy_net_return_pct": Decimal(return_pct) - Decimal("0.46"),
        "baseline_buy_hold_net_return_pct": Decimal(return_pct) - Decimal("0.46"),
        "fee_cost_pct": Decimal("0.20"),
        "spread_cost_pct": Decimal("0.10"),
        "slippage_cost_pct": Decimal("0.16"),
        "maximum_favourable_excursion_pct": Decimal("2"),
        "maximum_adverse_excursion_pct": Decimal("-1"),
        "maximum_drawdown_pct": Decimal("-1"),
        "candle_count": 1,
        "candle_snapshot": (),
        "reason": None,
    }


def request() -> WalkForwardRequest:
    return WalkForwardRequest(
        train_days=30,
        validation_days=14,
        test_days=14,
        step_days=14,
        minimum_validation_trades=1,
        report_as_of=AS_OF,
    )


def test_walk_forward_uses_disjoint_chronological_periods_and_test_only_metrics() -> None:
    calls = [make_call(index, score=str(20 + (index % 5) * 20)) for index in range(150)]
    evaluations = [
        make_evaluation(call, return_pct="2" if index % 2 == 0 else "-1")
        for index, call in enumerate(calls)
    ]
    baselines = {
        str(call["id"]): {
            "btc_buy_hold": Decimal("0.4"),
            "equal_weight_watchlist": Decimal("0.5"),
            "simple_trend": Decimal("0.2"),
        }
        for call in calls
    }

    report = build_walk_forward_report(
        calls,
        evaluations,
        baselines,
        request(),
        generated_at=AS_OF,
    )

    assert report.folds
    first = report.folds[0]
    assert first.train.start < first.train.end
    assert first.train.end == first.validation.start
    assert first.validation.end == first.test.start
    assert first.test.end > first.test.start
    assert len(report.folds) > 1
    assert report.folds[1].train.start == first.train.start
    assert report.folds[1].train.end > first.train.end
    assert first.threshold_tuning
    assert first.selected_score_threshold in {
        Decimal(0),
        Decimal(20),
        Decimal(40),
        Decimal(60),
        Decimal(80),
    }
    assert report.test_btc_buy_hold_expectancy_pct == Decimal("0.4")
    assert report.test_equal_weight_watchlist_expectancy_pct == Decimal("0.5")
    assert report.test_simple_trend_expectancy_pct == Decimal("0.2")
    assert first.cost_sensitivity.base_cost_expectancy_pct is not None
    assert (
        first.cost_sensitivity.double_cost_expectancy_pct
        < first.cost_sensitivity.base_cost_expectancy_pct
    )
    assert report.calibration
    assert "not predicted probabilities" in " ".join(report.limitations)


def test_overlapping_test_windows_do_not_double_count_headline_trades() -> None:
    calls = [make_call(index, score="100") for index in range(150)]
    evaluations = [make_evaluation(call) for call in calls]
    overlapping_request = request().model_copy(update={"step_days": 7})

    report = build_walk_forward_report(
        calls,
        evaluations,
        {},
        overlapping_request,
        generated_at=AS_OF,
    )

    test_call_ids = {
        str(call["id"])
        for call in calls
        if any(fold.test.start <= call["signal_as_of"] < fold.test.end for fold in report.folds)
    }
    assert report.eligible_test_trades == len(test_call_ids)
    assert any("Test windows overlap" in limitation for limitation in report.limitations)


def test_equal_weight_benchmark_requires_every_selected_asset_to_be_identifiable(
    monkeypatch,
) -> None:
    repository = WalkForwardRepository.__new__(WalkForwardRepository)
    monkeypatch.setattr(repository, "_market_return", lambda **kwargs: Decimal("1"))
    monkeypatch.setattr(repository, "_trend_return", lambda *args: Decimal("1"))
    signal_as_of = START
    call = SimpleNamespace(
        venue="kraken",
        interval="1h",
        signal_as_of=signal_as_of,
        execution_delay_minutes=5,
        fee_bps=Decimal(10),
        spread_bps=Decimal(5),
        slippage_bps=Decimal(8),
        universe_snapshot={
            "candidates": [
                {"canonical_asset_id": "asset-with-pair", "selected": True, "venue_pair": "A/USD"},
                {"canonical_asset_id": "asset-without-pair", "selected": True},
            ]
        },
    )
    evaluation = {
        "entry_at": signal_as_of + timedelta(minutes=5),
        "exit_at": signal_as_of + timedelta(hours=1),
    }

    benchmarks = repository._benchmarks(call, evaluation, request(), AS_OF)

    assert benchmarks["equal_weight_watchlist"] is None


def test_backtest_excludes_future_evaluation_snapshots_and_flags_small_samples() -> None:
    call = make_call(10)
    past_eval = make_evaluation(call)
    future_eval = make_evaluation(call)
    future_eval["evaluated_at"] = AS_OF + timedelta(seconds=1)
    future_eval["strategy_net_return_pct"] = Decimal("999")

    report = build_walk_forward_report(
        [call],
        [past_eval, future_eval],
        {},
        request(),
        generated_at=AS_OF,
    )

    assert report.complete_outcomes == 1
    assert report.insufficient_sample is True
    assert report.eligible_test_trades == 0
    assert report.test_expectancy_after_costs_pct is None


def test_walk_forward_repository_persists_report_and_api_returns_latest() -> None:
    engine = create_database_engine("sqlite:///:memory:")
    candle_metadata.create_all(engine)
    universe_metadata.create_all(engine)
    performance_metadata.create_all(engine)
    backtest_metadata.create_all(engine)
    performance_repository = PerformanceRepository(engine, UniverseRepository(engine))
    with engine.begin() as connection:
        for index in range(100):
            call = make_call(index)
            evaluation = make_evaluation(call)
            call_json = {
                key: value
                for key, value in call.items()
                if key not in {"input_snapshot", "brief_snapshot", "universe_snapshot"}
            }
            call_json.update(
                input_snapshot=jsonable_encoder(call["input_snapshot"]),
                brief_snapshot=jsonable_encoder(call["brief_snapshot"]),
                universe_snapshot=jsonable_encoder(call["universe_snapshot"]),
            )
            connection.execute(performance_calls.insert().values(**call_json))
            parsed_evaluation = PerformanceEvaluation.model_validate(evaluation)
            connection.execute(
                performance_evaluations.insert().values(
                    id=parsed_evaluation.id,
                    call_id=parsed_evaluation.call_id,
                    status=parsed_evaluation.status,
                    evaluated_at=parsed_evaluation.evaluated_at,
                    result_snapshot=parsed_evaluation.model_dump(mode="json"),
                )
            )

    repository = WalkForwardRepository(engine, performance_repository)
    app.dependency_overrides[get_walk_forward_repository] = lambda: repository
    payload = request().model_dump(mode="json")
    try:
        client = TestClient(app)
        run = client.post("/api/v1/backtests/walk-forward", json=payload)
        latest = client.get("/api/v1/backtests/walk-forward/latest")
    finally:
        app.dependency_overrides.clear()

    assert run.status_code == 200
    assert run.json()["strategy_version"] == "walk-forward-v1"
    assert latest.status_code == 200
    assert latest.json()["id"] == run.json()["id"]
    engine.dispose()
