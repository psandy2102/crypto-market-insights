"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  apiClient,
  type Candle,
  type DailyBrief,
  type DataHealthResponse,
  type NewsArticle,
  type NewsHealthResponse,
  type UniverseResponse,
} from "@/lib/api";

type DashboardState = {
  apiStatus: "loading" | "connected" | "unavailable";
  brief: DailyBrief | null;
  briefError: string | null;
  candles: Candle[];
  candlesError: string | null;
  dataHealth: DataHealthResponse | null;
  dataHealthError: string | null;
  newsHealth: NewsHealthResponse | null;
  newsHealthError: string | null;
  articles: NewsArticle[];
  articlesError: string | null;
  universe: UniverseResponse | null;
  universeError: string | null;
  refreshedAt: Date | null;
};

const initialState: DashboardState = {
  apiStatus: "loading",
  brief: null,
  briefError: null,
  candles: [],
  candlesError: null,
  dataHealth: null,
  dataHealthError: null,
  newsHealth: null,
  newsHealthError: null,
  articles: [],
  articlesError: null,
  universe: null,
  universeError: null,
  refreshedAt: null,
};

function errorText(error: unknown): string {
  return error instanceof Error ? error.message : "The request failed.";
}

function formatPrice(value: string | number): string {
  const parsed = Number(value);
  return Number.isFinite(parsed)
    ? new Intl.NumberFormat(undefined, { maximumFractionDigits: parsed < 1 ? 8 : 2 }).format(parsed)
    : "Unavailable";
}

function formatTime(value: string | null | undefined): string {
  if (!value) return "Unavailable";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "Unavailable" : date.toLocaleString();
}

function getSnapshotValue(snapshot: Record<string, unknown>, key: string): string | null {
  const value = snapshot[key];
  if (typeof value === "string" || typeof value === "number") return String(value);
  return null;
}

function getArticleIds(snapshot: Record<string, unknown>): string[] {
  const value = snapshot.article_ids;
  return Array.isArray(value) && value.every((item) => typeof item === "string") ? value : [];
}

function getIndicators(snapshot: Record<string, unknown>): [string, string][] {
  return Object.entries(snapshot)
    .filter(([name, value]) => /(ema|rsi|macd|atr|vwap|volatility|relative_volume)/i.test(name))
    .filter((entry): entry is [string, string | number] =>
      typeof entry[1] === "string" || typeof entry[1] === "number",
    )
    .map(([name, value]) => [name.replaceAll("_", " "), String(value)]);
}

function freshnessLabel(health: DataHealthResponse | null, brief: DailyBrief | null): string {
  if (health?.freshness.length) {
    const matching = brief
      ? health.freshness.filter(
          (item) =>
            item.venue === brief.venue &&
            item.venue_pair === brief.market_pair &&
            (typeof brief.input_snapshot.interval !== "string" ||
              item.interval === brief.input_snapshot.interval),
        )
      : health.freshness;
    if (!matching.length) {
      return brief
        ? `Unknown · no freshness record for ${brief.venue} ${brief.market_pair}`
        : "No matching freshness data";
    }
    const newest = matching.reduce((latest, item) =>
      new Date(item.latest_close_time) > new Date(latest.latest_close_time) ? item : latest,
    );
    const closeTime = new Date(newest.latest_close_time).getTime();
    if (!Number.isFinite(closeTime)) return "Unknown · invalid candle timestamp";
    const age = Date.now() - closeTime;
    const intervalMinutes: Record<string, number> = {
      "1m": 1,
      "5m": 5,
      "15m": 15,
      "30m": 30,
      "1h": 60,
      "4h": 240,
      "1d": 1440,
      "1w": 10080,
      "15d": 21600,
    };
    const maxAge = (intervalMinutes[newest.interval] ?? 60) * 3 * 60_000;
    return age > maxAge
      ? `Stale · last candle ${formatTime(newest.latest_close_time)}`
      : `Fresh · last candle ${formatTime(newest.latest_close_time)}`;
  }
  return brief ? `No candle freshness record · brief as of ${formatTime(brief.as_of)}` : "No freshness data";
}

