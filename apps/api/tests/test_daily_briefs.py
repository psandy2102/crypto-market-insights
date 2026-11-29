from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from crypto_market_insights.brief_storage import BriefRepository, brief_metadata
from crypto_market_insights.candle_storage import create_database_engine
from crypto_market_insights.daily_briefs import (
    DAILY_BRIEF_STRATEGY_VERSION,
    DailyBriefGenerator,
    EntryZone,
    StopInvalidation,
    TargetLevel,
    TradeSetup,
)
from crypto_market_insights.dependencies import get_brief_repository
from crypto_market_insights.main import app

AS_OF = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)


def make_setup(**overrides: object) -> TradeSetup:
    values: dict[str, object] = {
        "venue": "kraken",
        "market_pair": "XBT/USD",
        "as_of": AS_OF,
        "bias": "long",
        "entry_zone": EntryZone(
            low=Decimal("95000"),
            high=Decimal("96000"),
            trigger=("close above 96000", "hold for 15 minutes"),
        ),
        "invalidation": StopInvalidation(
            price=Decimal("93000"),
            reason="A close below reclaimed support invalidates the thesis.",
        ),
        "targets": (
            TargetLevel(price=Decimal("99000"), reason="Prior resistance."),
            TargetLevel(price=Decimal("102000"), reason="Measured breakout target."),
        ),
        "fee_bps": Decimal("10"),
        "slippage_bps": Decimal("10"),
        "gross_reward_risk": Decimal("2"),
        "post_cost_reward_risk": Decimal("1.996"),
        "assumptions": ("Fees and slippage are estimates.", "No stop guarantee."),
        "expires_at": AS_OF + timedelta(hours=24),
    }
    values.update(overrides)
    return TradeSetup(**values)


def test_trade_setup_is_conditional_and_contains_all_required_fields() -> None:
    setup = make_setup()

    assert setup.venue == "kraken"
    assert setup.market_pair == "XBT/USD"
    assert setup.as_of == AS_OF
    assert setup.entry_zone.trigger
    assert setup.invalidation.price == Decimal("93000")
    assert setup.targets
    assert setup.fee_bps + setup.slippage_bps == Decimal("20")
    assert setup.expires_at > setup.as_of


@pytest.mark.parametrize(
    "overrides",
    [
        {
            "entry_zone": {
                "low": Decimal("97"),
                "high": Decimal("96"),
                "trigger": ("test",),
            }
        },
        {"expires_at": AS_OF},
    ],
)
def test_trade_setup_rejects_invalid_zones_and_expiry(overrides: dict[str, object]) -> None:
    values = dict(
        venue="kraken",
        market_pair="XBT/USD",
        as_of=AS_OF,
        bias="long",
        entry_zone=EntryZone(low=Decimal("95"), high=Decimal("96"), trigger=("test",)),
        invalidation=StopInvalidation(price=Decimal("93"), reason="Invalidation."),
        targets=(TargetLevel(price=Decimal("100"), reason="Target."),),
        fee_bps=Decimal("10"),
        slippage_bps=Decimal("10"),
        gross_reward_risk=Decimal("2"),
        post_cost_reward_risk=Decimal("1.996"),
        assumptions=("Costs are estimates.",),
        expires_at=AS_OF + timedelta(hours=24),
    )
    values.update(overrides)
    with pytest.raises(ValueError):
        TradeSetup(**values)


def test_generator_publishes_coin_of_the_day_with_strategy_context() -> None:
    brief = DailyBriefGenerator().generate(
        asset_id="bitcoin",
        asset_symbol="BTC",
        venue="kraken",
        market_pair="XBT/USD",
        as_of=AS_OF,
        bias="long",
        thesis="Momentum is constructive above reclaimed support.",
        input_snapshot={"close": "96500", "atr": "1200"},
        setup=make_setup(),
        universe_run_id=UUID(int=1),
        risk_decision_id=UUID(int=2),
        model_identity="local-model:latest",
        prompt_version="grounded-summary-v1",
    )

    assert brief.outcome == "COIN_OF_THE_DAY"
    assert brief.setup is not None
    assert brief.strategy_version == DAILY_BRIEF_STRATEGY_VERSION
    assert brief.model_identity == "local-model:latest"
    assert brief.input_snapshot == {"close": "96500", "atr": "1200"}


@pytest.mark.parametrize(
    ("flag", "reason"),
    [
        ("stale", "STALE_DATA"),
        ("material_move", "MATERIAL_MOVE"),
        ("key_level_broken", "KEY_LEVEL_BROKEN"),
        ("important_news", "IMPORTANT_NEWS"),
        ("unresolved_severe_event", "UNRESOLVED_SEVERE_EVENT"),
    ],
)
def test_material_change_suppresses_trade_setup(flag: str, reason: str) -> None:
    brief = DailyBriefGenerator().generate(
        asset_id="bitcoin",
        asset_symbol="BTC",
        venue="kraken",
        market_pair="XBT/USD",
        as_of=AS_OF,
        bias="long",
        thesis="The previous setup is no longer valid.",
        input_snapshot={},
        setup=make_setup(),
        **{flag: True},
    )

    assert brief.outcome == "NO_TRADE"
    assert brief.setup is None
    assert reason in brief.suppression_reasons


def test_repository_publishes_append_only_and_rejects_duplicate_asset_date() -> None:
    engine = create_database_engine("sqlite:///:memory:")
    brief_metadata.create_all(engine)
    repository = BriefRepository(engine)
    brief = DailyBriefGenerator().generate(
        asset_id="bitcoin",
        asset_symbol="BTC",
        venue="kraken",
        market_pair="XBT/USD",
        as_of=AS_OF,
        bias="long",
        thesis="Conditional continuation setup.",
        input_snapshot={"close": "96500"},
        setup=make_setup(),
    )

    brief_id = repository.publish(brief)
    assert repository.get_by_id(brief_id)["outcome"] == "COIN_OF_THE_DAY"
    assert repository.get_latest()["id"] == brief_id
    assert len(repository.get_by_date(AS_OF.date())) == 1

    with pytest.raises(ValueError, match="already published"):
        repository.publish(brief)
    engine.dispose()


def test_daily_brief_api_publishes_and_reads_by_date_and_latest() -> None:
    engine = create_database_engine("sqlite:///:memory:")
    brief_metadata.create_all(engine)
    repository = BriefRepository(engine)
    app.dependency_overrides[get_brief_repository] = lambda: repository
    payload = {
        "asset_id": "bitcoin",
        "asset_symbol": "BTC",
        "venue": "kraken",
        "market_pair": "XBT/USD",
        "as_of": AS_OF.isoformat(),
        "outcome": "NO_TRADE",
        "bias": "neutral",
        "thesis": "Evidence is insufficient for a forced setup.",
        "setup": None,
        "suppression_reasons": ["INSUFFICIENT_EVIDENCE"],
        "input_snapshot": {"fresh": True},
        "strategy_version": "daily-brief-v1",
    }
    try:
        published = TestClient(app).post("/api/v1/briefs/publish", json=payload)
        latest = TestClient(app).get("/api/v1/briefs/latest")
        by_date = TestClient(app).get("/api/v1/briefs/2026-11-28")
        duplicate = TestClient(app).post("/api/v1/briefs/publish", json=payload)
    finally:
        app.dependency_overrides.clear()
        engine.dispose()

    assert published.status_code == 200
    assert published.json()["outcome"] == "NO_TRADE"
    assert published.json()["setup"] is None
    assert latest.status_code == 200
    assert by_date.status_code == 200
    assert len(by_date.json()) == 1
    assert duplicate.status_code == 409
