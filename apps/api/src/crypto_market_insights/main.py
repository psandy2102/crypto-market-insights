"""FastAPI application entry point."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator

from crypto_market_insights.backtest_storage import WalkForwardRepository
from crypto_market_insights.backtesting import WalkForwardReport, WalkForwardRequest
from crypto_market_insights.brief_storage import BriefRepository
from crypto_market_insights.candle_ingestion import (
    CandleIngestionError,
    CandleIngestionService,
)
from crypto_market_insights.candle_storage import CandleRepository
from crypto_market_insights.config import get_settings
from crypto_market_insights.daily_briefs import DailyBrief, DailyBriefInput
from crypto_market_insights.dependencies import (
    get_brief_repository,
    get_candle_repository,
    get_llm_summary_service,
    get_news_repository,
    get_performance_repository,
    get_risk_decision_repository,
    get_scenario_outlook_repository,
    get_universe_repository,
    get_walk_forward_repository,
)
from crypto_market_insights.health import health_check
from crypto_market_insights.kraken import (
    VenueMarketDataError,
    create_venue_market_data_provider,
)
from crypto_market_insights.llm_summaries import (
    MAX_ARTICLES,
    GroundedSummaryService,
    SummaryClaim,
    SummaryInputError,
    SummaryOutputError,
    SummaryProviderError,
)
from crypto_market_insights.news import (
    NewsIngestionService,
    RssNewsProvider,
    parse_feed_configuration,
)
from crypto_market_insights.news_storage import NewsRepository
from crypto_market_insights.performance import (
    PerformanceCall,
    PerformanceCaptureRequest,
    PerformanceReport,
)
from crypto_market_insights.performance_storage import PerformanceRepository
from crypto_market_insights.risk_gates import (
    RiskGateEvaluator,
    RiskGateInput,
    RiskGatePolicy,
)
from crypto_market_insights.risk_storage import RiskDecisionRepository
from crypto_market_insights.scenario_storage import ScenarioOutlookRepository
from crypto_market_insights.scenarios import (
    ScenarioOutlook,
    ScenarioOutlookGenerator,
    ScenarioOutlookInput,
)
from crypto_market_insights.universe_storage import UniverseRepository

app = FastAPI(title="Crypto Market Insights API")


class CandleIngestionRequest(BaseModel):
    """Validated request to ingest one configured venue pair and interval."""

    model_config = ConfigDict(extra="forbid")

    base_symbol: str = Field(min_length=2, max_length=20, pattern=r"^[A-Za-z0-9]+$")
    quote_symbol: str = Field(min_length=2, max_length=20, pattern=r"^[A-Za-z0-9]+$")
    interval: str = Field(min_length=2, max_length=16)
    since: datetime | None = None

    @field_validator("since")
    @classmethod
    def since_must_be_timezone_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("since must include a timezone.")
        return value


class CandleIngestionResponse(BaseModel):
    run_id: UUID
    venue: str
    pair: str
    interval: str
    status: str
    received_count: int
    upserted_count: int
    diagnostics: list[dict[str, Any]]


class ProviderHealthResponse(BaseModel):
    venue: str
    status: str
    last_attempt_at: datetime
    last_success_at: datetime | None
    last_error: str | None
    last_run_id: UUID


class CandleFreshnessResponse(BaseModel):
    venue: str
    venue_pair: str
    interval: str
    latest_close_time: datetime
    last_retrieved_at: datetime
    candle_count: int


class StoredCandleResponse(BaseModel):
    venue: str
    venue_pair: str
    base_symbol: str
    quote_symbol: str
    interval: str
    open_time: datetime
    close_time: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal
    is_complete: bool
    source_timestamp: datetime
    retrieved_at: datetime


class FailedIngestionResponse(BaseModel):
    id: UUID
    venue: str
    venue_pair: str
    interval: str
    status: str
    started_at: datetime
    completed_at: datetime | None
    received_count: int
    upserted_count: int
    diagnostics: list[dict[str, Any]]
    error_message: str | None


class DataHealthResponse(BaseModel):
    providers: list[ProviderHealthResponse]
    freshness: list[CandleFreshnessResponse]
    recent_failed_runs: list[FailedIngestionResponse]


class UniverseRunResponse(BaseModel):
    id: UUID
    evaluated_at: datetime
    venue: str
    quote_currency: str
    metadata_provider: str
    universe_version: str
    ranking_strategy_version: str
    requested_size: int
    candidate_count: int
    selected_count: int
    no_trade: bool
    ranking_weights: dict[str, float]


class UniverseCandidateResponse(BaseModel):
    provider_asset_id: str
    canonical_asset_id: str
    symbol: str
    name: str
    venue_pair: str | None
    asset_types: list[str]
    history_timeframe: str
    market_cap: Decimal | None
    quote_volume: Decimal | None
    metadata_source_timestamp: datetime
    metadata_retrieved_at: datetime
    history_candle_count: int
    history_as_of: datetime | None
    data_quality_score: Decimal | None
    eligible: bool
    selected: bool
    selection_rank: int | None
    exclusion_reasons: list[str]
    effective_from: datetime | None
    effective_to: datetime | None


class UniverseRankingResponse(BaseModel):
    provider_asset_id: str
    canonical_asset_id: str
    symbol: str
    venue_pair: str
    strategy_version: str
    component_scores: dict[str, float] | None
    total_score: float | None
    rank: int | None
    gate_failures: list[str]


class LatestUniverseResponse(BaseModel):
    run: UniverseRunResponse
    candidates: list[UniverseCandidateResponse]
    rankings: list[UniverseRankingResponse]


class RiskGateReasonResponse(BaseModel):
    code: str
    message: str


class RiskGateDecisionResponse(BaseModel):
    candidate_asset_id: str
    strategy_version: str
    outcome: str
    approved: bool
    reasons: list[RiskGateReasonResponse]
    evaluated_at: datetime
    expires_at: datetime
    post_cost_reward_risk: Decimal | None


class NewsArticleResponse(BaseModel):
    id: UUID
    canonical_url: str
    title: str
    publisher: str
    language: str
    published_at: datetime | None
    retrieved_at: datetime
    excerpt: str | None
    title_fingerprint: str
    source_count: int


class NewsFeedHealthResponse(BaseModel):
    feed_id: str
    url: str
    status: str
    last_attempt_at: datetime
    last_success_at: datetime | None
    last_error: str | None
    stale: bool
    stale_after_seconds: int


class NewsFeedRunResponse(BaseModel):
    id: UUID
    feed_id: str
    url: str
    status: str
    started_at: datetime
    completed_at: datetime | None
    articles_received: int
    articles_persisted: int
    canonical_articles_added: int
    duplicates_collapsed: int
    error_code: str | None
    error_message: str | None


class NewsHealthResponse(BaseModel):
    feeds: list[NewsFeedHealthResponse]
    recent_runs: list[NewsFeedRunResponse]


class NewsPollRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    feeds: list[dict[str, str]] = Field(default_factory=list)


class GroundedSummaryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    article_ids: list[UUID] = Field(min_length=1, max_length=MAX_ARTICLES)
    deterministic_features: dict[str, Any] = Field(default_factory=dict)


class GroundedSummaryResponse(BaseModel):
    id: UUID
    model_identity: str
    prompt_version: str
    generation_parameters: dict[str, int | float]
    article_ids: list[UUID]
    summary: str
    claims: list[SummaryClaim]
    uncertainty: str
    unknowns: list[str]


@app.get("/health")
def get_health() -> dict[str, str]:
    """Return API readiness status."""
    return health_check()


@app.post("/api/v1/candles/ingest", response_model=CandleIngestionResponse)
def ingest_candles(
    request: CandleIngestionRequest,
    repository: Annotated[CandleRepository, Depends(get_candle_repository)],
) -> dict[str, Any]:
    """Fetch, validate, and upsert one supported pair's candle batch."""
    settings = get_settings()
    provider = create_venue_market_data_provider(settings)
    try:
        service = CandleIngestionService(repository)
        try:
            return service.ingest(
                provider,
                base_symbol=request.base_symbol,
                quote_symbol=request.quote_symbol,
                interval=request.interval,
                since=request.since,
            )
        except CandleIngestionError as error:
            raise HTTPException(
                status_code=422,
                detail={
                    "message": str(error),
                    "diagnostics": [
                        diagnostic.model_dump(mode="json") for diagnostic in error.diagnostics
                    ],
                },
            ) from error
        except VenueMarketDataError as error:
            raise HTTPException(
                status_code=502,
                detail={
                    "message": str(error),
                    "venue": error.venue,
                    "operation": error.operation,
                    "attempts": error.attempts,
                    "status_code": error.status_code,
                    "failed_at": error.failed_at.isoformat(),
                    "retryable": error.retryable,
                },
            ) from error
    finally:
        provider.close()


