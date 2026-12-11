from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from crypto_market_insights.brief_storage import BriefRepository, brief_metadata
from crypto_market_insights.candle_storage import (
    candles,
    create_database_engine,
    ingestion_runs,
)
from crypto_market_insights.candle_storage import (
    metadata as candle_metadata,
)
from crypto_market_insights.daily_briefs import DailyBriefGenerator
from crypto_market_insights.dependencies import (
    get_brief_repository,
    get_performance_repository,
)
from crypto_market_insights.main import app
from crypto_market_insights.performance import (
    PerformanceCaptureRequest,
    build_performance_call,
    build_performance_report,
    evaluate_call,
)
from crypto_market_insights.performance_storage import (
    PerformanceRepository,
    performance_evaluations,
    performance_metadata,
)
from crypto_market_insights.universe_storage import UniverseRepository

SIGNAL_AS_OF = datetime(2026, 1, 1, 10, 0, tzinfo=UTC)
RECORDED_AT = SIGNAL_AS_OF + timedelta(minutes=2)
EVALUATED_AT = SIGNAL_AS_OF + timedelta(hours=4, minutes=2)


def make_brief(
    *,
    outcome: str = "COIN_OF_THE_DAY",
    bias: str = "long",
    as_of: datetime = SIGNAL_AS_OF,
    published_at: datetime = SIGNAL_AS_OF + timedelta(minutes=1),
) -> dict[str, object]:
    return {
        "id": uuid4(),
        "brief_id": uuid4(),
        "asset_id": "bitcoin",
        "asset_symbol": "BTC",
        "venue": "kraken",
        "market_pair": "XBT/USD",
        "as_of": as_of,
        "signal_as_of": as_of,
        "published_at": published_at,
        "outcome": outcome,
        "decision": outcome,
        "bias": bias,
        "strategy_version": "daily-brief-v1",
        "input_snapshot": {"rsi_14": "52"},
        "universe_run_id": None,
        "setup": {"bias": bias} if outcome == "COIN_OF_THE_DAY" else None,
    }


def make_request(**overrides: object) -> PerformanceCaptureRequest:
    values: dict[str, object] = {
        "brief_id": uuid4(),
        "interval": "1h",
        "holding_period_hours": 3,
        "execution_delay_minutes": 5,
        "fee_bps": Decimal("10"),
        "spread_bps": Decimal("5"),
        "slippage_bps": Decimal("8"),
    }
    values.update(overrides)
    return PerformanceCaptureRequest(**values)


def make_call(*, decision: str = "COIN_OF_THE_DAY", bias: str = "long"):
    brief = make_brief(outcome=decision, bias=bias)
    request = make_request(brief_id=brief["brief_id"])
    return build_performance_call(
        brief=brief,
        universe_snapshot=None,
        request=request,
        recorded_at=RECORDED_AT,
    )


def make_candles() -> list[dict[str, object]]:
    data: list[dict[str, object]] = []
    for index, (opening, high, low, closing) in enumerate(
        [
            ("100", "112", "98", "105"),
            ("105", "111", "104", "108"),
            ("108", "110", "100", "102"),
        ]
    ):
        open_time = SIGNAL_AS_OF + timedelta(hours=index + 1)
        close_time = open_time + timedelta(hours=1)
        data.append(
            {
                "venue": "kraken",
                "venue_pair": "XBT/USD",
                "interval": "1h",
                "open_time": open_time,
                "close_time": close_time,
                "open": Decimal(opening),
                "high": Decimal(high),
                "low": Decimal(low),
                "close": Decimal(closing),
                "is_complete": True,
                "retrieved_at": close_time + timedelta(minutes=1),
            }
        )
    return data


def test_call_snapshot_requires_outcome_window_to_be_future() -> None:
    brief = make_brief()
    request = make_request(brief_id=brief["brief_id"])

    with pytest.raises(ValueError, match="before the outcome window ends"):
        build_performance_call(
            brief=brief,
            universe_snapshot=None,
            request=request,
            recorded_at=SIGNAL_AS_OF + timedelta(hours=4),
        )

    with pytest.raises(ValueError, match="delayed fill must not precede"):
        build_performance_call(
            brief=brief,
            universe_snapshot=None,
            request=request,
            recorded_at=SIGNAL_AS_OF + timedelta(minutes=6),
        )