function PriceChart({
  candles,
  brief,
  error,
}: {
  candles: Candle[];
  brief: DailyBrief | null;
  error: string | null;
}) {
  const [selected, setSelected] = useState<number | null>(null);
  const width = 900;
  const height = 340;
  const chartTop = 24;
  const chartBottom = 238;
  const volumeTop = 260;
  const volumeBottom = 318;

  const bounds = useMemo(() => {
    if (!candles.length) return null;
    const prices = candles.flatMap((candle) => [Number(candle.high), Number(candle.low)]);
    const min = Math.min(...prices);
    const max = Math.max(...prices);
    const padding = Math.max((max - min) * 0.08, max * 0.001);
    return { min: min - padding, max: max + padding };
  }, [candles]);

  if (error) return <div className="chart-empty error-state">{error}</div>;
  if (!candles.length || !bounds) {
    return (
      <div className="chart-empty">
        No stored candles are available for this venue, pair, and interval.
      </div>
    );
  }

  const x = (index: number) => 44 + (index * (width - 72)) / Math.max(candles.length - 1, 1);
  const y = (price: number) =>
    chartBottom - ((price - bounds.min) / (bounds.max - bounds.min)) * (chartBottom - chartTop);
  const volumes = candles.map((candle) => Number(candle.volume));
  const maxVolume = Math.max(...volumes, 1);
  const setup = brief?.setup;
  const levels = setup
    ? [
        { name: "Entry low", value: Number(setup.entry_zone.low), kind: "entry" },
        { name: "Entry high", value: Number(setup.entry_zone.high), kind: "entry" },
        { name: "Invalidation", value: Number(setup.invalidation.price), kind: "stop" },
        ...setup.targets.map((target, index) => ({
          name: `Target ${index + 1}`,
          value: Number(target.price),
          kind: "target",
        })),
      ].filter((level) => level.value >= bounds.min && level.value <= bounds.max)
    : [];
  const activeIndex =
    selected === null ? candles.length - 1 : Math.min(selected, candles.length - 1);
  const activeCandle = candles[activeIndex];
  const candleWidth = Math.max(2, Math.min(9, (width - 72) / candles.length / 2));

  return (
    <div className="chart-frame">
      <div className="chart-legend">
        <span><i className="legend-up" /> Up</span>
        <span><i className="legend-down" /> Down</span>
        {levels.map((level) => (
          <span key={level.name} className={`legend-${level.kind}`}>{level.name}</span>
        ))}
      </div>
      <div className="chart-readout" aria-live="polite">
        <strong>{formatTime(activeCandle.open_time)}</strong>
        <span>O {formatPrice(activeCandle.open)}</span>
        <span>H {formatPrice(activeCandle.high)}</span>
        <span>L {formatPrice(activeCandle.low)}</span>
        <span>C {formatPrice(activeCandle.close)}</span>
        <span>Vol {formatPrice(activeCandle.volume)}</span>
      </div>
      <svg
        className="price-chart"
        viewBox={`0 0 ${width} ${height}`}
        role="img"
        aria-label={`${brief?.market_pair ?? candles[0].venue_pair} ${candles[0].interval} candlestick chart`}
      >
        {[0, 1, 2, 3].map((step) => {
          const value = bounds.max - ((bounds.max - bounds.min) * step) / 3;
          const lineY = y(value);
          return (
            <g key={step}>
              <line x1="42" x2={width - 20} y1={lineY} y2={lineY} className="grid-line" />
              <text x="4" y={lineY + 4} className="axis-label">{formatPrice(value)}</text>
            </g>
          );
        })}
        {levels.map((level) => (
          <g key={level.name}>
            <line
              x1="42"
              x2={width - 18}
              y1={y(level.value)}
              y2={y(level.value)}
              className={`level-line level-${level.kind}`}
            />
            <text x={width - 16} y={y(level.value) - 4} className="level-label">
              {level.name}
            </text>
          </g>
        ))}
        {candles.map((candle, index) => {
          const open = Number(candle.open);
          const close = Number(candle.close);
          const high = Number(candle.high);
          const low = Number(candle.low);
          const rising = close >= open;
          const candleX = x(index);
          const bodyTop = y(Math.max(open, close));
          const bodyHeight = Math.max(1, Math.abs(y(open) - y(close)));
          const volumeHeight = (volumes[index] / maxVolume) * (volumeBottom - volumeTop);
          return (
            <g
              key={`${candle.open_time}-${index}`}
              className="chart-candle"
              onMouseEnter={() => setSelected(index)}
              onFocus={() => setSelected(index)}
              tabIndex={0}
              role="button"
              aria-label={`${formatTime(candle.open_time)} open ${candle.open} high ${candle.high} low ${candle.low} close ${candle.close}`}
            >
              <line
                x1={candleX}
                x2={candleX}
                y1={y(high)}
                y2={y(low)}
                className={rising ? "candle-wick up" : "candle-wick down"}
              />
              <rect
                x={candleX - candleWidth / 2}
                y={bodyTop}
                width={candleWidth}
                height={bodyHeight}
                className={rising ? "candle-body up" : "candle-body down"}
              />
              <rect
                x={candleX - candleWidth / 2}
                y={volumeBottom - volumeHeight}
                width={candleWidth}
                height={Math.max(1, volumeHeight)}
                className={rising ? "volume-bar up" : "volume-bar down"}
              />
            </g>
          );
        })}
        <line x1="42" x2={width - 20} y1={volumeTop} y2={volumeTop} className="grid-line" />
        <text x="4" y={volumeTop + 12} className="axis-label">VOL</text>
      </svg>
      <div className="chart-axis">
        <span>{formatTime(candles[0].open_time)}</span>
        <span>{candles[0].venue} · {candles[0].venue_pair} · {candles[0].interval}</span>
        <span>{formatTime(candles[candles.length - 1].open_time)}</span>
      </div>
    </div>
  );
}

