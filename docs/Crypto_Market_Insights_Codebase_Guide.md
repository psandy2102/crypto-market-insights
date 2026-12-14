# Crypto Market Insights: Codebase Guide

This guide gathers the code walkthrough into one place. It follows data through the system, explains the role of the main files, and highlights important limits when interpreting a displayed result.

> **Core idea:** the Python API owns data ingestion, analysis, risk decisions, and persistence. The Next.js dashboard requests saved API results and displays them. This is research software; it does not execute trades.

## Contents

1. [Project map](#1-project-map)
2. [Daily brief request path](#2-daily-brief-request-path)
3. [Market data to risk decision](#3-market-data-to-risk-decision)
4. [News and AI summaries](#4-news-and-ai-summaries)
5. [Dashboard API client and UI](#5-dashboard-api-client-and-ui)
6. [Performance and walk-forward backtesting](#6-performance-and-walk-forward-backtesting)
7. [Settings, database migrations, and local setup](#7-settings-database-migrations-and-local-setup)
8. [Glossary and suggested reading order](#8-glossary-and-suggested-reading-order)

## 1. Project map

| Area | Location | Responsibility |
|---|---|---|
| API and analytics | `apps/api/src/crypto_market_insights/` | FastAPI routes, provider adapters, deterministic calculations, risk checks, reports, and repositories. |
| Dashboard | `apps/web/app/`, `apps/web/lib/` | Next.js pages and components, plus typed HTTP calls to the API. |
| Database changes | `apps/api/migrations/versions/` | Ordered Alembic scripts that create and evolve PostgreSQL tables. |
| Configuration | `.env.example`, `config.py`, `docker-compose.yml` | Database, provider, risk, news, and local service settings. |
| Tests | `apps/api/tests/` and frontend test files | Focused checks for backend modules and UI behavior. |

The major responsibilities are intentionally separate:

- Provider adapters fetch information; validators check whether it is usable.
- Analysis functions calculate indicators and rankings deterministically.
- Risk gates return explicit approvals or blocking reasons.
- Repositories persist snapshots; API routes expose them.
- The optional LLM writes evidence-grounded explanations; it does not perform authoritative market arithmetic.
- The dashboard presents API responses rather than generating recommendations.

The system favors explicit `NO_TRADE`, `INSUFFICIENT_EVIDENCE`, and unavailable results over fabricating a recommendation when data is missing.

```mermaid
flowchart LR
    Sources[Market data, venue candles, RSS feeds] --> Ingestion[Ingestion adapters]
    Ingestion --> DB[(PostgreSQL)]
    DB --> Analysis[Indicators, ranking, risk gates]
    DB --> Evidence[Retrieved news and saved snapshots]
    Analysis --> Brief[Prepared daily brief and scenarios]
    Evidence --> LLM[Optional local Ollama explanation]
    LLM --> Brief
    Brief --> DB
    DB --> API[FastAPI]
    API --> Web[Next.js dashboard]
    DB --> Evaluation[Performance and walk-forward evaluation]
```

## 2. Daily brief request path

Opening the home page mounts the dashboard. The browser asks for the latest persisted brief and related health, news, universe, and candle data. The browser does not create the brief.

```mermaid
sequenceDiagram
    participant Page as page.tsx
    participant UI as dashboard.tsx
    participant Client as lib/api.ts
    participant API as FastAPI main.py
    participant Repo as BriefRepository
    participant DB as PostgreSQL
    Page->>UI: Render Dashboard
    UI->>Client: getLatestBrief()
    Client->>API: GET /api/v1/briefs/latest
    API->>Repo: get_latest()
    Repo->>DB: Select, newest as_of then published_at
    DB-->>Repo: Latest stored row (or none)
    Repo-->>API: Normalized record
    API-->>Client: JSON (or 404)
    Client-->>UI: DailyBrief / error
    UI-->>Page: Render values and empty/error states
```

Relevant files:

- [`apps/web/app/page.tsx`](../apps/web/app/page.tsx) renders the dashboard component.
- [`apps/web/app/dashboard.tsx`](../apps/web/app/dashboard.tsx) loads the brief and related resources, stores response state, and renders the overview.
- [`apps/web/lib/api.ts`](../apps/web/lib/api.ts) defines response types and HTTP calls.
- [`apps/api/src/crypto_market_insights/main.py`](../apps/api/src/crypto_market_insights/main.py) defines FastAPI routes, including `GET /api/v1/briefs/latest`.
- [`apps/api/src/crypto_market_insights/brief_storage.py`](../apps/api/src/crypto_market_insights/brief_storage.py) reads and writes saved briefs.
- [`apps/api/src/crypto_market_insights/daily_briefs.py`](../apps/api/src/crypto_market_insights/daily_briefs.py) defines and validates the brief schema and preparation rules.

The dashboard uses `Promise.allSettled()` so that one failed request does not discard the other successful responses. If there is no saved brief, the API returns 404 and the UI shows an unavailable state.

### Brief validation and publication

Pydantic models in `daily_briefs.py` validate brief inputs:

- A `COIN_OF_THE_DAY` brief must include a setup.
- A `NO_TRADE` brief must not include a setup.
- Timestamps must include a timezone and are normalized to UTC.
- A setup expiry must be after its signal time.

`DailyBriefGenerator` can suppress a setup for stale data, a material market move, a broken key level, important news, or an unresolved severe event. If no setup can be supplied, the outcome becomes `NO_TRADE`, commonly with an insufficient-evidence reason.

The `POST /api/v1/briefs/publish` endpoint saves a prepared brief. It does **not** run ingestion, ranking, risk checks, and brief preparation as one end-to-end operation.

## 3. Market data to risk decision

The backend has building blocks for the data-to-decision path. The steps are exposed through separate APIs and services rather than one automatic operation.

```mermaid
flowchart LR
    Kraken[Kraken OHLCV] --> Ingest[CandleIngestionService]
    Ingest --> Check[Identity, duplicates, freshness, quality]
    Check --> Store[(CandleRepository / PostgreSQL)]
    Store --> Indicators[Closed-candle indicators]
    Indicators --> Selection[Universe eligibility]
    Selection --> Ranking[Weighted candidate ranking]
    Ranking --> Gates[Independent risk gates]
    Gates --> Decision[TRADE or NO_TRADE with reasons]
    Decision --> Prepare[Prepared daily brief]
```

### Candle ingestion

The `POST /api/v1/candles/ingest` route in `main.py` creates the configured venue provider and calls `CandleIngestionService` in [`candle_ingestion.py`](../apps/api/src/crypto_market_insights/candle_ingestion.py).

The service records an ingestion run, fetches candles from the provider, validates the batch, then stores valid candles and diagnostics. If ingestion fails, it records the failure and re-raises the error. Validation checks that venue, pair symbols, and interval match the request, and detects issues such as duplicates, gaps, stale data, and unusual price movements.

The initial exchange adapter is in [`kraken.py`](../apps/api/src/crypto_market_insights/kraken.py). Candle records retain their venue and resolved pair; prices from different venues are not silently combined. The database access is in [`candle_storage.py`](../apps/api/src/crypto_market_insights/candle_storage.py).

### Deterministic indicators

[`indicators.py`](../apps/api/src/crypto_market_insights/indicators.py) calculates indicators from complete candles whose close time is no later than the evaluation time. It includes EMA, RSI, MACD, ATR, relative volume, realized volatility, support/resistance, classic pivots, and conditional VWAP.

Some indicators need a minimum amount of history. If the required data is missing, the value is unavailable; the function does not guess. VWAP additionally requires a volume-reliability assertion and a gap-free UTC intraday session.

### Universe selection and ranking

[`universe.py`](../apps/api/src/crypto_market_insights/universe.py) first applies eligibility rules to potential assets. Policies consider market capitalization, quote volume, history length, data freshness, and quality. It records a point-in-time universe so later evaluation can refer to what was known at signal time.

Selected candidates are ranked with six weighted components:

| Component | Weight |
|---|---:|
| Trend alignment | 25% |
| Momentum and relative strength | 20% |
| Volume confirmation | 15% |
| Setup quality | 20% |
| Liquidity quality | 10% |
| News context | 10% |

The weights total 100%. A score is a ranking measure, **not** a probability that price will rise. Hard-gate failures can prevent a candidate from receiving an active rank.

`UniverseService.evaluate()` combines selection, ranking, and persistence. [`universe_storage.py`](../apps/api/src/crypto_market_insights/universe_storage.py) stores the run, candidates, and ranking results.

### Risk gates

[`risk_gates.py`](../apps/api/src/crypto_market_insights/risk_gates.py) applies independent deterministic vetoes. Reasons include:

- No completed candle, stale/future candle, or too little history.
- Unresolved or unsupported venue-pair mapping.
- Quote volume or liquidity below the configured minimum.
- Missing volatility inputs or ATR too high relative to price.
- Missing reward/risk inputs or post-cost reward/risk below policy.
- An unresolved severe event, conflicting timeframes, missing invalidation, or invalid expiry.

The evaluator returns `TRADE` only when no blocking reasons remain. Otherwise it returns `NO_TRADE` plus machine-readable codes and human-readable explanations. Positive sentiment cannot override a severe-event gate. [`risk_storage.py`](../apps/api/src/crypto_market_insights/risk_storage.py) persists decisions.

## 4. News and AI summaries

News ingestion is separate from candle ingestion and summary generation is a separate API action from brief publication.

```mermaid
flowchart LR
    Feed[RSS / Atom feeds] --> Parser[Parse and normalize]
    Parser --> Dedup[Canonical URL and title fingerprint]
    Dedup --> NewsDB[(Articles and source records)]
    NewsDB --> Selected[Selected article IDs plus deterministic features]
    Selected --> Ollama[Local Ollama]
    Ollama --> Validate[Schema and grounding checks]
    Validate --> SummaryDB[(Saved summary with provenance)]
```

### Feed polling and deduplication

`POST /api/v1/news/rss/poll` in `main.py` uses feeds supplied in the request or configured feeds. [`news.py`](../apps/api/src/crypto_market_insights/news.py) parses RSS and Atom XML, bounds excerpt length, and preserves publication and retrieval times. Transient transport errors, HTTP 429 responses, and server errors receive bounded retries.

Before storage, URLs are normalized and common tracking parameters are removed. A title fingerprint is generated from normalized publisher and title. [`news_storage.py`](../apps/api/src/crypto_market_insights/news_storage.py) deduplicates by canonical URL or fingerprint. It stores one canonical article, increments its source count for duplicates, and keeps separate provenance records for each feed and URL. Poll results and health are saved too.

The dashboard can read stored articles through `GET /api/v1/news/articles` and feed status through `GET /api/v1/news/health`.

### Grounded summary generation

`POST /api/v1/summaries` accepts article IDs and deterministic features. [`llm_summaries.py`](../apps/api/src/crypto_market_insights/llm_summaries.py) checks that IDs exist, limits the article count and context size, and sends bounded article fields and features to the configured local Ollama model.

The generated response must conform to a Pydantic schema containing a summary, claims, uncertainty, and unknowns. Validation also checks that:

- Each factual claim references supplied article IDs.
- No claim cites an article that was not supplied.
- Output does not add URLs.
- Numbers in output appear in the supplied evidence or deterministic features.

Only validated results are saved by [`llm_storage.py`](../apps/api/src/crypto_market_insights/llm_storage.py), together with model identity, prompt version, generation settings, evidence IDs, and features.

These checks improve traceability but do not guarantee that every generated sentence correctly interprets its sources. The LLM is not responsible for deterministic arithmetic or risk approval.

## 5. Dashboard API client and UI

The dashboard is a read-only display layer. It fetches persisted API data and formats it; it does not generate market rankings or trade recommendations.

### API boundary

[`apps/web/lib/api.ts`](../apps/web/lib/api.ts) defines TypeScript types such as `DailyBrief`, `Candle`, and `UniverseResponse`, plus methods such as `getLatestBrief()`, `getDataHealth()`, and `getCandles()`. It uses `fetch()`, checks HTTP status, and parses JSON. The base URL defaults to `http://localhost:8000`, or can be set with `NEXT_PUBLIC_API_BASE_URL`.

These TypeScript types document expected JSON but do not validate responses at runtime.

### Dashboard state and refresh

[`apps/web/app/dashboard.tsx`](../apps/web/app/dashboard.tsx) stores API results and per-request errors in React state. On first render, `useEffect()` calls `refresh()`. It fetches health, the latest brief, data health, news health, and articles in parallel with `Promise.allSettled()`.

When a brief is available, the page requests matching universe and candle data using the brief's venue, pair, and interval. It shows successful sections even if another request fails, and displays unavailable states rather than substituting sample values.

### Chart and derived display values

`PriceChart` draws a candlestick chart directly as SVG from stored candles: high/low wicks, open/close bodies, volume bars, axis labels, and a readout for the selected candle. If a brief includes a setup, entry, invalidation, and target levels are overlaid when they fit the chart's visible price range.

The UI formats prices and timestamps, matches the brief to a ranking, reads indicators from the brief's `input_snapshot`, and calculates a freshness label from the saved candle timestamp and browser clock. Those are display helpers; the dashboard does not recompute the backend's indicators or ranking.

The overview shows the brief, market status, chart, setup, score breakdown, news and provider health, selected universe, and data-ingestion failures. Navigation entries are in [`apps/web/lib/navigation.ts`](../apps/web/lib/navigation.ts). Other route pages share the same typed API boundary.

## 6. Performance and walk-forward backtesting

These modules answer two separate questions:

- **Performance evaluation:** How did each saved brief's direction perform over a chosen simulated holding period?
- **Walk-forward backtesting:** How would score-threshold selection behave across chronological train, validation, and later test periods?

```mermaid
flowchart LR
    Brief[Published brief] --> Capture[Freeze brief, inputs, universe, costs]
    Capture --> Wait[Wait until outcome window matures]
    Wait --> Bars[Complete recorded candles]
    Bars --> Evaluate[Returns, costs, excursions, drawdown]
    Evaluate --> Report[Aggregate performance report]
    Report --> WF[Chronological walk-forward test]
    WF --> Validation[Choose threshold on validation only]
    Validation --> Test[Report separate test window]
```

### Capture before the outcome window ends

`POST /api/v1/performance/snapshots` takes a brief ID, bar interval, holding period, execution delay, and fee/spread/slippage assumptions. The route in `main.py` loads the stored brief; [`PerformanceRepository`](../apps/api/src/crypto_market_insights/performance_storage.py) captures an immutable call.

[`build_performance_call()`](../apps/api/src/crypto_market_insights/performance.py) ensures the brief was published and as-of by capture time and that the configured outcome window has not ended. It stores copies of the brief, input snapshot, and referenced point-in-time universe. The same brief and identical cost policy cannot be captured twice.

### Evaluate using later candles

`POST /api/v1/performance/evaluate` evaluates matured calls. For each call, [`evaluate_call()`](../apps/api/src/crypto_market_insights/performance.py) uses:

- Entry: first complete candle open at or after the configured execution delay.
- Exit: first complete candle close at or beyond the configured holding period.

It calculates direction-aware gross and net returns, a long buy-and-hold baseline using the same fill and horizon, maximum favourable/adverse excursions, and drawdown. Costs are charged for both entry and exit. Candles must be complete and recorded by evaluation time. Open windows remain pending; missing or gapped coverage is marked `INSUFFICIENT_DATA` instead of being counted as a reliable return. The candles used are snapshotted for audit.

The report includes expectancy after costs, baseline comparison, coverage, abstentions, and recent outcomes. It flags the sample as insufficient until at least 30 completed directional trade outcomes exist. The dashboard page is [`apps/web/app/performance.tsx`](../apps/web/app/performance.tsx).

### Walk-forward test

[`backtesting.py`](../apps/api/src/crypto_market_insights/backtesting.py) builds chronological expanding folds. Defaults are 180 training days, 60 validation days, 60 test days, and a 60-day step. A call whose realized exit extends past a period boundary is excluded from that period.

For each fold, eligible score thresholds are compared on validation outcomes only. The chosen threshold is then applied to the separate later test period. The test report compares thresholded brief decisions with BTC buy-and-hold, an equal-weight selected-universe baseline, and a simple moving-average trend baseline where the data permits. Cost sensitivity recomputes test outcomes at one, two, and three times the recorded costs.

Important limitations:

- Ranking scores are not predicted probabilities.
- The simulation uses delayed bar opens/closes; it does not reconstruct conditional setup triggers.
- Historical candles may have been ingested after the original signal time.
- Survivorship is bounded by the point-in-time universe snapshot; assets absent from it cannot be tested.
- Missing benchmark bars reduce benchmark coverage.
- At least 30 out-of-sample directional trades are required before the test sample is considered minimally informative.

## 7. Settings, database migrations, and local setup

### Environment-backed configuration

[`config.py`](../apps/api/src/crypto_market_insights/config.py) defines settings for database URL, metadata provider, venue, quote currency, risk thresholds, RSS, and Ollama. Environment names map naturally to fields: for example, `MARKET_DATA_VENUE` maps to `market_data_venue`. `get_settings()` caches one settings instance for the API process. Pydantic validates several values, such as Ollama temperature and universe limits.

Use [`.env.example`](../.env.example) as a template. Copy it to `.env`, set a local database password, and do not commit credentials. Provider access and terms may have separate limits.

### FastAPI dependencies and repositories

[`dependencies.py`](../apps/api/src/crypto_market_insights/dependencies.py) wires routes to repositories and services. It creates configured database engines and caches the instances. Routes handle request/response behavior; repositories contain SQL and persistence logic.

### Database migrations

The numbered Alembic files in `apps/api/migrations/versions/` evolve the schema in order:

1. Candle ingestion
2. Universe rankings
3. Risk gates and No Trade
4. News ingestion
5. LLM summaries
6. Daily briefs
7. Scenario outlooks
8. Performance ledger
9. Walk-forward backtests

[`migrations/env.py`](../apps/api/migrations/env.py) reads `DATABASE_URL` and applies these migrations to PostgreSQL.

### Docker Compose services

[`docker-compose.yml`](../docker-compose.yml) defines three local services:

| Service | Purpose | Default port |
|---|---|---:|
| `db` | PostgreSQL with a persistent data volume | 5432 |
| `api` | FastAPI; applies migrations before Uvicorn startup | 8000 |
| `web` | Next.js dashboard | 3000 |

The ports are bound to localhost. The API container connects to the database using Compose's service name `db`; the browser-facing frontend uses `http://localhost:8000`.

From the repository root, the documented startup is:

```powershell
Copy-Item .env.example .env
docker compose up --build -d
```

Then open `http://localhost:3000` for the dashboard or `http://localhost:8000/health` for the API health endpoint. Compose health checks wait for PostgreSQL and the API before starting dependent services.

### Automation note

Settings and documentation mention daily analysis and polling intervals. However, the API source inspected in this walkthrough did not contain a scheduler implementation or an APScheduler dependency. Candle ingestion and RSS polling are callable endpoints; recurring execution may require a separate job runner.

## 8. Glossary and suggested reading order

| Term | Meaning in this project |
|---|---|
| OHLCV | Open, high, low, close, and volume candle data. |
| As-of time | The point in time a signal or snapshot represents. |
| Point-in-time universe | Assets selected using information available at a recorded time. |
| Risk gate | A deterministic rule that can block a trade setup. |
| Abstention | Choosing No Trade instead of forcing a directional call. |
| Expectancy | Average simulated return under chosen costs and holding assumptions. |
| MFE / MAE | Maximum favourable / adverse price excursion during the evaluated path. |
| Walk-forward | Chronological evaluation that tunes on one period and tests on a later period. |

Suggested repository reading order:

1. `apps/api/src/crypto_market_insights/main.py` - API route map.
2. `apps/web/lib/api.ts` and `apps/web/app/dashboard.tsx` - browser/API boundary and display behavior.
3. `candle_ingestion.py`, `indicators.py`, `universe.py`, and `risk_gates.py` - data-to-decision building blocks.
4. `news.py` and `llm_summaries.py` - evidence ingestion and AI explanation.
5. `performance.py` and `backtesting.py` - historical evaluation.
6. `config.py`, `dependencies.py`, migrations, and Compose - runtime plumbing.

When following any displayed value, trace it backwards: **dashboard field → API response → route → repository snapshot → calculation or provider that produced it**.
