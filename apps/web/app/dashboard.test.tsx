import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { BriefSetup, DailyBrief } from "@/lib/api";
import Dashboard from "./dashboard";

const apiMocks = vi.hoisted(() => ({
  getHealth: vi.fn(),
  getLatestBrief: vi.fn(),
  getLatestRiskDecision: vi.fn(),
  getNewsArticles: vi.fn(),
  getNewsHealth: vi.fn(),
  getDataHealth: vi.fn(),
  getLatestUniverse: vi.fn(),
  getCandles: vi.fn(),
}));

vi.mock("@/lib/api", () => ({ apiClient: apiMocks }));

const baseBrief: DailyBrief = {
  id: "brief-1",
  brief_date: "2026-12-08",
  asset_id: "bitcoin",
  asset_symbol: "BTC",
  venue: "kraken",
  market_pair: "XBT/USD",
  as_of: "2026-12-08T18:00:00Z",
  published_at: "2026-12-08T18:05:00Z",
  outcome: "NO_TRADE",
  bias: "neutral",
  thesis: "Evidence is insufficient for a conditional setup.",
  setup: null,
  suppression_reasons: ["INSUFFICIENT_EVIDENCE"],
  input_snapshot: { market_regime: "RISK_OFF", rsi_14: 48 },
  universe_run_id: null,
  risk_decision_id: null,
  strategy_version: "daily-brief-v1",
  model_identity: null,
  prompt_version: null,
};

const setup: BriefSetup = {
  venue: "kraken",
  market_pair: "XBT/USD",
  as_of: "2026-12-08T18:00:00Z",
  bias: "long",
  entry_zone: { low: "90000", high: "90500", trigger: ["reclaim 90500"] },
  invalidation: { price: "88000", reason: "Support break invalidates thesis." },
  targets: [{ price: "93000", reason: "Prior resistance." }],
  fee_bps: "10",
  slippage_bps: "8",
  gross_reward_risk: "2",
  post_cost_reward_risk: "1.96",
  assumptions: ["Estimated costs"],
  expires_at: "2026-12-09T18:00:00Z",
};

const candle = {
  venue: "kraken",
  venue_pair: "XBT/USD",
  base_symbol: "BTC",
  quote_symbol: "USD",
  interval: "1h",
  open_time: "2026-12-08T17:00:00Z",
  close_time: "2026-12-08T18:00:00Z",
  open: "90000",
  high: "91000",
  low: "89500",
  close: "90500",
  volume: "12.5",
  is_complete: true,
  source_timestamp: "2026-12-08T18:00:00Z",
  retrieved_at: "2026-12-08T18:01:00Z",
};

function configureApi(brief: DailyBrief) {
  apiMocks.getHealth.mockResolvedValue({ service: "api", status: "ok" });
  apiMocks.getLatestBrief.mockResolvedValue(brief);
  apiMocks.getLatestRiskDecision.mockResolvedValue({});
  apiMocks.getNewsArticles.mockResolvedValue([]);
  apiMocks.getNewsHealth.mockResolvedValue({
    feeds: [
      {
        feed_id: "primary",
        url: "https://publisher.example/rss",
        status: "healthy",
        last_attempt_at: "2026-12-08T18:00:00Z",
        last_success_at: "2026-12-08T18:00:00Z",
        last_error: null,
        stale: false,
        stale_after_seconds: 86400,
      },
    ],
    recent_runs: [],
  });
  apiMocks.getDataHealth.mockResolvedValue({
    providers: [],
    freshness: [],
    recent_failed_runs: [],
  });
  apiMocks.getLatestUniverse.mockResolvedValue({
    run: { evaluated_at: "2026-12-08T18:00:00Z", venue: "kraken", no_trade: false },
    candidates: [],
    rankings: [],
  });
  apiMocks.getCandles.mockResolvedValue(brief.setup ? [candle] : []);
}

async function renderDashboard(): Promise<{ container: HTMLDivElement; unmount: () => Promise<void> }> {
  const container = document.createElement("div");
  document.body.append(container);
  const root = createRoot(container);
  await act(async () => {
    root.render(<Dashboard />);
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
  return {
    container,
    unmount: async () => {
      await act(async () => root.unmount());
      container.remove();
    },
  };
}

beforeEach(() => {
  vi.clearAllMocks();
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
});

afterEach(() => {
  Reflect.deleteProperty(globalThis, "IS_REACT_ACT_ENVIRONMENT");
});

describe("daily research dashboard", () => {
  it("renders a published No Trade result without a setup", async () => {
    configureApi(baseBrief);
    const view = await renderDashboard();
    try {
      expect(view.container.textContent).toContain("NO TRADE");
      expect(view.container.textContent).toContain("INSUFFICIENT_EVIDENCE");
      expect(view.container.textContent).toContain("No active setup");
    } finally {
      await view.unmount();
    }
  });

  it("renders a recommendation with API candle values and conditional setup levels", async () => {
    configureApi({ ...baseBrief, outcome: "COIN_OF_THE_DAY", bias: "long", setup });
    const view = await renderDashboard();
    try {
      expect(view.container.textContent).toContain("BTC · LONG");
      expect(view.container.textContent).toContain("reclaim 90500");
      expect(view.container.textContent).toContain("90,000");
      expect(view.container.textContent).toContain("93,000");
      expect(view.container.querySelectorAll(".chart-candle")).toHaveLength(1);
    } finally {
      await view.unmount();
    }
  });

  it("clearly marks stale candles and failed provider runs", async () => {
    configureApi(baseBrief);
    apiMocks.getDataHealth.mockResolvedValue({
      providers: [
        {
          venue: "kraken",
          status: "degraded",
          last_attempt_at: "2020-01-01T00:00:00Z",
          last_success_at: null,
          last_error: "Temporary venue outage",
          last_run_id: "failed-run",
        },
      ],
      freshness: [
        {
          venue: "kraken",
          venue_pair: "XBT/USD",
          interval: "1h",
          latest_close_time: "2020-01-01T00:00:00Z",
          last_retrieved_at: "2020-01-01T00:01:00Z",
          candle_count: 12,
        },
      ],
      recent_failed_runs: [
        {
          id: "failed-run",
          venue: "kraken",
          venue_pair: "XBT/USD",
          interval: "1h",
          started_at: "2020-01-01T00:00:00Z",
          error_message: "Temporary venue outage",
          diagnostics: [],
        },
      ],
    });
    const view = await renderDashboard();
    try {
      expect(view.container.textContent).toContain("STALE");
      expect(view.container.textContent).toContain("Temporary venue outage");
      expect(view.container.textContent).toContain("1 recent failure");
    } finally {
      await view.unmount();
    }
  });
});
