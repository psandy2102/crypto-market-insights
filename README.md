# Crypto Market Insights

Crypto Market Insights is a local-first research and decision-support application for crypto markets. It combines market data, deterministic technical analysis, relevant news and source-grounded AI explanations to publish a transparent daily **Coin of the Day** brief—or explicitly recommend **No Trade** when quality or risk criteria are not met.

> **Research software only.** The MVP is read-only, does not execute trades, does not manage wallets or custody assets, and does not provide personalized financial, tax or legal advice. Trade levels and risk examples are hypothetical.

## What it does

- Tracks a configurable universe of ten liquid, non-stablecoin crypto assets.
- Uses a versioned, explainable ranking model based on trend, momentum, relative strength, volume, setup quality, liquidity and news/event context.
- Computes technical indicators and conditional trade levels from one explicitly selected venue.
- Connects market moves to timestamped, deduplicated news and fundamental events.
- Produces week, month and year bull/base/bear scenarios with assumptions, invalidation conditions and uncertainty.
- Preserves immutable daily recommendations for chronological, cost-aware historical evaluation.
- Displays source provenance, data freshness, model/strategy versions and provider failures.

## MVP scope

### Included

- Market-cap metadata and asset eligibility
- Venue-specific OHLCV candles and market snapshots
- Deterministic indicators: EMA, RSI, MACD, ATR, VWAP where supported, relative volume, volatility and support/resistance features
- Candidate ranking, risk gates and `NO_TRADE`
- Conditional entry zones, invalidation/stop levels, targets, risk/reward assumptions and expiry
- RSS ingestion with an optional news API adapter
- News normalization, deduplication, classification and source-grounded summaries
- A separate frontend consumes the backend API for overview, charts, news, outlooks and historical performance
- PostgreSQL persistence, scheduled jobs and Docker Compose deployment
- Local LLM support through Ollama

### Explicitly not included

Live trading, exchange trading credentials, order submission, wallet transfers, automated order sizing, guaranteed predictions, high-frequency trading and personalized investment advice.

## Architecture

This repository contains the Python-centric backend. The dashboard is intentionally maintained
in a separate frontend repository and consumes the versioned API:

| Layer | Technology |
|---|---|
| API and jobs | Python, FastAPI, APScheduler |
| Analytics | pandas, NumPy and tested deterministic indicator functions |
| Database | PostgreSQL; TimescaleDB only if later justified |
| Market data | Aggregator metadata plus one selected exchange venue for candles |
| News | Curated RSS feeds plus an optional CryptoPanic adapter |
| Local AI | Ollama behind a provider abstraction |
| Packaging | Docker Compose |
| Testing | Pytest, Vitest/Jest and Playwright |

```mermaid
flowchart LR
  Sources[Market data, venue candles, RSS/API news] --> Ingestion[Ingestion adapters]
  Ingestion --> Database[(PostgreSQL)]
  Database --> Analytics[Features, indicators, ranking and risk gates]
  Analytics --> Context[Evidence context]
  Database --> Context
  Context --> LLM[Local LLM explanation]
  Analytics --> Brief[Daily brief and scenarios]
  LLM --> Brief
  Brief --> Database
  Database --> API[FastAPI]
  API --> Dashboard[Separate frontend repository]
  Database --> Evaluation[Walk-forward evaluation]
```

Core design decisions:

1. Deterministic calculations produce indicators, scores, levels and evaluation metrics before AI is used.
2. Aggregator metadata is kept separate from venue candles; prices are never silently blended across venues.
3. AI receives structured features and retrieved evidence, cannot perform authoritative arithmetic, and must produce schema-validated, source-linked output.
4. Ingestion is idempotent and all relevant timestamps, source references and versions are retained.
5. The system favors abstention over a forced recommendation.

## Local development

### Prerequisites

- Windows development machine with approximately 16 GB RAM
- Docker Desktop with Compose
- Python and Node.js toolchains
- Ollama installed natively for local inference

The repository is a monorepo in the architecture and implementation bootstrap phase. The Python
API foundation is available under `apps/api`, and the Next.js dashboard shell is available under
`apps/web`.
See [Contributing](CONTRIBUTING.md) for setup and validation commands.

The intended local services are:

| Service | Port |
|---|---:|
| FastAPI | `8000` |
| PostgreSQL | `5432` |
| Ollama | `11434` |