export default function Dashboard() {
  const [state, setState] = useState<DashboardState>(initialState);
  const [refreshing, setRefreshing] = useState(false);

  const refresh = useCallback(async () => {
    setRefreshing(true);
    const [healthResult, briefResult, dataHealthResult, newsHealthResult, articlesResult] =
      await Promise.allSettled([
        apiClient.getHealth(),
        apiClient.getLatestBrief(),
        apiClient.getDataHealth(),
        apiClient.getNewsHealth(),
        apiClient.getNewsArticles(12),
      ]);
    const brief = briefResult.status === "fulfilled" ? briefResult.value : null;
    const universeResult = brief
      ? await apiClient.getLatestUniverse(brief.venue).then(
          (value) => ({ status: "fulfilled" as const, value }),
          (reason: unknown) => ({ status: "rejected" as const, reason }),
        )
      : null;
    const candlesResult = brief
      ? await apiClient.getCandles(
          brief.venue,
          brief.market_pair,
          (typeof brief.input_snapshot.interval === "string" && brief.input_snapshot.interval) || "1h",
        ).then(
          (value) => ({ status: "fulfilled" as const, value }),
          (reason: unknown) => ({ status: "rejected" as const, reason }),
        )
      : null;

    setState({
      apiStatus: healthResult.status === "fulfilled" ? "connected" : "unavailable",
      brief,
      briefError: briefResult.status === "rejected" ? errorText(briefResult.reason) : null,
      candles: candlesResult?.status === "fulfilled" ? candlesResult.value : [],
      candlesError: brief && candlesResult?.status === "rejected" ? errorText(candlesResult.reason) : null,
      dataHealth: dataHealthResult.status === "fulfilled" ? dataHealthResult.value : null,
      dataHealthError:
        dataHealthResult.status === "rejected" ? errorText(dataHealthResult.reason) : null,
      newsHealth: newsHealthResult.status === "fulfilled" ? newsHealthResult.value : null,
      newsHealthError:
        newsHealthResult.status === "rejected" ? errorText(newsHealthResult.reason) : null,
      articles: articlesResult.status === "fulfilled" ? articlesResult.value : [],
      articlesError: articlesResult.status === "rejected" ? errorText(articlesResult.reason) : null,
      universe: universeResult?.status === "fulfilled" ? universeResult.value : null,
      universeError:
        universeResult?.status === "rejected" ? errorText(universeResult.reason) : null,
      refreshedAt: new Date(),
    });
    setRefreshing(false);
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const brief = state.brief;
  const selectedRanking = brief
    ? state.universe?.rankings.find(
        (item) =>
          item.canonical_asset_id === brief.asset_id ||
          item.provider_asset_id === brief.asset_id ||
          (item.symbol.toLowerCase() === brief.asset_symbol.toLowerCase() &&
            item.venue_pair === brief.market_pair),
      )
    : undefined;
  const articleIds = brief ? getArticleIds(brief.input_snapshot) : [];
  const displayedArticles =
    articleIds.length > 0
      ? state.articles.filter((article) => articleIds.includes(article.id))
      : state.articles.slice(0, 5);
  const regime = brief ? getSnapshotValue(brief.input_snapshot, "market_regime") : null;
  const indicators = brief ? getIndicators(brief.input_snapshot) : [];
  const freshness = freshnessLabel(state.dataHealth, brief);
  const hasStaleFeed = state.newsHealth?.feeds.some((feed) => feed.stale || feed.status !== "healthy");
  const failedRuns = state.dataHealth?.recent_failed_runs ?? [];

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <Link className="brand" href="/">
          <span className="brand-mark">CM</span>
          <div><strong>Crypto Market</strong><span>Insights</span></div>
        </Link>
        <nav aria-label="Primary navigation">
          <Link className="nav-link active" href="/"><span className="nav-index">01</span>Overview</Link>
          <Link className="nav-link" href="/brief"><span className="nav-index">02</span>Daily brief</Link>
          <Link className="nav-link" href="/chart"><span className="nav-index">03</span>Chart</Link>
          <Link className="nav-link" href="/news"><span className="nav-index">04</span>News &amp; events</Link>
        </nav>
        <p className="sidebar-note">Research only. No execution, custody, or personalized advice.</p>
      </aside>

      <main className="main-content dashboard-content">
        <header className="topbar">
          <div>
            <p className="eyebrow">Daily research cockpit</p>
            <h1>Market overview</h1>
          </div>
          <div className="header-actions">
            <span className={`status-pill status-${state.apiStatus}`}>
              <span className="status-dot" />
              {state.apiStatus === "connected" ? "API connected" : state.apiStatus === "loading" ? "Connecting" : "API unavailable"}
            </span>
            <button className="refresh-button" type="button" onClick={() => void refresh()} disabled={refreshing}>
              {refreshing ? "Refreshing…" : "Refresh"}
            </button>
          </div>
        </header>

        {state.apiStatus === "unavailable" && (
          <div className="alert-banner error-state" role="alert">
            The API is unavailable. Dashboard values are not being replaced with sample data.
          </div>
        )}

        {brief ? (
          <section className={`hero-card ${brief.outcome === "NO_TRADE" ? "hero-no-trade" : ""}`}>
            <div className="hero-main">
              <p className="eyebrow">{brief.outcome === "NO_TRADE" ? "Decision · Stand aside" : "Coin of the day"}</p>
              <h2>{brief.outcome === "NO_TRADE" ? "NO TRADE" : `${brief.asset_symbol} · ${brief.bias.toUpperCase()}`}</h2>
              <p className="hero-copy">{brief.thesis}</p>
              <div className="brief-meta">
                <span>{brief.venue} · {brief.market_pair}</span>
                <span>As of {formatTime(brief.as_of)}</span>
                <span>Strategy {brief.strategy_version}</span>
              </div>
            </div>
            <div className="hero-badge">{brief.outcome.replaceAll("_", " ")}</div>
          </section>
        ) : (
          <section className="hero-card hero-no-trade">
            <div>
              <p className="eyebrow">Today&apos;s decision state</p>
              <h2>{state.briefError ?? "Loading daily brief…"}</h2>
              <p className="hero-copy">A missing brief is shown as unavailable; no recommendation is synthesized.</p>
            </div>
            <div className="hero-badge">NO PUBLISHED RESULT</div>
          </section>
        )}

        <section className="metric-grid" aria-label="Market status">
          <article className="metric-card">
            <span className="metric-label">Market regime</span>
            <strong>{regime ?? "Not provided"}</strong>
            <small>{state.universe ? `Universe ${state.universe.run.no_trade ? "· No Trade" : "· active"}` : state.universeError ?? "No universe snapshot"}</small>
          </article>
          <article className="metric-card">
            <span className="metric-label">Candle freshness</span>
            <strong className={freshness.startsWith("Stale") ? "text-danger" : ""}>{freshness.startsWith("Stale") ? "STALE" : freshness.startsWith("Fresh") ? "FRESH" : "UNKNOWN"}</strong>
            <small>{freshness}</small>
          </article>
          <article className="metric-card">
            <span className="metric-label">Score</span>
            <strong>{selectedRanking?.total_score ?? "Unavailable"}</strong>
            <small>{selectedRanking ? `Rank #${selectedRanking.rank ?? "—"} · ${selectedRanking.strategy_version}` : "No matching stored ranking"}</small>
          </article>
          <article className="metric-card">
            <span className="metric-label">Last refreshed</span>
            <strong className="metric-time">{state.refreshedAt?.toLocaleTimeString() ?? "—"}</strong>
            <small>{formatTime(state.refreshedAt?.toISOString())}</small>
          </article>
        </section>

        <section className="dashboard-grid">
          <article className="panel chart-panel">
            <div className="panel-heading">
              <div>
                <p className="eyebrow">Price action</p>
                <h2>{brief ? `${brief.market_pair} · ${typeof brief.input_snapshot.interval === "string" ? brief.input_snapshot.interval : "1h"}` : "Candlestick chart"}</h2>
              </div>
              <span className="panel-meta">{state.candles.length} bars</span>
            </div>
            <PriceChart candles={state.candles} brief={brief} error={state.candlesError} />
            <div className="indicator-strip" aria-label="Published deterministic indicators">
              {indicators.length > 0 ? indicators.map(([name, value]) => (
                <div key={name}><span>{name}</span><strong>{value}</strong></div>
              )) : <span className="empty-copy">No indicator values included in the published brief.</span>}
            </div>
          </article>

          <article className="panel setup-panel">
            <div className="panel-heading">
              <div><p className="eyebrow">Plan &amp; risk</p><h2>Trade setup</h2></div>
              <span className={`decision-tag ${brief?.setup ? "tag-active" : "tag-muted"}`}>{brief?.setup ? "CONDITIONAL" : "NO SETUP"}</span>
            </div>
            {brief?.setup ? (
              <>
                <p className="setup-direction">{brief.setup.bias.toUpperCase()} · {brief.setup.venue} · {brief.setup.market_pair}</p>
                <p className="setup-trigger">{brief.setup.entry_zone.trigger.join(" · ")}</p>
                <div className="level-list">
                  <div><span>Entry zone</span><strong>{formatPrice(brief.setup.entry_zone.low)} – {formatPrice(brief.setup.entry_zone.high)}</strong></div>
                  <div><span>Invalidation</span><strong>{formatPrice(brief.setup.invalidation.price)}</strong><small>{brief.setup.invalidation.reason}</small></div>
                  {brief.setup.targets.map((target, index) => (
                    <div key={`${target.price}-${index}`}><span>Target {index + 1}</span><strong>{formatPrice(target.price)}</strong><small>{target.reason}</small></div>
                  ))}
                  <div><span>Reward / risk after cost</span><strong>{brief.setup.post_cost_reward_risk}×</strong></div>
                  <div><span>Fee + slippage</span><strong>{brief.setup.fee_bps} + {brief.setup.slippage_bps} bps</strong></div>
                  <div><span>Expires</span><strong>{formatTime(brief.setup.expires_at)}</strong></div>
                </div>
                <p className="disclaimer">Entry is conditional on the trigger. Stops are not guaranteed execution prices.</p>
              </>
            ) : (
              <div className="no-trade-box">
                <strong>No active setup</strong>
                <p>{brief?.suppression_reasons.length ? brief.suppression_reasons.join(" · ") : brief?.outcome === "NO_TRADE" ? brief.thesis : "A published conditional setup is not available."}</p>
              </div>
            )}
          </article>
        </section>

        <section className="dashboard-grid lower-grid">
          <article className="panel">
            <div className="panel-heading"><div><p className="eyebrow">Deterministic model</p><h2>Score breakdown</h2></div></div>
            {selectedRanking?.component_scores ? (
              <div className="score-list">
                {Object.entries(selectedRanking.component_scores).map(([name, value]) => (
                  <div className="score-row" key={name}>
                    <span>{name.replaceAll("_", " ")}</span>
                    <div className="score-track"><i style={{ width: `${Math.min(100, Math.max(0, value))}%` }} /></div>
                    <strong>{value.toFixed(1)}</strong>
                  </div>
                ))}
              </div>
            ) : (
              <p className="empty-copy">{state.universeError ?? "No component scores are available for this published brief."}</p>
            )}
            {selectedRanking?.gate_failures.length ? (
              <div className="inline-warning">Gates: {selectedRanking.gate_failures.join(" · ")}</div>
            ) : null}
          </article>

          <article className="panel">
            <div className="panel-heading">
              <div>
                <p className="eyebrow">Evidence</p>
                <h2>News &amp; provider health</h2>
                {displayedArticles.length > 0 && articleIds.length === 0 && (
                  <small className="panel-meta">Latest stored articles; not necessarily cited by this brief.</small>
                )}
              </div>
            </div>
            {state.newsHealthError && <p className="error-copy">{state.newsHealthError}</p>}
            {hasStaleFeed && (
              <div className="inline-warning" role="status">
                One or more news feeds are stale or degraded.
              </div>
            )}
            {state.newsHealth?.feeds.map((feed) => (
              <div className="provider-row" key={feed.feed_id}>
                <span className={feed.status === "healthy" && !feed.stale ? "health-dot good" : "health-dot bad"} />
                <strong>{feed.feed_id}</strong>
                <span>{feed.status}{feed.stale ? " · stale" : ""}</span>
                {feed.last_error && <small className="text-danger">{feed.last_error}</small>}
              </div>
            ))}
            {state.newsHealth && state.newsHealth.feeds.length === 0 && (
              <p className="empty-copy">No news feed health has been reported.</p>
            )}
            <div className="article-list">
              {displayedArticles.map((article) => (
                <a className="article-row" href={article.canonical_url} target="_blank" rel="noreferrer" key={article.id}>
                  <strong>{article.title}</strong>
                  <span>{article.publisher} · {formatTime(article.published_at ?? article.retrieved_at)}</span>
                </a>
              ))}
              {!displayedArticles.length && (
                <p className="empty-copy">{state.articlesError ?? (articleIds.length ? "No referenced articles were returned." : "No article evidence is available.")}</p>
              )}
            </div>
          </article>
        </section>

        <section className="panel universe-panel">
          <div className="panel-heading">
            <div><p className="eyebrow">Point-in-time membership</p><h2>Selected universe</h2></div>
            <span className="panel-meta">
              {state.universe ? `Evaluated ${formatTime(state.universe.run.evaluated_at)}` : "No universe snapshot"}
            </span>
          </div>
          {state.universe ? (
            <div className="universe-table-wrap">
              <table className="universe-table">
                <thead>
                  <tr><th>Rank</th><th>Asset</th><th>Venue pair</th><th>Score</th><th>State</th></tr>
                </thead>
                <tbody>
                  {state.universe.candidates
                    .filter((candidate) => candidate.selected)
                    .slice(0, 10)
                    .map((candidate) => {
                      const ranking = state.universe?.rankings.find(
                        (item) =>
                          item.provider_asset_id === candidate.provider_asset_id ||
                          item.canonical_asset_id === candidate.canonical_asset_id,
                      );
                      return (
                        <tr key={candidate.provider_asset_id}>
                          <td>{candidate.selection_rank ?? "—"}</td>
                          <td><strong>{candidate.symbol}</strong><small>{candidate.name}</small></td>
                          <td>{candidate.venue_pair ?? "Unavailable"}</td>
                          <td>{ranking?.total_score ?? "Unavailable"}</td>
                          <td>{ranking?.gate_failures.length ? ranking.gate_failures.join(", ") : "Eligible"}</td>
                        </tr>
                      );
                    })}
                </tbody>
              </table>
              {!state.universe.candidates.some((candidate) => candidate.selected) && (
                <p className="empty-copy">The latest universe snapshot contains no selected assets.</p>
              )}
            </div>
          ) : (
            <p className="empty-copy">{state.universeError ?? "No universe data is available."}</p>
          )}
        </section>

        <section className="panel health-panel">
          <div className="panel-heading">
            <div><p className="eyebrow">Data quality</p><h2>Freshness &amp; failed ingestion</h2></div>
            <span className="panel-meta">{failedRuns.length} recent failure{failedRuns.length === 1 ? "" : "s"}</span>
          </div>
          {state.dataHealthError && <p className="error-copy">{state.dataHealthError}</p>}
          {state.dataHealth?.providers.map((provider) => (
            <div className="provider-row" key={provider.venue}>
              <span className={provider.status === "healthy" ? "health-dot good" : "health-dot bad"} />
              <strong>{provider.venue}</strong>
              <span>{provider.status}</span>
              <small>Last success {formatTime(provider.last_success_at)}</small>
              {provider.last_error && <small className="text-danger">{provider.last_error}</small>}
            </div>
          ))}
          {failedRuns.map((run) => (
            <div className="failed-run" key={run.id}>
              <strong>{run.venue} · {run.venue_pair} · {run.interval}</strong>
              <span>{formatTime(run.started_at)}</span>
              <p>{run.error_message ?? run.diagnostics.map((item) => item.message).join(" · ") ?? "Ingestion failed."}</p>
            </div>
          ))}
          {!state.dataHealth && !state.dataHealthError && <p className="empty-copy">Loading provider and candle health…</p>}
          {state.dataHealth && failedRuns.length === 0 && <p className="empty-copy">No recent candle ingestion failures reported.</p>}
        </section>

        <footer className="dashboard-footer">
          {brief && <>Published {formatTime(brief.published_at)} · As of {formatTime(brief.as_of)} · </>}
          Values shown are from API responses. This dashboard is research software, not an execution system.
        </footer>
      </main>
    </div>
  );
}
