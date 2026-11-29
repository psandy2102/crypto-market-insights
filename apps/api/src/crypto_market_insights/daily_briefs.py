"""Daily Coin of the Day and conditional trade setup schemas."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

DAILY_BRIEF_STRATEGY_VERSION = "daily-brief-v1"


class EntryZone(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    low: Decimal = Field(gt=0)
    high: Decimal = Field(gt=0)
    trigger: tuple[str, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def ordered_zone(self) -> "EntryZone":
        if self.low > self.high:
            raise ValueError("Entry zone low must be less than or equal to high.")
        return self


class StopInvalidation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    price: Decimal = Field(gt=0)
    reason: str = Field(min_length=1)


class TargetLevel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    price: Decimal = Field(gt=0)
    reason: str = Field(min_length=1)


class TradeSetup(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    venue: str = Field(min_length=1)
    market_pair: str = Field(min_length=1)
    as_of: datetime
    bias: Literal["long", "short", "neutral"]
    entry_zone: EntryZone
    invalidation: StopInvalidation
    targets: tuple[TargetLevel, ...] = Field(min_length=1)
    fee_bps: Decimal = Field(ge=0)
    slippage_bps: Decimal = Field(ge=0)
    gross_reward_risk: Decimal = Field(gt=0)
    post_cost_reward_risk: Decimal = Field(gt=0)
    assumptions: tuple[str, ...] = Field(min_length=1)
    expires_at: datetime

    @field_validator("venue", "market_pair")
    @classmethod
    def normalize_required_text(cls, value: str) -> str:
        normalized = " ".join(value.strip().split())
        if not normalized:
            raise ValueError("Venue and market pair cannot be empty.")
        return normalized

    @field_validator("as_of", "expires_at")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Setup timestamps must include a timezone.")
        return value.astimezone(UTC)

    @model_validator(mode="after")
    def valid_expiry_and_assumptions(self) -> "TradeSetup":
        if self.expires_at <= self.as_of:
            raise ValueError("Trade setup expiry must be after as_of.")
        if not 0 < self.entry_zone.low <= self.entry_zone.high:
            raise ValueError("Entry zone must contain positive prices.")
        return self


class DailyBriefInput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    asset_id: str = Field(min_length=1)
    asset_symbol: str = Field(min_length=2)
    venue: str = Field(min_length=1)
    market_pair: str = Field(min_length=1)
    as_of: datetime
    outcome: Literal["COIN_OF_THE_DAY", "NO_TRADE"]
    bias: Literal["long", "short", "neutral"]
    thesis: str = Field(min_length=1, max_length=4000)
    setup: TradeSetup | None = None
    suppression_reasons: tuple[str, ...] = Field(default_factory=tuple)
    input_snapshot: dict[str, object]
    universe_run_id: UUID | None = None
    risk_decision_id: UUID | None = None
    strategy_version: str = Field(default=DAILY_BRIEF_STRATEGY_VERSION, min_length=1)
    model_identity: str | None = Field(default=None, max_length=200)
    prompt_version: str | None = Field(default=None, max_length=80)

    @field_validator("as_of")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Brief as_of must include a timezone.")
        return value.astimezone(UTC)

    @model_validator(mode="after")
    def consistent_outcome(self) -> "DailyBriefInput":
        if self.outcome == "COIN_OF_THE_DAY":
            if self.setup is None:
                raise ValueError("COIN_OF_THE_DAY briefs require a trade setup.")
            if self.suppression_reasons:
                raise ValueError("Suppressed briefs must use outcome NO_TRADE.")
        elif self.setup is not None:
            raise ValueError("NO_TRADE briefs must not contain a trade setup.")
        return self


class DailyBrief(DailyBriefInput):
    id: UUID
    published_at: datetime

    @field_validator("published_at")
    @classmethod
    def published_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("published_at must include a timezone.")
        return value.astimezone(UTC)


class DailyBriefGenerator:
    """Generate briefs and suppress setups when recalculation is required."""

    def __init__(self, *, expiry: timedelta = timedelta(hours=24)) -> None:
        if expiry <= timedelta(0):
            raise ValueError("Brief expiry must be positive.")
        self._expiry = expiry

    def generate(
        self,
        *,
        asset_id: str,
        asset_symbol: str,
        venue: str,
        market_pair: str,
        as_of: datetime,
        bias: Literal["long", "short", "neutral"],
        thesis: str,
        input_snapshot: dict[str, object],
        stale: bool = False,
        material_move: bool = False,
        key_level_broken: bool = False,
        important_news: bool = False,
        unresolved_severe_event: bool = False,
        setup: TradeSetup | None = None,
        universe_run_id: UUID | None = None,
        risk_decision_id: UUID | None = None,
        strategy_version: str = DAILY_BRIEF_STRATEGY_VERSION,
        model_identity: str | None = None,
        prompt_version: str | None = None,
    ) -> DailyBriefInput:
        if as_of.tzinfo is None or as_of.utcoffset() is None:
            raise ValueError("as_of must include a timezone.")
        as_of = as_of.astimezone(UTC)
        suppressions: list[str] = []
        if stale:
            suppressions.append("STALE_DATA")
        if material_move:
            suppressions.append("MATERIAL_MOVE")
        if key_level_broken:
            suppressions.append("KEY_LEVEL_BROKEN")
        if important_news:
            suppressions.append("IMPORTANT_NEWS")
        if unresolved_severe_event:
            suppressions.append("UNRESOLVED_SEVERE_EVENT")

        outcome: Literal["COIN_OF_THE_DAY", "NO_TRADE"]
        if suppressions or setup is None:
            outcome = "NO_TRADE"
            selected_setup = None
        else:
            if setup.as_of != as_of:
                raise ValueError("Trade setup as_of must match the daily brief as_of.")
            if setup.venue.lower() != venue.strip().lower():
                raise ValueError("Trade setup venue must match the daily brief venue.")
            if setup.market_pair.upper() != market_pair.upper():
                raise ValueError("Trade setup market pair must match the daily brief pair.")
            if setup.expires_at <= as_of:
                raise ValueError("Trade setup is already expired.")
            outcome = "COIN_OF_THE_DAY"
            selected_setup = setup

        if setup is None and outcome == "NO_TRADE" and not suppressions:
            suppressions.append("INSUFFICIENT_EVIDENCE")

        return DailyBriefInput(
            asset_id=asset_id,
            asset_symbol=asset_symbol,
            venue=venue,
            market_pair=market_pair,
            as_of=as_of,
            outcome=outcome,
            bias=bias,
            thesis=thesis,
            setup=selected_setup,
            suppression_reasons=tuple(dict.fromkeys(suppressions)),
            input_snapshot=input_snapshot,
            universe_run_id=universe_run_id,
            risk_decision_id=risk_decision_id,
            strategy_version=strategy_version,
            model_identity=model_identity,
            prompt_version=prompt_version,
        )