@app.get("/api/v1/data-health", response_model=DataHealthResponse)
def get_data_health(
    repository: Annotated[CandleRepository, Depends(get_candle_repository)],
) -> dict[str, Any]:
    """Expose venue provider state, candle freshness, and recent failed runs."""
    result = repository.get_data_health()
    return {
        "providers": result["providers"],
        "freshness": [
            {
                **row,
                "latest_close_time": _to_utc(row["latest_close_time"]),
                "last_retrieved_at": _to_utc(row["last_retrieved_at"]),
            }
            for row in result["freshness"]
        ],
        "recent_failed_runs": [
            {
                **row,
                "started_at": _to_utc(row["started_at"]),
                "completed_at": (_to_utc(row["completed_at"]) if row["completed_at"] else None),
            }
            for row in result["recent_failed_runs"]
        ],
    }


@app.get("/api/v1/candles", response_model=list[StoredCandleResponse])
def get_stored_candles(
    repository: Annotated[CandleRepository, Depends(get_candle_repository)],
    venue: str,
    venue_pair: str,
    interval: str,
    limit: int = 300,
) -> list[dict[str, Any]]:
    """Return persisted candles for one exact venue pair and interval."""
    try:
        return repository.get_candles(
            venue=venue,
            venue_pair=venue_pair,
            interval=interval,
            limit=limit,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@app.get("/api/v1/universe/latest", response_model=LatestUniverseResponse)
def get_latest_universe(
    repository: Annotated[UniverseRepository, Depends(get_universe_repository)],
    venue: str | None = None,
) -> dict[str, Any]:
    """Expose the latest point-in-time membership and component-level rankings."""
    result = repository.get_latest(venue=venue)
    if result is None:
        raise HTTPException(status_code=404, detail="No universe snapshot is available.")
    result["run"]["ranking_weights"] = {
        key: float(value) for key, value in result["run"]["ranking_weights"].items()
    }
    for ranking in result["rankings"]:
        if ranking["component_scores"] is not None:
            ranking["component_scores"] = {
                key: float(value) for key, value in ranking["component_scores"].items()
            }
        if ranking["total_score"] is not None:
            ranking["total_score"] = float(ranking["total_score"])
    return result


@app.post("/api/v1/risk-gates/evaluate", response_model=RiskGateDecisionResponse)
def evaluate_risk_gate(
    inputs: RiskGateInput,
    repository: Annotated[
        RiskDecisionRepository,
        Depends(get_risk_decision_repository),
    ],
) -> dict[str, Any]:
    """Persist and return an explicit TRADE or NO_TRADE risk decision."""
    settings = get_settings()
    policy = RiskGatePolicy(
        max_candle_age=timedelta(hours=settings.risk_max_candle_age_hours),
        min_quote_volume=settings.risk_min_quote_volume,
        min_liquidity_score=settings.risk_min_liquidity_score,
        max_atr_to_close=settings.risk_max_atr_to_close,
        min_post_cost_reward_risk=settings.risk_min_post_cost_reward_risk,
        setup_expiry=timedelta(hours=settings.risk_setup_expiry_hours),
    )
    result = RiskGateEvaluator(policy).evaluate(inputs)
    repository.persist(result)
    return result.model_dump(mode="python")


@app.get("/api/v1/risk-gates/latest", response_model=dict[str, Any])
def get_latest_risk_decision(
    repository: Annotated[
        RiskDecisionRepository,
        Depends(get_risk_decision_repository),
    ],
    candidate_asset_id: str | None = None,
) -> dict[str, Any]:
    """Return the latest persisted TRADE or NO_TRADE risk decision."""
    result = repository.get_latest(candidate_asset_id=candidate_asset_id)
    if result is None:
        raise HTTPException(status_code=404, detail="No risk decision is available.")
    return result


@app.post("/api/v1/news/rss/poll")
def poll_news_feeds(
    request: NewsPollRequest,
    repository: Annotated[NewsRepository, Depends(get_news_repository)],
) -> dict[str, Any]:
    """Poll configured RSS feeds conservatively and persist canonical articles."""
    explicit_feeds: list[tuple[str, str]] = []
    for item in request.feeds:
        feed_id = item.get("feed_id", "").strip()
        url = item.get("url", "").strip()
        if not feed_id or not url:
            raise HTTPException(
                status_code=422,
                detail="Each feed requires non-empty feed_id and url fields.",
            )
        explicit_feeds.append((feed_id, url))

    if explicit_feeds:
        feeds = explicit_feeds
    else:
        settings = get_settings()
        try:
            feeds = parse_feed_configuration(settings.rss_feeds)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error

    provider = RssNewsProvider()
    try:
        settings = get_settings()
        runs = NewsIngestionService(repository, provider).poll(
            feeds,
            allowed_excerpt_chars=settings.news_excerpt_chars,
        )
        return {
            "runs": [run.model_dump(mode="json") for run in runs],
            "strategy_version": "rss-ingestion-v1",
        }
    finally:
        provider.close()


@app.get("/api/v1/news/articles", response_model=list[NewsArticleResponse])
def get_news_articles(
    repository: Annotated[NewsRepository, Depends(get_news_repository)],
    limit: int = 50,
) -> list[dict[str, Any]]:
    """Return canonical persisted articles with provenance counts."""
    return repository.get_articles(limit=limit)


@app.get("/api/v1/news/health", response_model=NewsHealthResponse)
def get_news_health(
    repository: Annotated[NewsRepository, Depends(get_news_repository)],
) -> dict[str, Any]:
    """Return feed freshness, provider health, and recent polling runs."""
    settings = get_settings()
    return repository.get_health(
        stale_after_seconds=settings.rss_stale_after_minutes * 60,
    )


@app.post("/api/v1/summaries", response_model=GroundedSummaryResponse)
def generate_grounded_summary(
    request: GroundedSummaryRequest,
    service: Annotated[GroundedSummaryService, Depends(get_llm_summary_service)],
) -> dict[str, Any]:
    """Generate and persist a summary grounded in selected article evidence."""
    settings = get_settings()
    if settings.llm_provider != "ollama":
        raise HTTPException(
            status_code=503,
            detail=f"LLM provider {settings.llm_provider!r} is not available.",
        )
    try:
        return service.generate(
            article_ids=request.article_ids,
            deterministic_features=request.deterministic_features,
        )
    except SummaryOutputError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error
    except SummaryInputError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except SummaryProviderError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error


@app.post("/api/v1/briefs/publish", response_model=DailyBrief)
def publish_daily_brief(
    brief: DailyBriefInput,
    repository: Annotated[BriefRepository, Depends(get_brief_repository)],
) -> dict[str, Any]:
    """Publish one immutable daily brief for an asset and UTC as-of date."""
    try:
        brief_id = repository.publish(brief)
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    stored = repository.get_by_id(brief_id)
    if stored is None:
        raise HTTPException(status_code=500, detail="Published brief could not be reread.")
    stored.pop("brief_date", None)
    return stored


@app.get("/api/v1/briefs/latest", response_model=dict[str, Any])
def get_latest_daily_brief(
    repository: Annotated[BriefRepository, Depends(get_brief_repository)],
) -> dict[str, Any]:
    """Return the latest persisted daily brief."""
    result = repository.get_latest()
    if result is None:
        raise HTTPException(status_code=404, detail="No daily brief is available.")
    return result


@app.get("/api/v1/briefs/{brief_date}", response_model=list[dict[str, Any]])
def get_daily_briefs_for_date(
    brief_date: date,
    repository: Annotated[BriefRepository, Depends(get_brief_repository)],
) -> list[dict[str, Any]]:
    """Return immutable briefs published for one UTC calendar date."""
    return repository.get_by_date(brief_date)


@app.post("/api/v1/outlooks/generate", response_model=ScenarioOutlook)
def generate_scenario_outlook(
    inputs: ScenarioOutlookInput,
    repository: Annotated[
        ScenarioOutlookRepository,
        Depends(get_scenario_outlook_repository),
    ],
) -> dict[str, Any]:
    """Generate and persist evidence-gated week, month, and year scenarios."""
    outlook = ScenarioOutlookGenerator().generate(inputs)
    outlook_id = repository.publish(outlook)
    stored = repository.get_by_id(outlook_id)
    if stored is None:
        raise HTTPException(status_code=500, detail="Generated outlook could not be reread.")
    return stored


@app.get("/api/v1/outlooks/latest", response_model=ScenarioOutlook)
def get_latest_scenario_outlook(
    repository: Annotated[
        ScenarioOutlookRepository,
        Depends(get_scenario_outlook_repository),
    ],
    asset_id: str | None = None,
) -> dict[str, Any]:
    """Return the newest persisted scenario outlook, optionally for one asset."""
    try:
        result = repository.get_latest(asset_id=asset_id)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    if result is None:
        raise HTTPException(status_code=404, detail="No scenario outlook is available.")
    return result


@app.post("/api/v1/performance/snapshots", response_model=PerformanceCall)
def capture_performance_snapshot(
    request: PerformanceCaptureRequest,
    brief_repository: Annotated[BriefRepository, Depends(get_brief_repository)],
    repository: Annotated[PerformanceRepository, Depends(get_performance_repository)],
) -> dict[str, Any]:
    """Freeze a persisted brief and its source snapshots before its outcome window ends."""
    brief = brief_repository.get_by_id(request.brief_id)
    if brief is None:
        raise HTTPException(status_code=404, detail="The referenced daily brief is unavailable.")
    try:
        call = repository.capture(brief, request)
    except ValueError as error:
        status_code = 409 if "already has a snapshot" in str(error) else 422
        raise HTTPException(status_code=status_code, detail=str(error)) from error
    return call.model_dump(mode="python")


@app.get("/api/v1/performance/snapshots", response_model=list[PerformanceCall])
def get_performance_snapshots(
    repository: Annotated[PerformanceRepository, Depends(get_performance_repository)],
    asset_id: str | None = None,
    limit: int = 100,
) -> list[PerformanceCall]:
    """Return immutable captured calls with their as-known input and universe snapshots."""
    try:
        return repository.get_calls(asset_id=asset_id, limit=limit)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@app.post("/api/v1/performance/evaluate", response_model=PerformanceReport)
def evaluate_performance(
    repository: Annotated[PerformanceRepository, Depends(get_performance_repository)],
) -> PerformanceReport:
    """Evaluate matured calls from complete candles recorded by the evaluation time."""
    repository.evaluate_pending()
    return repository.get_report()


@app.get("/api/v1/performance/report", response_model=PerformanceReport)
def get_performance_report(
    repository: Annotated[PerformanceRepository, Depends(get_performance_repository)],
) -> PerformanceReport:
    """Return persisted performance outcomes and explicit sample limitations."""
    return repository.get_report()


@app.post("/api/v1/backtests/walk-forward", response_model=WalkForwardReport)
def run_walk_forward_backtest(
    request: WalkForwardRequest,
    repository: Annotated[
        WalkForwardRepository,
        Depends(get_walk_forward_repository),
    ],
) -> WalkForwardReport:
    """Run and persist chronological train/validation/test folds."""
    try:
        return repository.run(request)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@app.get("/api/v1/backtests/walk-forward/latest", response_model=WalkForwardReport)
def get_latest_walk_forward_backtest(
    repository: Annotated[
        WalkForwardRepository,
        Depends(get_walk_forward_repository),
    ],
) -> dict[str, Any]:
    """Return the latest persisted walk-forward report."""
    result = repository.get_latest()
    if result is None:
        raise HTTPException(status_code=404, detail="No walk-forward backtest is available.")
    return result["report_snapshot"]


def _to_utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)
