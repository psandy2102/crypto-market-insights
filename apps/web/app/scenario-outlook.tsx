"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { apiClient, type ScenarioBand, type ScenarioHorizon, type ScenarioOutlook } from "@/lib/api";

const horizonLabels: Record<ScenarioHorizon["horizon"], string> = {
  "1w": "1 week",
  "1m": "1 month",
  "1y": "1 year",
};

const scenarioLabels: [keyof Pick<ScenarioHorizon, "bull" | "base" | "bear">, string][] = [
  ["bull", "Bull"],
  ["base", "Base"],
  ["bear", "Bear"],
];

function formatPrice(value: string): string {
  const parsed = Number(value);
  if (!Number.isFinite(parsed)) return "Unavailable";
  return new Intl.NumberFormat(undefined, {
    maximumFractionDigits: parsed < 1 ? 8 : 2,
  }).format(parsed);
}

function formatPercent(value: string): string {
  const parsed = Number(value);
  if (!Number.isFinite(parsed)) return "Unavailable";
  return `${parsed > 0 ? "+" : ""}${parsed.toFixed(2)}%`;
}

function formatTime(value: string): string {
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? "Unavailable" : parsed.toLocaleString();
}

function ScenarioDetails({ scenario }: { scenario: ScenarioBand }) {
  return (
    <>
      <p className="outlook-range">
        {formatPrice(scenario.price_range.low)} – {formatPrice(scenario.price_range.high)}
      </p>
      <p className="outlook-return">
        {formatPercent(scenario.return_range_pct.low)} to{" "}
        {formatPercent(scenario.return_range_pct.high)}
      </p>
      <dl className="outlook-details">
        <div>
          <dt>Assumptions</dt>
          <dd>
            <ul>{scenario.assumptions.map((item) => <li key={item}>{item}</li>)}</ul>
          </dd>
        </div>
        <div>
          <dt>Invalidation</dt>
          <dd>{scenario.invalidation}</dd>
        </div>
        <div>
          <dt>Uncertainty</dt>
          <dd>{scenario.uncertainty}</dd>
        </div>
      </dl>
    </>
  );
}

function HorizonCard({ item }: { item: ScenarioHorizon }) {
  return (
    <article className="outlook-horizon-card">
      <header className="outlook-horizon-heading">
        <div>
          <p className="eyebrow">{horizonLabels[item.horizon]} horizon</p>
          <h2>{item.horizon}</h2>
        </div>
        <span className={`outlook-status ${item.status === "AVAILABLE" ? "available" : "insufficient"}`}>
          {item.status === "AVAILABLE" ? "Available" : "Insufficient evidence"}
        </span>
      </header>
      <p className="outlook-uncertainty-treatment">{item.uncertainty_treatment}</p>
      {item.status === "INSUFFICIENT_EVIDENCE" ? (
        <div className="outlook-empty-state">
          <strong>INSUFFICIENT_EVIDENCE</strong>
          <ul>{item.reasons.map((reason) => <li key={reason}>{reason}</li>)}</ul>
        </div>
      ) : (
        <>
          <p className="muted">
            Starting price: {item.start_price ? formatPrice(item.start_price) : "Unavailable"}
          </p>
          <div className="outlook-scenario-grid">
            {scenarioLabels.map(([key, label]) => {
              const scenario = item[key];
              return (
                <section className={`outlook-scenario ${key}`} key={key}>
                  <h3>{label} case</h3>
                  {scenario ? (
                    <ScenarioDetails scenario={scenario} />
                  ) : (
                    <p className="error-state">Scenario range is unavailable.</p>
                  )}
                </section>
              );
            })}
          </div>
        </>
      )}
      <section className="outlook-evidence">
        <h3>Evidence and context</h3>
        {item.evidence.length ? (
          <ul>
            {item.evidence.map((entry) => (
              <li key={`${entry.source_ref}-${entry.kind}`}>
                <strong>{entry.kind.replaceAll("_", " ")}</strong>: {entry.description}
                <span className="outlook-source">Source: {entry.source_ref} · {formatTime(entry.observed_at)}</span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="muted">No qualifying evidence was supplied for this horizon.</p>
        )}
        {item.broad_market_context && (
          <p className="outlook-market-context">
            {item.broad_market_context.symbol} directional score:{" "}
            {item.broad_market_context.directional_score} (observed{" "}
            {formatTime(item.broad_market_context.observed_at)})
          </p>
        )}
      </section>
    </article>
  );
}

export default function ScenarioOutlookPage() {
  const [outlook, setOutlook] = useState<ScenarioOutlook | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let active = true;
    apiClient.getLatestScenarioOutlook()
      .then((result) => {
        if (active) setOutlook(result);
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

  return (
    <main className="outlook-page">
      <p className="eyebrow">Research workspace</p>
      <h1>Scenario outlook</h1>
      <p className="placeholder-page-copy">
        Evidence-gated bull, base, and bear ranges are scenarios, not probability-weighted forecasts.
      </p>
      {loading ? (
        <p className="outlook-message" role="status">Loading the latest scenario outlook…</p>
      ) : error ? (
        <p className="outlook-message error-state" role="alert">{error}</p>
      ) : outlook ? (
        <>
          <header className="outlook-summary">
            <div>
              <p className="eyebrow">{outlook.asset_id}</p>
              <h2>{outlook.asset_symbol} outlook</h2>
            </div>
            <p className="muted">
              As of {formatTime(outlook.as_of)} · Generated {formatTime(outlook.generated_at)}
            </p>
          </header>
          <div className="outlook-horizon-grid">
            {outlook.horizons.map((item) => <HorizonCard key={item.horizon} item={item} />)}
          </div>
        </>
      ) : null}
      <Link href="/" className="text-link">← Back to overview</Link>
    </main>
  );
}