def test_trade_snapshot_uses_persisted_setup_direction() -> None:
    brief = make_brief()
    brief["setup"] = {"bias": "short"}
    call = build_performance_call(
        brief=brief,
        universe_snapshot=None,
        request=make_request(brief_id=brief["brief_id"]),
        recorded_at=RECORDED_AT,
    )

    assert call.bias == "short"


def test_call_rejects_universe_snapshots_evaluated_after_the_brief() -> None:
    brief = make_brief()
    request = make_request(brief_id=brief["brief_id"])

    with pytest.raises(ValueError, match="evaluated after the brief"):
        build_performance_call(
            brief=brief,
            universe_snapshot={"run": {"evaluated_at": SIGNAL_AS_OF + timedelta(seconds=1)}},
            request=request,
            recorded_at=RECORDED_AT,
        )

    snapshot = {
        "run": {"evaluated_at": SIGNAL_AS_OF - timedelta(minutes=1)},
        "candidates": [
            {
                "effective_from": SIGNAL_AS_OF - timedelta(minutes=1),
                "effective_to": SIGNAL_AS_OF + timedelta(days=1),
                "metadata_source_timestamp": SIGNAL_AS_OF - timedelta(minutes=1),
                "metadata_retrieved_at": SIGNAL_AS_OF - timedelta(minutes=1),
                "history_as_of": SIGNAL_AS_OF - timedelta(minutes=1),
            }
        ],
        "rankings": [],
    }
    call = build_performance_call(
        brief=brief,
        universe_snapshot=snapshot,
        request=request,
        recorded_at=RECORDED_AT,
    )
    assert call.universe_snapshot is not None
    assert call.universe_snapshot["candidates"][0]["effective_to"] is None

    snapshot["candidates"][0]["metadata_source_timestamp"] = SIGNAL_AS_OF + timedelta(seconds=1)
    with pytest.raises(ValueError, match="future metadata_source_timestamp"):
        build_performance_call(
            brief=brief,
            universe_snapshot=snapshot,
            request=request,
            recorded_at=RECORDED_AT,
        )


def test_forward_evaluation_includes_costs_delayed_fill_excursions_and_drawdown() -> None:
    call = make_call()

    evaluation = evaluate_call(call, make_candles(), evaluated_at=EVALUATED_AT)

    assert evaluation is not None
    assert evaluation.status == "COMPLETE"
    assert evaluation.entry_price == Decimal("100")
    assert evaluation.exit_price == Decimal("102")
    assert evaluation.actual_entry_delay_minutes == Decimal("60.0")
    assert evaluation.actual_exit_delay_minutes == Decimal("0.0")
    assert evaluation.strategy_gross_return_pct == Decimal("2")
    assert evaluation.strategy_net_return_pct == Decimal("1.54")
    assert evaluation.baseline_buy_hold_net_return_pct == Decimal("1.54")
    assert evaluation.fee_cost_pct == Decimal("0.2")
    assert evaluation.spread_cost_pct == Decimal("0.1")
    assert evaluation.slippage_cost_pct == Decimal("0.16")
    assert evaluation.maximum_favourable_excursion_pct == Decimal("12")
    assert evaluation.maximum_adverse_excursion_pct == Decimal("-2")
    assert evaluation.maximum_drawdown_pct == Decimal("-6")


def test_evaluation_waits_for_forward_horizon_and_rejects_gapped_or_future_data() -> None:
    call = make_call()
    candles = make_candles()

    assert (
        evaluate_call(
            call,
            candles,
            evaluated_at=SIGNAL_AS_OF + timedelta(hours=3),
        )
        is None
    )

    gapped = [candles[0], {**candles[2], "open_time": SIGNAL_AS_OF + timedelta(hours=4)}]
    missing = evaluate_call(call, gapped, evaluated_at=EVALUATED_AT)
    assert missing is not None
    assert missing.status == "INSUFFICIENT_DATA"
    assert "gap" in (missing.reason or "")

    future_retrieval = [
        {**candle, "retrieved_at": EVALUATED_AT + timedelta(seconds=1)} for candle in candles
    ]
    excluded = evaluate_call(call, future_retrieval, evaluated_at=EVALUATED_AT)
    assert excluded is not None
    assert excluded.status == "INSUFFICIENT_DATA"