Bind services to localhost for personal use. Never expose PostgreSQL or Ollama publicly.

### Start the local stack

From the repository root, copy the example configuration and start PostgreSQL, the API, and the
dashboard:

```powershell
Copy-Item .env.example .env
docker compose up --build -d
```

Change `POSTGRES_PASSWORD` in `.env` before relying on the local setup. The sample value is only
a placeholder. Compose requires the database name, user, and password from this file. Service
ports are bound to localhost: the dashboard is at `http://localhost:3000`, the API health endpoint
is at `http://localhost:8000/health`, and PostgreSQL is at `localhost:5432` (or `POSTGRES_PORT`).
Compose waits for PostgreSQL and the API health checks before starting dependent services.

Useful lifecycle commands (from the repository root):

```powershell
docker compose ps
docker compose logs -f
docker compose down
```

`docker compose down` stops and removes the containers but preserves the PostgreSQL data volume.
To reset the local database and permanently delete its stored data:

```powershell
docker compose down -v
```

### Configuration

Copy `.env.example` to `.env` to configure the local stack. The configuration includes:

```env
APP_ENV=development
APP_TIMEZONE=America/Toronto
POSTGRES_DB=crypto_insights
POSTGRES_USER=crypto_insights
POSTGRES_PASSWORD=change-this-local-password
POSTGRES_PORT=5432
DATABASE_URL=postgresql://postgres:postgres@localhost:5432/crypto_insights
MARKET_METADATA_PROVIDER=coingecko
MARKET_DATA_VENUE=kraken
DEFAULT_QUOTE_CURRENCY=USD
COINGECKO_API_KEY=
CRYPTOPANIC_API_KEY=
LLM_PROVIDER=ollama
OLLAMA_BASE_URL=http://localhost:11434
OLLAMA_MODEL=your-verified-local-model-tag
DAILY_ANALYSIS_TIME=08:00
UNIVERSE_SIZE=10
UNIVERSE_MIN_MARKET_CAP=100000000
UNIVERSE_MIN_QUOTE_VOLUME=10000000
UNIVERSE_MIN_HISTORY_CANDLES=200
UNIVERSE_HISTORY_TIMEFRAME=1d
UNIVERSE_MAX_METADATA_AGE_HOURS=24
UNIVERSE_MAX_HISTORY_AGE_HOURS=26
UNIVERSE_MIN_DATA_QUALITY=90
```

Do not commit secrets. Verify provider availability, regional access, licensing, quotas and attribution requirements before relying on any provider or publishing data.

The initial metadata adapter uses CoinGecko's `/coins/markets` endpoint, which returns assets
ordered by market capitalization. Set `COINGECKO_API_KEY` in `.env` for a Demo API key; it is sent
in the request header and is not included in logs. The adapter retries rate-limited and transient
server/network failures a bounded number of times, then logs and raises a provider error with the
provider, status, attempt count, and failure time. Successful records preserve CoinGecko's
`last_updated` timestamp separately from the local retrieval time.

