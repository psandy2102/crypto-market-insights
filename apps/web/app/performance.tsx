"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { apiClient, type PerformanceReport } from "@/lib/api";
import WalkForwardPanel from "./walk-forward-panel";

function percentage(value: string | null): string {
  if (value === null) return "Unavailable";
  const parsed = Number(value);
  return Number.isFinite(parsed) ? `${parsed > 0 ? "+" : ""}${parsed.toFixed(2)}%` : "Unavailable";
}

function formatTime(value: string): string {
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? "Unavailable" : parsed.toLocaleString();
}

function Metric({
  label,
  value,
  detail,
}: {
  label: string;
  value: string;
  detail?: string;
}) {
  return (
    <article className="performance-metric">
      <p>{label}</p>
      <strong>{value}</strong>
      {detail && <span>{detail}</span>}
    </article>
  );
}

export default function PerformancePage() {
  const [report, setReport] = useState<PerformanceReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [evaluating, setEvaluating] = useState(false);

  useEffect(() => {
    let active = true;
    apiClient.getPerformanceReport()
      .then((result) => {
        if (active) setReport(result);
      })
      .catch((requestError: unknown) => {
        if (active) {
          setError(requestError instanceof Error ? requestError.message : "The request failed.");
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  async function evaluate() {
    setEvaluating(true);
    setError(null);
    try {
      setReport(await apiClient.evaluatePerformance());
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "The request failed.");
    } finally {
      setEvaluating(false);
    }
  }

  return (
    <main className="performance-page">
      <p className="eyebrow">Research workspace</p>
      <h1>Historical performance</h1>
      <p className="placeholder-page-copy">
        Outcomes use only complete candles available by evaluation time. Calls and each evaluated
        outcome are preserved as append-only snapshots.
      </p>
      {loading ? (
        <p className="performance-message" role="status">Loading performance ledger…</p>
      ) : error && !report ? (
        <p className="performance-message error-state" role="alert">{error}</p>
      ) : report ? (
        <>
          <div className="performance-toolbar">
            <p className="muted">Report as of {formatTime(report.generated_at)}</p>
            <button type="button" onClick={() => void evaluate()} disabled={evaluating}>
              {evaluating ? "Evaluating…" : "Evaluate matured calls"}
            </button>
          </div>
          {error && <p className="performance-message error-state" role="alert">{error}</p>}
          <section className="performance-sample" aria-label="Sample information">
            <strong>{report.sample_size} completed outcomes</strong>
            <span>{report.trade_sample_size} directional trade outcomes</span>
            <span>{report.pending_count} pending</span>
            <span>{report.insufficient_data_count} with insufficient candle coverage</span>
            <span>
              Outcome coverage: {percentage(report.outcome_coverage_pct)} · Abstention:{" "}
              {percentage(report.abstention_pct)}
            </span>
          </section>
          {report.insufficient_sample && (
            <section className="performance-warning" role="note">
              <strong>Insufficient sample</strong>
              <p>
                Expectancy is not considered minimally informative until there are at least{" "}
                {report.minimum_sample_size} completed trade outcomes.
              </p>
            </section>
          )}
          {report.sample_size === 0 && (
            <section className="performance-empty">
              <strong>No evaluated calls yet</strong>
              <p>
                Capture a published brief before its holding window ends using{" "}
                <code>POST /api/v1/performance/snapshots</code>. The snapshot stores its point-in-time
                brief, inputs, and referenced universe rankings before outcomes are available.
              </p>
            </section>
          )}
          <div className="performance-metric-grid">
            <Metric label="Expectancy after costs" value={percentage(report.expectancy_after_costs_pct)} detail="Average net return per directional trade" />
            <Metric label="Buy-and-hold baseline" value={percentage(report.baseline_buy_hold_after_costs_pct)} detail="Same fill, horizon, and costs" />
            <Metric label="Average favourable excursion" value={percentage(report.average_favourable_excursion_pct)} />
            <Metric label="Average adverse excursion" value={percentage(report.average_adverse_excursion_pct)} />
            <Metric label="Worst per-call drawdown" value={percentage(report.worst_drawdown_pct)} />
            <Metric label="Abstentions" value={String(report.abstention_count)} detail={`${percentage(report.abstention_pct)} of completed outcomes`} />
          </div>
          <section className="performance-method">
            <h2>Evaluation method</h2>
            <p>
              Entry is the first complete candle open at or after the configured execution delay;
              exit is the first complete candle close at or beyond the holding period. Fees, spread,
              and slippage are charged on both sides. The baseline is long buy-and-hold with the
              same fill and costs. Missing or gapped candles are excluded from return metrics and
              reported as insufficient data.
            </p>
            {report.limitations.length > 0 && (
              <ul>{report.limitations.map((limitation) => <li key={limitation}>{limitation}</li>)}</ul>
            )}
          </section>
          {report.evaluations.length > 0 && (
            <section className="performance-results">
              <h2>Latest call outcomes (up to 100)</h2>
              <div className="performance-table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Asset / call</th>
                      <th>Decision</th>
                      <th>Status</th>
                      <th>Net return</th>
                      <th>Baseline</th>
                      <th>Fill delay</th>
                      <th>MFE / MAE</th>
                      <th>Drawdown</th>
                    </tr>
                  </thead>
                  <tbody>
                    {report.evaluations.map((item) => (
                      <tr key={item.id}>
                        <td>{item.asset_symbol ?? "Unknown"} · {item.call_id.slice(0, 8)}</td>
                        <td>{item.decision ?? "Unknown"} · {item.bias ?? "Unknown"}</td>
                        <td>{item.status}{item.reason ? ` · ${item.reason}` : ""}</td>
                        <td>{percentage(item.strategy_net_return_pct)}</td>
                        <td>{percentage(item.baseline_buy_hold_net_return_pct)}</td>
                        <td>
                          {item.actual_entry_delay_minutes === null
                            ? "Unavailable"
                            : `${Number(item.actual_entry_delay_minutes).toFixed(0)} min`}
                        </td>
                        <td>
                          {percentage(item.maximum_favourable_excursion_pct)} /{" "}
                          {percentage(item.maximum_adverse_excursion_pct)}
                        </td>
                        <td>{percentage(item.maximum_drawdown_pct)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}
        </>
      ) : null}
      {!loading && <WalkForwardPanel />}
      <Link href="/" className="text-link">← Back to overview</Link>
    </main>
  );
}