def test_no_trade_is_counted_as_abstention_and_report_flags_small_samples() -> None:
    call = make_call(decision="NO_TRADE", bias="neutral")
    evaluation = evaluate_call(call, make_candles(), evaluated_at=EVALUATED_AT)
    assert evaluation is not None
    assert evaluation.strategy_net_return_pct == 0

    report = build_performance_report(
        [call.model_dump(mode="json")],
        [evaluation.model_dump(mode="python")],
        generated_at=EVALUATED_AT,
    )

    assert report.sample_size == 1
    assert report.trade_sample_size == 0
    assert report.abstention_count == 1
    assert report.abstention_pct == 100
    assert report.expectancy_after_costs_pct is None
    assert report.baseline_buy_hold_after_costs_pct == Decimal("1.54")
    assert report.insufficient_sample is True
    assert report.minimum_sample_size == 30


def test_performance_repository_appends_snapshot_and_outcome_rows() -> None:
    engine = create_database_engine("sqlite:///:memory:")
    candle_metadata.create_all(engine)
    performance_metadata.create_all(engine)
    repository = PerformanceRepository(engine, UniverseRepository(engine))
    call = make_call()
    ingestion_run_id = uuid4()
    with engine.begin() as connection:
        connection.execute(
            ingestion_runs.insert().values(
                id=ingestion_run_id,
                venue="kraken",
                venue_pair="XBT/USD",
                interval="1h",
                status="succeeded",
                started_at=SIGNAL_AS_OF,
                completed_at=EVALUATED_AT,
                received_count=3,
                upserted_count=3,
                diagnostics=[],
            )
        )
        connection.execute(
            candles.insert(),
            [
                {
                    **candle,
                    "base_symbol": "BTC",
                    "quote_symbol": "USD",
                    "volume": Decimal("1"),
                    "source_timestamp": candle["close_time"],
                    "ingestion_run_id": ingestion_run_id,
                }
                for candle in make_candles()
            ],
        )
        call_values = call.model_dump(mode="python")
        json_values = call.model_dump(mode="json")
        for field in ("input_snapshot", "brief_snapshot", "universe_snapshot"):
            call_values[field] = json_values[field]
        connection.execute(
            performance_metadata.tables["performance_calls"].insert().values(**call_values)
        )

    results = repository.evaluate_pending(evaluated_at=EVALUATED_AT)
    report = repository.get_report(generated_at=EVALUATED_AT)
    with engine.connect() as connection:
        stored_results = connection.execute(select(performance_evaluations)).all()

    assert len(results) == 1
    assert results[0].status == "COMPLETE"
    assert report.sample_size == 1
    assert len(stored_results) == 1
    engine.dispose()


def test_capture_api_freezes_existing_brief_and_rejects_duplicate_policy() -> None:
    engine = create_database_engine("sqlite:///:memory:")
    candle_metadata.create_all(engine)
    brief_metadata.create_all(engine)
    performance_metadata.create_all(engine)
    brief_repository = BriefRepository(engine)
    performance_repository = PerformanceRepository(engine, UniverseRepository(engine))
    brief_id = brief_repository.publish(
        DailyBriefGenerator().generate(
            asset_id="bitcoin",
            asset_symbol="BTC",
            venue="kraken",
            market_pair="XBT/USD",
            as_of=datetime.now(UTC) - timedelta(minutes=1),
            bias="neutral",
            thesis="Abstain while evidence is incomplete.",
            input_snapshot={"rsi_14": "50"},
        )
    )
    app.dependency_overrides[get_brief_repository] = lambda: brief_repository
    app.dependency_overrides[get_performance_repository] = lambda: performance_repository
    body = {
        "brief_id": str(brief_id),
        "interval": "1h",
        "holding_period_hours": 24,
        "execution_delay_minutes": 5,
        "fee_bps": "10",
        "spread_bps": "5",
        "slippage_bps": "8",
    }
    try:
        client = TestClient(app)
        captured = client.post("/api/v1/performance/snapshots", json=body)
        duplicate = client.post("/api/v1/performance/snapshots", json=body)
        snapshots = client.get("/api/v1/performance/snapshots?asset_id=bitcoin")
        report = client.get("/api/v1/performance/report")
        evaluated = client.post("/api/v1/performance/evaluate")
    finally:
        app.dependency_overrides.clear()

    assert captured.status_code == 200
    assert captured.json()["input_snapshot"] == {"rsi_14": "50"}
    assert duplicate.status_code == 409
    assert snapshots.status_code == 200
    assert len(snapshots.json()) == 1
    assert report.status_code == 200
    assert report.json()["sample_size"] == 0
    assert evaluated.status_code == 200
    assert evaluated.json()["pending_count"] == 1
    engine.dispose()
