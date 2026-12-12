"use client";

import { useEffect, useState } from "react";
import {
  apiClient,
  type BacktestPeriodMetrics,
  type WalkForwardReport,
} from "@/lib/api";

function percentage(value: string | null): string {
  if (value === null) return "Unavailable";
  const parsed = Number(value);
  return Number.isFinite(parsed) ? `${parsed > 0 ? "+" : ""}${parsed.toFixed(2)}%` : "Unavailable";
}

function formatTime(value: string): string {
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? "Unavailable" : parsed.toLocaleDateString();
}

function Period({ label, metrics }: { label: string; metrics: BacktestPeriodMetrics }) {
  return (
    <div className="walk-forward-period">
      <strong>{label}</strong>
      <span>{formatTime(metrics.start)} – {formatTime(metrics.end)}</span>
      <span>{metrics.calls} calls · {metrics.executed_trades} trades</span>
      <span>Coverage {percentage(metrics.coverage_pct)} · No Trade {percentage(metrics.no_trade_frequency_pct)}</span>
      <span>Net expectancy {percentage(metrics.expectancy_after_costs_pct)}</span>
    </div>
  );
}

export default function WalkForwardPanel() {
  const [report, setReport] = useState<WalkForwardReport | null>(null);
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    apiClient.getLatestWalkForwardReport()
      .then((result) => {
        if (active) setReport(result);
      })
      .catch((requestError: unknown) => {
        if (active && requestError instanceof Error &&
          requestError.message !== "No walk-forward report is available.") {
          setError(requestError.message);
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  async function runBacktest() {
    setRunning(true);
    setError(null);
    try {
      setReport(await apiClient.runWalkForwardBacktest());
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "The request failed.");
    } finally {
      setRunning(false);
    }
  }

  return (
    <section className="walk-forward-panel" aria-label="Walk-forward backtest">
      <header className="walk-forward-header">
        <div>
          <p className="eyebrow">Out-of-sample validation</p>
          <h2>Walk-forward backtest</h2>
        </div>
        <button type="button" onClick={() => void runBacktest()} disabled={running || loading}>
          {running ? "Running…" : report ? "Run again" : "Run backtest"}
        </button>
      </header>
      <p className="muted">
        Expanding chronological train/validation/test periods. Validation selects the ranking-score
        threshold; the untouched test period reports final results.
      </p>
      {error && <p className="performance-message error-state" role="alert">{error}</p>}
      {loading ? (
        <p className="muted" role="status">Loading the latest backtest report…</p>
      ) : report ? (
        <>
          <p className="walk-forward-summary">
            {report.folds.length} folds · {report.total_calls} captured calls ·{" "}
            {report.eligible_test_trades} out-of-sample trades
            {report.insufficient_sample && <strong> · Insufficient sample</strong>}
          </p>
          <div className="performance-metric-grid">
            <article className="performance-metric">
              <p>Out-of-sample strategy</p>
              <strong>{percentage(report.test_expectancy_after_costs_pct)}</strong>
            </article>
            <article className="performance-metric">
              <p>BTC buy-and-hold</p>
              <strong>{percentage(report.test_btc_buy_hold_expectancy_pct)}</strong>
            </article>
            <article className="performance-metric">
              <p>Equal-weight watchlist</p>
              <strong>{percentage(report.test_equal_weight_watchlist_expectancy_pct)}</strong>
            </article>
            <article className="performance-metric">
              <p>Simple trend baseline</p>
              <strong>{percentage(report.test_simple_trend_expectancy_pct)}</strong>
            </article>
            <article className="performance-metric">
              <p>Coverage / No Trade</p>
              <strong>
                {percentage(report.test_coverage_pct)} / {percentage(report.test_no_trade_frequency_pct)}
              </strong>
            </article>
          </div>
          {report.insufficient_sample && (
            <p className="performance-warning" role="note">
              Out-of-sample sample size is too small for a reliable performance conclusion.
            </p>
          )}
          {report.folds.map((fold) => (
            <article className="walk-forward-fold" key={fold.fold}>
              <h3>Fold {fold.fold} · validation-selected threshold {fold.selected_score_threshold}</h3>
              <div className="walk-forward-periods">
                <Period label="Train" metrics={fold.train} />
                <Period label="Validation" metrics={fold.validation} />
                <Period label="Untouched test" metrics={fold.test} />
              </div>
              <p className="muted">{fold.threshold_tuning}</p>
              <p className="muted">
                Cost sensitivity: base {percentage(fold.cost_sensitivity.base_cost_expectancy_pct)} ·
                2× {percentage(fold.cost_sensitivity.double_cost_expectancy_pct)} ·
                3× {percentage(fold.cost_sensitivity.triple_cost_expectancy_pct)}
              </p>
            </article>
          ))}
          {report.calibration.length > 0 && (
            <section className="walk-forward-calibration">
              <h3>Out-of-sample directional calibration</h3>
              <p className="muted">
                Empirical directional hit rate by ranking-score bucket; ranking scores are not
                predicted probabilities.
              </p>
              <div className="performance-table-wrap">
                <table>
                  <thead>
                    <tr><th>Score bucket</th><th>Mean score</th><th>Directional accuracy</th><th>Samples</th></tr>
                  </thead>
                  <tbody>
                    {report.calibration.map((bucket) => (
                      <tr key={bucket.score_range}>
                        <td>{bucket.score_range}</td>
                        <td>{percentage(bucket.mean_score_pct)}</td>
                        <td>{percentage(bucket.directional_accuracy_pct)}</td>
                        <td>{bucket.sample_size}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}
          <ul className="walk-forward-limitations">
            {report.limitations.map((limitation) => <li key={limitation}>{limitation}</li>)}
          </ul>
        </>
      ) : (
        <p className="muted">
          No backtest report exists yet. Run one after the performance ledger has matured historical
          outcomes.
        </p>
      )}
    </section>
  );
}
