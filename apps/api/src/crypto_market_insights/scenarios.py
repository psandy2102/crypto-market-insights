"""Deterministic, evidence-gated multi-horizon scenario outlooks."""

from datetime import UTC, datetime, timedelta
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from enum import StrEnum
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

SCENARIO_STRATEGY_VERSION = "volatility-scenarios-v1"


class OutlookHorizon(StrEnum):
    WEEK = "1w"
    MONTH = "1m"
    YEAR = "1y"


class EvidenceKind(StrEnum):
    TECHNICAL = "technical"
    VOLATILITY = "volatility"
    EVENT = "event"
    TREND = "trend"
    CATALYST = "catalyst"
    SUPPLY = "supply"
    ADOPTION = "adoption"
    MACRO = "macro"
    BROAD_MARKET = "broad_market"


class OutlookEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: EvidenceKind
    description: str = Field(min_length=1, max_length=500)
    source_ref: str = Field(min_length=1, max_length=300)
    observed_at: datetime

    @field_validator("observed_at")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Evidence timestamps must include a timezone.")
        return value.astimezone(UTC)

    @field_validator("description", "source_ref")
    @classmethod
    def require_non_whitespace(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Evidence descriptions and source references cannot be blank.")
        return normalized


class HorizonEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    drivers: tuple[OutlookEvidence, ...] = ()
    invalidation: str | None = Field(default=None, min_length=1, max_length=500)
    uncertainty: str | None = Field(default=None, min_length=1, max_length=500)

    @field_validator("invalidation", "uncertainty")
    @classmethod
    def require_nonblank_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            raise ValueError("Invalidation and uncertainty text cannot be blank.")
        return normalized


class BroadMarketContext(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    symbol: str = Field(default="BTC", min_length=2, max_length=20)
    directional_score: Decimal = Field(ge=-1, le=1)
    observed_at: datetime

    @field_validator("observed_at")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Broad-market context timestamp must include a timezone.")
        return value.astimezone(UTC)


class ScenarioOutlookInput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    asset_id: str = Field(min_length=1, max_length=128)
    asset_symbol: str = Field(min_length=2, max_length=40)
    as_of: datetime
    current_price: Decimal | None = Field(default=None, gt=0)
    daily_volatility: Decimal | None = Field(default=None, gt=0, le=1)
    directional_score: Decimal | None = Field(default=None, ge=-1, le=1)
    market_data_as_of: datetime | None = None
    evidence: dict[OutlookHorizon, HorizonEvidence]
    broad_market: BroadMarketContext | None = None

    @field_validator("as_of", "market_data_as_of")
    @classmethod
    def require_timezone(cls, value: datetime | None) -> datetime | None:
        if value is not None:
            if value.tzinfo is None or value.utcoffset() is None:
                raise ValueError("Outlook timestamps must include a timezone.")
            return value.astimezone(UTC)
        return value


class ScenarioRange(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    low: Decimal = Field(gt=0)
    high: Decimal = Field(gt=0)

    @model_validator(mode="after")
    def ordered_range(self) -> "ScenarioRange":
        if self.low > self.high:
            raise ValueError("Scenario range low must not exceed high.")
        return self


class PercentageRange(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    low: Decimal
    high: Decimal

    @model_validator(mode="after")
    def ordered_range(self) -> "PercentageRange":
        if self.low > self.high:
            raise ValueError("Percentage range low must not exceed high.")
        return self


class ScenarioBand(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    price_range: ScenarioRange
    return_range_pct: PercentageRange
    drivers: tuple[OutlookEvidence, ...]
    assumptions: tuple[str, ...]
    invalidation: str
    uncertainty: str


class HorizonOutlook(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    horizon: OutlookHorizon
    status: Literal["AVAILABLE", "INSUFFICIENT_EVIDENCE"]
    start_price: Decimal | None = None
    as_of: datetime
    evidence: tuple[OutlookEvidence, ...] = ()
    broad_market_context: BroadMarketContext | None = None
    bull: ScenarioBand | None = None
    base: ScenarioBand | None = None
    bear: ScenarioBand | None = None
    uncertainty_treatment: str
    reasons: tuple[str, ...] = ()

    @model_validator(mode="after")
    def scenarios_match_status(self) -> "HorizonOutlook":
        scenarios = (self.bull, self.base, self.bear)
        if self.status == "AVAILABLE":
            if self.start_price is None or any(scenario is None for scenario in scenarios):
                raise ValueError("Available horizons require all scenario bands and a start price.")
        elif self.start_price is not None or any(scenario is not None for scenario in scenarios):
            raise ValueError("Insufficient-evidence horizons cannot contain scenario bands.")
        return self


class ScenarioOutlook(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: UUID
    asset_id: str
    asset_symbol: str
    as_of: datetime
    generated_at: datetime
    strategy_version: str
    input_snapshot: ScenarioOutlookInput
    horizons: tuple[HorizonOutlook, ...] = Field(min_length=3, max_length=3)

    @model_validator(mode="after")
    def require_all_horizons_in_order(self) -> "ScenarioOutlook":
        if tuple(item.horizon for item in self.horizons) != tuple(OutlookHorizon):
            raise ValueError("Outlook must contain the week, month, and year horizons in order.")
        return self


HORIZON_DAYS: dict[OutlookHorizon, int] = {
    OutlookHorizon.WEEK: 7,
    OutlookHorizon.MONTH: 30,
    OutlookHorizon.YEAR: 365,
}
EVIDENCE_RULES: dict[OutlookHorizon, tuple[frozenset[EvidenceKind], int, timedelta]] = {
    OutlookHorizon.WEEK: (
        frozenset(
            {
                EvidenceKind.TECHNICAL,
                EvidenceKind.VOLATILITY,
                EvidenceKind.EVENT,
                EvidenceKind.BROAD_MARKET,
            }
        ),
        2,
        timedelta(days=3),
    ),
    OutlookHorizon.MONTH: (
        frozenset(
            {
                EvidenceKind.TREND,
                EvidenceKind.CATALYST,
                EvidenceKind.SUPPLY,
                EvidenceKind.EVENT,
                EvidenceKind.BROAD_MARKET,
            }
        ),
        2,
        timedelta(days=14),
    ),
    OutlookHorizon.YEAR: (
        frozenset(
            {
                EvidenceKind.ADOPTION,
                EvidenceKind.SUPPLY,
                EvidenceKind.MACRO,
                EvidenceKind.BROAD_MARKET,
            }
        ),
        2,
        timedelta(days=90),
    ),
}
ANCHOR_EVIDENCE: dict[OutlookHorizon, frozenset[EvidenceKind]] = {
    OutlookHorizon.WEEK: frozenset({EvidenceKind.TECHNICAL, EvidenceKind.VOLATILITY}),
    OutlookHorizon.MONTH: frozenset({EvidenceKind.TREND, EvidenceKind.CATALYST}),
    OutlookHorizon.YEAR: frozenset({EvidenceKind.ADOPTION, EvidenceKind.MACRO}),
}
UNCERTAINTY_TREATMENTS = {
    OutlookHorizon.WEEK: (
        "Short-horizon band from daily volatility; sensitive to technical levels and "
        "near-term events."
    ),
    OutlookHorizon.MONTH: (
        "Wider cumulative-volatility band; trend, supply, and scheduled catalysts can "
        "change the regime."
    ),
    OutlookHorizon.YEAR: (
        "Very wide structural band; adoption, supply, and macro assumptions dominate and "
        "short-term trend is heavily discounted."
    ),
}


class ScenarioOutlookGenerator:
    """Create volatility-based scenario bands without point-price predictions."""

    def generate(self, inputs: ScenarioOutlookInput) -> ScenarioOutlook:
        horizons = tuple(self._generate_horizon(inputs, horizon) for horizon in OutlookHorizon)
        return ScenarioOutlook(
            id=uuid4(),
            asset_id=inputs.asset_id,
            asset_symbol=inputs.asset_symbol,
            as_of=inputs.as_of,
            generated_at=datetime.now(UTC),
            strategy_version=SCENARIO_STRATEGY_VERSION,
            input_snapshot=inputs,
            horizons=horizons,
        )

    @staticmethod
    def _generate_horizon(
        inputs: ScenarioOutlookInput,
        horizon: OutlookHorizon,
    ) -> HorizonOutlook:
        drivers = inputs.evidence.get(horizon, HorizonEvidence()).drivers
        allowed_kinds, minimum_count, max_age = EVIDENCE_RULES[horizon]
        reasons: list[str] = []
        if inputs.current_price is None or inputs.daily_volatility is None:
            reasons.append("Current price and daily volatility are required.")
        if inputs.market_data_as_of is None:
            reasons.append("Market-data timestamp is missing.")
        elif inputs.market_data_as_of > inputs.as_of:
            reasons.append("Market-data timestamp is later than the outlook as-of time.")
        elif inputs.as_of - inputs.market_data_as_of > max_age:
            reasons.append(f"Market data is stale for the {horizon.value} horizon.")
        fresh_by_ref: dict[str, OutlookEvidence] = {}
        for driver in drivers:
            if driver.observed_at > inputs.as_of:
                reasons.append("Evidence timestamp is later than the outlook as-of time.")
            elif (
                driver.kind in allowed_kinds
                and inputs.as_of - driver.observed_at <= max_age
            ):
                fresh_by_ref.setdefault(driver.source_ref, driver)
        fresh = tuple(fresh_by_ref.values())
        fresh_kinds = {driver.kind for driver in fresh}
        if len(fresh) < minimum_count or len(fresh_kinds) < minimum_count:
            reasons.append(
                f"At least {minimum_count} fresh, distinct evidence items and kinds are required."
            )
        if not fresh_kinds.intersection(ANCHOR_EVIDENCE[horizon]):
            reasons.append(f"Horizon-specific {horizon.value} evidence is required.")
        horizon_evidence = inputs.evidence.get(horizon, HorizonEvidence())
        if horizon_evidence.invalidation is None:
            reasons.append("A scenario invalidation condition is required.")
        if horizon_evidence.uncertainty is None:
            reasons.append("Horizon-specific uncertainty is required.")

        broad_market = inputs.broad_market
        if (
            broad_market is not None
            and (
                broad_market.observed_at > inputs.as_of
                or inputs.as_of - broad_market.observed_at > max_age
            )
        ):
            broad_market = None

        if reasons:
            return HorizonOutlook(
                horizon=horizon,
                status="INSUFFICIENT_EVIDENCE",
                as_of=inputs.as_of,
                evidence=fresh,
                broad_market_context=broad_market,
                uncertainty_treatment=UNCERTAINTY_TREATMENTS[horizon],
                reasons=tuple(reasons),
            )

        assert inputs.current_price is not None
        assert inputs.daily_volatility is not None
        evidence = horizon_evidence
        assert evidence.invalidation is not None
        assert evidence.uncertainty is not None

        days = HORIZON_DAYS[horizon]
        sigma = inputs.daily_volatility * Decimal(days).sqrt()
        local_weight = {
            OutlookHorizon.WEEK: Decimal("0.25"),
            OutlookHorizon.MONTH: Decimal("0.15"),
            OutlookHorizon.YEAR: Decimal("0.05"),
        }[horizon]
        broad_weight = {
            OutlookHorizon.WEEK: Decimal("0.10"),
            OutlookHorizon.MONTH: Decimal("0.20"),
            OutlookHorizon.YEAR: Decimal("0.30"),
        }[horizon]
        drift = (
            (inputs.directional_score or Decimal(0)) * sigma * local_weight
            + (
                broad_market.directional_score * sigma * broad_weight
                if broad_market is not None
                else Decimal(0)
            )
        )
        assumptions: tuple[str, ...] = (
            f"{days}-day horizon using daily log-return volatility scaled by sqrt({days}).",
            "Bull/base/bear bands use volatility bands, not probabilities or guaranteed forecasts.",
            f"Directional adjustment uses local weight {local_weight} and broad-market weight "
            f"{broad_weight}; long-horizon local trend is discounted.",
            "Broad-market directional context shifts the center only; its volatility is not added.",
        )
        if inputs.directional_score is None:
            assumptions += (
                "No local directional score was supplied; local directional adjustment is zero.",
            )
        bands = {
            "bull": (drift + sigma * Decimal("0.5"), drift + sigma * Decimal("1.5")),
            "base": (drift - sigma * Decimal("0.5"), drift + sigma * Decimal("0.5")),
            "bear": (drift - sigma * Decimal("1.5"), drift - sigma * Decimal("0.5")),
        }
        scenarios = {
            name: ScenarioBand(
                price_range=ScenarioRange(
                    low=_round_price(inputs.current_price * low.exp(), upward=False),
                    high=_round_price(inputs.current_price * high.exp(), upward=True),
                ),
                return_range_pct=PercentageRange(
                    low=((low.exp() - Decimal(1)) * Decimal(100)).quantize(Decimal("0.01")),
                    high=((high.exp() - Decimal(1)) * Decimal(100)).quantize(Decimal("0.01")),
                ),
                drivers=fresh,
                assumptions=assumptions,
                invalidation=evidence.invalidation,
                uncertainty=evidence.uncertainty,
            )
            for name, (low, high) in bands.items()
        }
        return HorizonOutlook(
            horizon=horizon,
            status="AVAILABLE",
            as_of=inputs.as_of,
            start_price=inputs.current_price,
            evidence=fresh,
            broad_market_context=broad_market,
            uncertainty_treatment=UNCERTAINTY_TREATMENTS[horizon],
            bull=scenarios["bull"],
            base=scenarios["base"],
            bear=scenarios["bear"],
        )


def _round_price(value: Decimal, *, upward: bool) -> Decimal:
    if value <= 0:
        raise ValueError("Projected prices must remain positive.")
    exponent = value.adjusted() - 2
    rounding = ROUND_CEILING if upward else ROUND_FLOOR
    return value.quantize(Decimal(1).scaleb(exponent), rounding=rounding)