CoinGecko's public API rate limits, endpoint availability, plan entitlements, and data-use terms
can change. Check the [API documentation](https://docs.coingecko.com/reference/coins-markets),
[current pricing](https://www.coingecko.com/en/api/pricing), and
[data-use and attribution guidance](https://support.coingecko.com/articles/4315804955-can-i-use-coingecko-data-and-screenshots-for-my-website-book-etc)
before deployment. When publishing CoinGecko data, name CoinGecko as the data source and follow
its branding guidance and any applicable plan terms. API key availability does not grant additional
data-use rights.

### Venue OHLCV and ticker data

The initial venue adapter uses Kraken's public spot `AssetPairs`, `OHLC`, and `Ticker` endpoints.
Configure `MARKET_DATA_VENUE=kraken` and `DEFAULT_QUOTE_CURRENCY` in `.env`; no exchange
credentials are used. The adapter resolves the requested base/quote symbols against Kraken's
current pair list and fails on unavailable, inactive, or ambiguous mappings rather than guessing.
Supported intervals are `1m`, `5m`, `15m`, `30m`, `1h`, `4h`, `1d`, `1w`, and `15d`.

OHLC prices and volumes remain `Decimal` values, candle timestamps are UTC, and each record carries
the venue and resolved pair. The candle's `close_time` is the exclusive end of its interval;
Kraken always includes its current uncommitted candle, which is marked `is_complete=false`.
Kraken limits OHLC history to its most recent 720 entries. Ticker snapshots and candles both come
from Kraken; CoinGecko metadata is kept in a separate contract and is never substituted for
venue prices. Kraken's ticker response does not provide a last-trade timestamp, so the snapshot's
source timestamp is the local UTC retrieval time.

See the [Kraken OHLC](https://docs.kraken.com/api-reference/market-data/get-ohlc-data),
[AssetPairs](https://docs.kraken.com/api-reference/market-data/get-tradable-asset-pairs), and
[Ticker](https://docs.kraken.com/api-reference/market-data/get-ticker-information) API references.
Confirm product availability, pair support, and current terms for the intended region before use.

### Candle ingestion and data health

The API migrates its PostgreSQL candle-ingestion tables on container startup. Request candles for
one pair and interval through the selected venue with:

```powershell
Invoke-RestMethod -Method Post -Uri http://localhost:8000/api/v1/candles/ingest `
  -ContentType "application/json" `
  -Body '{"base_symbol":"BTC","quote_symbol":"USD","interval":"1h"}'
```

Ingestion validates candle identity, OHLCV invariants, duplicate keys, gaps, stale completed
candles, and configurable-by-code price outlier thresholds before persistence. Exact duplicate
rows in a response are collapsed with a warning; conflicting duplicates and invalid/stale batches
are rejected with diagnostics. Persistence uses the unique `(venue, venue_pair, interval,
open_time)` key with PostgreSQL `ON CONFLICT DO UPDATE`, so repeating ingestion updates existing
candles instead of creating duplicates. Run records and provider health retain failures and
timestamps for diagnosis.

Inspect provider status, latest completed candle freshness, and recent failed runs at
`http://localhost:8000/api/v1/data-health`. This endpoint reports database-backed ingestion
health; `/health` remains the API process liveness endpoint.

### Deterministic technical indicators

The `crypto_market_insights.indicators.calculate_indicators` library computes EMA 20/50/200,
Wilder RSI 14, MACD 12/26/9, Wilder ATR 14, relative volume (latest volume divided by the prior
20-candle average), 20-return realized volatility, confirmed swing levels, classic pivot levels,
and optional session VWAP. Values are `Decimal`s. An unavailable value includes a status and its
required and available candle counts, so warm-up limits are explicit rather than filled with
estimates. EMA uses an initial-period SMA seed; RSI and ATR use Wilder smoothing. RSI is 50 for a
flat series, 100 when average loss is zero, and 0 when average gain is zero. Relative volume
requires 21 candles and excludes the latest candle from its 20-candle baseline; a zero-volume
baseline is reported separately.

Each calculation requires one venue, pair, and supported timeframe. The exclusive `close_time`
must be at or before the evaluation time, and `is_complete` must also be true; current or
future-closing candles are excluded and counted in the result. The snapshot's `as_of` is the
latest included candle's close time. Period-based indicators operate on the available completed
candle sequence; realized volatility is the non-annualized square root of the sum of squared
close-to-close log returns over the latest 20 returns. Swing levels use the latest confirmed
two-bars-on-each-side high/low within 20 candles, while classic pivots use the latest completed
candle's OHLC.

VWAP is only produced for intraday timeframes when the caller explicitly marks volume as reliable
and provides every candle from the UTC session start through the latest completed candle without
gaps. Otherwise it reports why it is unavailable. The library does not expose an indicator API
route yet; it is intended for deterministic backend use and independent unit testing.

### Point-in-time universe and rankings

The universe selector (`crypto_market_insights.universe.select_universe`) evaluates one
provider/venue observation per asset at an explicit UTC timestamp. It applies the configured
market-cap, quote-volume, history-length, data-quality, metadata-age and history-age limits; it
requires an explicitly resolved venue pair and the configured history timeframe (daily candles
by default); and it excludes known stablecoins, wrapped assets, leveraged symbols and duplicate
economic exposures. Exclusion lists and canonical-asset overrides
are policy inputs, not inferred symbol substitutions; metadata enrichment can also explicitly tag
stablecoin, wrapped, bridged, leveraged and synthetic asset types. Eligible assets are ordered by
market cap, provider rank and provider asset ID; unsupported assets are never replaced with a
different pair.
Threshold defaults are initial configurable screening hypotheses, not investment advice.

The initial rank formula uses normalized 0–100 inputs:

`0.25 trend + 0.20 momentum/relative strength + 0.15 volume + 0.20 setup + 0.10 liquidity + 0.10 news`

`UniverseService.evaluate` selects, ranks and persists one supplied point-in-time observation set.
`RankingStrategy` returns the six component scores, weighted total, rank, strategy version, and
hard-gate failures. Gated assets retain their component evidence but are not ranked; missing
evidence or all-gated candidates produce an explicit `no_trade` result. Each evaluated candidate
and selected membership is stored with effective timestamps, provenance, exclusion reasons,
component scores, and strategy versions. The latest stored snapshot is readable at
`/api/v1/universe/latest` (optionally filtered by `?venue=kraken`). Membership changes are
effective-dated; refreshes must be persisted in increasing timestamp order.

### RSS news ingestion

Configure feeds as semicolon-separated `feed-id=https://...` entries in `RSS_FEEDS`. Feed polls
use bounded retries and persist article title, publisher, language, published/retrieved timestamps,
canonical URL, permitted excerpt, and source-feed provenance. URLs are normalized by removing
tracking parameters and fragments; repeated canonical URLs and matching publisher/title fingerprints
resolve to one canonical article and retain each source alias. Excerpts are limited to
`NEWS_EXCERPT_CHARS` characters rather than storing or republishing full articles.

Use `POST /api/v1/news/rss/poll` to poll configured feeds, or send an explicit `feeds` array
of `{ "feed_id": "...", "url": "..." }` objects. Inspect canonical articles at
`GET /api/v1/news/articles` and provider/feed health at `GET /api/v1/news/health`. Failed runs,
HTTP/network/XML validation failures, latest attempts, and stale feed state are visible.

### Source-grounded LLM summaries

Install and start Ollama locally, pull a model suited to the available hardware, and set
`OLLAMA_MODEL` to its exact local tag. The API calls Ollama's chat endpoint using a versioned
JSON-schema prompt and bounded generation settings. In Docker Compose, `OLLAMA_BASE_URL` defaults
to `http://host.docker.internal:11434`; override it when Ollama runs elsewhere.

Generate a summary from persisted article IDs and caller-supplied deterministic features:

```powershell
Invoke-RestMethod -Method Post -Uri http://localhost:8000/api/v1/summaries `
  -ContentType "application/json" `
  -Body '{"article_ids":["<persisted-article-uuid>"],"deterministic_features":{"rsi_14":52.4,"trend":"neutral"}}'
```

Each factual claim must cite supplied article IDs. The API rejects invalid output schemas,
unknown article references, generated URLs, and numbers absent from the cited article text or
deterministic features. Article fields are passed as untrusted evidence, not instructions.
Validated results retain model identity, prompt version, generation parameters, selected evidence,
and deterministic features in PostgreSQL. This is an explanation aid, not an authoritative
calculation or a trading recommendation.

### Daily briefs and conditional trade setups

The API can publish one immutable Coin of the Day or No Trade brief per asset and UTC calendar
date. `POST /api/v1/briefs/publish` accepts a versioned brief with venue, market pair, `as_of`,
directional bias, thesis, assumptions, input snapshot, optional universe/risk references, optional
model/prompt references, and an optional conditional trade setup. `GET /api/v1/briefs/latest`
returns the newest publication; `GET /api/v1/briefs/{date}` returns all briefs for a UTC date.

A setup contains a positive entry zone, explicit trigger conditions, stop/invalidation price and
reason, target levels, fee/slippage assumptions, gross and post-cost reward/risk estimates, and
expiry. Entry is conditional: it is not an unconditional buy instruction. The generator suppresses
plans after stale data, material moves, key-level breaks, important news, unresolved severe events,
or insufficient evidence and returns an explicit `NO_TRADE` brief without a setup.

Brief persistence is append-only. Republishing the same asset on the same UTC date is rejected;
new days or recalculation states create new snapshots rather than overwriting publication history.

### Multi-horizon scenario outlooks

`POST /api/v1/outlooks/generate` accepts an asset's current price, per-day standard deviation of
daily log returns (not annualized), optional local and BTC directional scores from -1 to 1, and
separately sourced evidence for `1w`, `1m`, and `1y`. Each horizon requires at least two fresh
evidence records with distinct source references and kinds, a horizon-specific evidence type,
an invalidation condition, and an uncertainty description. Weekly evidence uses technical,
volatility, event, or broad-market drivers; monthly evidence uses trend, catalyst, supply, event,
or broad-market drivers; yearly evidence uses adoption, supply, macro, or broad-market drivers.
Evidence and market-data freshness limits are 3, 14, and 90 days respectively.

The generator scales daily log-return volatility by the square root of the horizon's 7, 30, or
365 days. Directional scores shift the band center using declining local-trend weights and
increasing broad-market weights; BTC volatility is not added to asset volatility. Bull, base, and
bear outcomes are price and return ranges built from fixed volatility bands, not probabilities,
guaranteed forecasts, or single-price targets. Price bounds are rounded outward to approximately
three significant digits. Unsupported horizons are still persisted with `INSUFFICIENT_EVIDENCE`,
reasons, qualifying evidence, and no fabricated ranges.

The request's evidence and directional scores are supplied by the caller; this endpoint does not
infer missing catalysts or scores. `GET /api/v1/outlooks/latest` returns the latest generated
outlook, optionally filtered with `asset_id`. The `/outlook` page displays the latest persisted
result with each horizon's evidence, BTC context, assumptions, invalidation, uncertainty, and
explicit insufficient-evidence state.

### Historical performance ledger

`POST /api/v1/performance/snapshots` captures a persisted daily brief before its holding window
ends. The ledger reads the brief, its deterministic input snapshot, and the exact referenced
universe run (rankings and membership) from storage, then stores immutable copies with the chosen
bar interval, holding period, execution delay, and per-side fee, spread, and slippage assumptions.
Snapshots cannot be backfilled after their configured outcome window. The same brief and cost
policy cannot be captured twice; a different explicit policy creates a separate call.

For example, capture a brief with an explicit one-hour bar, 24-hour holding period, five-minute
execution delay, and per-side cost assumptions:

```powershell
Invoke-RestMethod -Method Post -Uri http://localhost:8000/api/v1/performance/snapshots `
  -ContentType "application/json" `
  -Body '{"brief_id":"<persisted-brief-uuid>","interval":"1h","holding_period_hours":24,"execution_delay_minutes":5,"fee_bps":"10","spread_bps":"5","slippage_bps":"8"}'
```

`GET /api/v1/performance/snapshots?asset_id=...` returns the immutable stored input, brief, and
universe snapshots for audit.

Supported intervals are `1h`, `4h`, and `1d`; holding periods are 1 hour through 1 year. Forward
fills use the first complete candle open at or after the configured delay, and exits use the first
complete candle close at or beyond the holding period. Calls with a `NO_TRADE` decision have zero
strategy exposure and still count toward abstention; the baseline is long buy-and-hold from the
same simulated fill. Fees, spread, and slippage are charged on both sides. Since brief setup trigger
text is not machine-executable, this is a delayed directional-bar simulation, not a reconstruction
of conditional entry-zone triggers.

`POST /api/v1/performance/evaluate` evaluates matured snapshots against candles that are complete
and recorded by the evaluation time. Gapped or incomplete outcomes are excluded from return
metrics and retained as `INSUFFICIENT_DATA`; open horizons remain pending. `GET /api/v1/performance/report`
returns expectancy after costs, buy-and-hold comparison, favourable and
adverse excursions, close-to-close drawdown, outcome coverage, abstention, and the 100 latest
per-call outcomes. Aggregate metrics include the full captured call history.
The performance page shows the number of completed outcomes and warns that expectancy is
insufficiently sampled until at least 30 directional trade outcomes are available. Estimates are
historical simulations, not guarantees or investment advice.

### Walk-forward backtesting

`POST /api/v1/backtests/walk-forward` runs expanding chronological folds over captured calls and
their append-only completed outcome snapshots. The default windows are 180 training days, 60
validation days, 60 untouched test days, and a 60-day step. A fold reports each date window
separately and purges calls whose realized exit falls beyond that window. Only completed outcomes
recorded by `report_as_of` are eligible. Threshold candidates are selected on validation outcomes
only; the resulting setting is then reported on the disjoint test period.

The test report compares the thresholded daily-brief decisions against BTC buy-and-hold, an
equal-weight buy-and-hold of every asset selected in the captured point-in-time universe, and a
20/50 simple-moving-average trend baseline. All use the recorded call's delayed fill and round-trip
fee, spread, and slippage assumptions; benchmark coverage is reported separately. The trend
baseline uses only complete bars retrieved no later than the call's signal time. Test outcomes use
the persisted forward-evaluation candle snapshots. Cost sensitivity re-computes strategy test
returns at 1x, 2x, and 3x the recorded costs.
Universe survivorship is limited by the captured point-in-time candidate snapshot; assets not
represented by that source universe cannot be tested. The equal-weight baseline is omitted unless
every selected asset has an identifiable market and complete outcome bars.

Empirical directional accuracy is grouped by the point-in-time universe ranking score. Ranking
scores are not predicted probabilities, so the report explicitly does not claim probability
calibration. Reports include test coverage, No Trade frequency, calibration buckets, fold-level
thresholds, benchmark coverage, and small-sample limitations; at least 30 out-of-sample trades are
required before the report considers the test sample minimally informative.
`GET /api/v1/backtests/walk-forward/latest` returns the last append-only run. The Performance page
can start a new backtest and displays test results and the train/validation/test boundaries.

### Dashboard data and candle chart

The overview reads the latest brief, matching universe score breakdown, stored candles, candle
provider health, recent failed ingestion runs, and RSS feed health. It shows values from persisted
API responses only; missing brief, candle, freshness, score, or provider data remain visibly
unavailable. The candle chart uses `GET /api/v1/candles?venue=...&venue_pair=...&interval=...`
and overlays published setup entry, invalidation, and target levels without recalculating prices.

### Risk gates and No Trade

The `crypto_market_insights.risk_gates.RiskGateEvaluator` returns a first-class `TRADE` or
`NO_TRADE` outcome with machine-readable and human-readable blocking reasons. It rejects stale,
missing, or future-completed candles; unresolved/unsupported venue pair mappings; insufficient
quote volume or liquidity; abnormal ATR-to-close volatility; missing or post-cost reward/risk
below the configured minimum; unresolved severe events; misaligned timeframes; undefined
invalidation; and invalid setup expiry. Each gate is independent and positive sentiment never
vetoes or overrides a severe-event gate.

The API provides `POST /api/v1/risk-gates/evaluate` for a structured risk decision and
`GET /api/v1/risk-gates/latest` for the latest persisted decision. Persisted tables retain the
strategy version, outcome, expiry, post-cost reward/risk, and every reason code/message. Trade
decisions and No Trade are both dashboard contract outcomes; missing or failed API data must
remain an unavailable result rather than a synthesized trade.

## Planned repository structure

```text
apps/api/                   # Python/FastAPI application
  src/                      # API package source
  tests/                    # API tests
  pyproject.toml            # API dependencies and tooling
apps/web/                   # Next.js frontend
  package.json              # Frontend dependencies and scripts
  app/                      # Dashboard routes and shared styles
  lib/                      # Typed API boundary and UI helpers
migrations/                 # Shared database migrations
infrastructure/
docs/
docker-compose.yml
.env.example
README.md
```

## Delivery roadmap

1. **Data validation:** confirm venue, quote currency, symbol mappings, candle quality, provider terms and coverage.
2. **Market foundation:** implement universe selection, adapters, candle storage, scheduling and health reporting.
3. **Deterministic engine:** add indicators, regime features, ranking, risk gates, levels and `No Trade`.
4. **News intelligence:** add RSS/API ingestion, deduplication, tagging and grounded summaries.
5. **API integration:** expose overview, charts, daily brief, trade setup, news and multi-horizon outlook data for the separate frontend.
6. **Evaluation:** freeze recommendations before outcomes, paper-track them and run walk-forward, out-of-sample comparisons against simple baselines.

## Reliability and evaluation principles

- Use UTC timestamps, point-in-time universe membership and immutable daily briefs.
- Avoid look-ahead bias, survivorship bias, leakage and tuning on the reported test period.
- Include fees, spread, slippage and delayed fills in evaluation.
- Show stale data and provider errors instead of silently serving old results.
- Treat news and article content as untrusted input.
- Return `INSUFFICIENT_EVIDENCE` for unsupported scenarios.
- Measure forward returns, drawdown, expectancy after costs, adverse/favourable excursion, coverage, abstention and scenario calibration.

## Documentation

- [Business requirements](docs/business/Crypto_Market_Insights_Business_Requirements.md)
- [Architecture and technical design](docs/architechture/Crypto_Market_Insights_Architecture_Design.md)

The detailed documents define functional requirements, data sources, API routes, data model, testing strategy, risks and open MVP decisions. Provider terms and limits must be rechecked before implementation or public release.
