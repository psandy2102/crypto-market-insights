from datetime import UTC, datetime, timedelta
from decimal import Decimal

from fastapi.testclient import TestClient

from crypto_market_insights.candle_storage import create_database_engine
from crypto_market_insights.dependencies import get_scenario_outlook_repository
from crypto_market_insights.main import app
from crypto_market_insights.scenario_storage import (
    ScenarioOutlookRepository,
    scenario_metadata,
)
from crypto_market_insights.scenarios import (
    BroadMarketContext,
    EvidenceKind,
    HorizonEvidence,
    OutlookEvidence,
    OutlookHorizon,
    ScenarioOutlookGenerator,
    ScenarioOutlookInput,
)

AS_OF = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


def evidence(kind: EvidenceKind, source_ref: str, days_old: int = 1) -> OutlookEvidence:
    return OutlookEvidence(
        kind=kind,
        description=f"Observed {kind.value} evidence.",
        source_ref=source_ref,
        observed_at=AS_OF - timedelta(days=days_old),
    )


def make_input(**overrides: object) -> ScenarioOutlookInput:
    values: dict[str, object] = {
        "asset_id": "bitcoin",
        "asset_symbol": "BTC",
        "as_of": AS_OF,
        "current_price": Decimal("90000"),
        "daily_volatility": Decimal("0.02"),
        "directional_score": Decimal("-0.4"),
        "market_data_as_of": AS_OF - timedelta(hours=1),
        "evidence": {
            OutlookHorizon.WEEK: HorizonEvidence(
                drivers=(
                    evidence(EvidenceKind.TECHNICAL, "candle:2026-12-10"),
                    evidence(EvidenceKind.EVENT, "calendar:2026-12-10"),
                ),
                invalidation="A close below the observed support invalidates this case.",
                uncertainty="Near-term event risk can move price outside this band.",
            ),
            OutlookHorizon.MONTH: HorizonEvidence(
                drivers=(
                    evidence(EvidenceKind.TREND, "trend:2026-12-10"),
                    evidence(EvidenceKind.CATALYST, "catalyst:2026-12-10"),
                ),
                invalidation="A confirmed trend reversal invalidates this case.",
                uncertainty="The monthly regime can change as catalysts resolve.",
            ),
            OutlookHorizon.YEAR: HorizonEvidence(
                drivers=(
                    evidence(EvidenceKind.ADOPTION, "adoption:2026-12-10", 20),
                    evidence(EvidenceKind.MACRO, "macro:2026-12-10", 30),
                ),
                invalidation="A sustained structural demand reversal invalidates this case.",
                uncertainty="Long-range adoption and macro assumptions are highly uncertain.",
            ),
        },
        "broad_market": BroadMarketContext(
            symbol="BTC",
            directional_score=Decimal("-0.2"),
            observed_at=AS_OF - timedelta(hours=1),
        ),
    }
    values.update(overrides)
    return ScenarioOutlookInput(**values)


def test_generator_creates_ranges_with_horizon_specific_evidence_and_uncertainty() -> None:
    outlook = ScenarioOutlookGenerator().generate(make_input())

    assert [item.horizon for item in outlook.horizons] == list(OutlookHorizon)
    assert all(item.status == "AVAILABLE" for item in outlook.horizons)
    week, month, year = outlook.horizons
    assert week.uncertainty_treatment != month.uncertainty_treatment
    assert month.uncertainty_treatment != year.uncertainty_treatment
    assert week.evidence[0].kind == EvidenceKind.TECHNICAL
    assert month.evidence[0].kind == EvidenceKind.TREND
    assert year.evidence[0].kind == EvidenceKind.ADOPTION
    assert week.bull is not None and week.base is not None and week.bear is not None
    assert week.bear.price_range.low < week.base.price_range.low
    assert week.base.price_range.low < week.bull.price_range.low
    assert week.bear.return_range_pct.low < 0
    assert week.bear.return_range_pct.low.as_tuple().exponent == -2
    assert week.broad_market_context is not None
    assert "not probabilities" in week.bull.assumptions[1]
    assert year.bull is not None and month.bull is not None
    assert (
        year.bull.price_range.high - year.bull.price_range.low
        > month.bull.price_range.high - month.bull.price_range.low
    )


def test_generator_returns_insufficient_evidence_for_reused_or_stale_sources() -> None:
    inputs = make_input()
    week = inputs.evidence[OutlookHorizon.WEEK]
    repeated_source_evidence = week.model_copy(
        update={
            "drivers": (
                evidence(EvidenceKind.TECHNICAL, "same-source"),
                evidence(EvidenceKind.EVENT, "same-source"),
            )
        }
    )
    stale_market = inputs.model_copy(
        update={
            "market_data_as_of": AS_OF - timedelta(days=4),
            "evidence": {**inputs.evidence, OutlookHorizon.WEEK: repeated_source_evidence},
        }
    )

    outlook = ScenarioOutlookGenerator().generate(stale_market)

    assert outlook.horizons[0].status == "INSUFFICIENT_EVIDENCE"
    assert outlook.horizons[0].bull is None
    assert "stale" in " ".join(outlook.horizons[0].reasons)
    assert "evidence items" in " ".join(outlook.horizons[0].reasons)
    assert all(item.status == "AVAILABLE" for item in outlook.horizons[1:])


def test_scenario_outlook_api_persists_and_returns_latest_outlook() -> None:
    engine = create_database_engine("sqlite:///:memory:")
    scenario_metadata.create_all(engine)
    repository = ScenarioOutlookRepository(engine)
    app.dependency_overrides[get_scenario_outlook_repository] = lambda: repository
    payload = make_input().model_dump(mode="json")
    client = TestClient(app)
    try:
        generated = client.post("/api/v1/outlooks/generate", json=payload)
        latest = client.get("/api/v1/outlooks/latest?asset_id=bitcoin")
        insufficient = client.post(
            "/api/v1/outlooks/generate",
            json=make_input(evidence={}).model_dump(mode="json"),
        )
    finally:
        app.dependency_overrides.clear()
        engine.dispose()

    assert generated.status_code == 200
    assert generated.json()["strategy_version"] == "volatility-scenarios-v1"
    assert [item["horizon"] for item in generated.json()["horizons"]] == ["1w", "1m", "1y"]
    assert latest.status_code == 200
    assert latest.json()["id"] == generated.json()["id"]
    assert insufficient.status_code == 200
    assert all(
        item["status"] == "INSUFFICIENT_EVIDENCE" for item in insufficient.json()["horizons"]
    )
    assert all(item["bull"] is None for item in insufficient.json()["horizons"])
