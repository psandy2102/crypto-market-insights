import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { PerformanceReport } from "@/lib/api";
import PerformancePage from "./performance";

const apiMocks = vi.hoisted(() => ({
  getPerformanceReport: vi.fn(),
  evaluatePerformance: vi.fn(),
  getLatestWalkForwardReport: vi.fn(),
  runWalkForwardBacktest: vi.fn(),
}));

vi.mock("@/lib/api", () => ({ apiClient: apiMocks }));

const report: PerformanceReport = {
  generated_at: "2026-12-11T12:00:00Z",
  sample_size: 4,
  trade_sample_size: 2,
  pending_count: 1,
  insufficient_data_count: 1,
  abstention_count: 2,
  outcome_coverage_pct: "80",
  abstention_pct: "50",
  expectancy_after_costs_pct: "1.25",
  baseline_buy_hold_after_costs_pct: "0.75",
  average_favourable_excursion_pct: "3.2",
  average_adverse_excursion_pct: "-2.1",
  worst_drawdown_pct: "-4.5",
  minimum_sample_size: 30,
  insufficient_sample: true,
  limitations: ["Only 2 completed trade outcomes; at least 30 are required."],
  evaluations: [],
};

async function renderPage(): Promise<{ container: HTMLDivElement; unmount: () => Promise<void> }> {
  const container = document.createElement("div");
  document.body.append(container);
  const root = createRoot(container);
  await act(async () => {
    root.render(<PerformancePage />);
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
  apiMocks.getLatestWalkForwardReport.mockRejectedValue(
    new Error("No walk-forward report is available."),
  );
});

afterEach(() => {
  Reflect.deleteProperty(globalThis, "IS_REACT_ACT_ENVIRONMENT");
});

describe("historical performance page", () => {
  it("shows sample size, baseline, costs context, and small-sample limitations", async () => {
    apiMocks.getPerformanceReport.mockResolvedValue(report);
    const view = await renderPage();
    try {
      expect(view.container.textContent).toContain("4 completed outcomes");
      expect(view.container.textContent).toContain("2 directional trade outcomes");
      expect(view.container.textContent).toContain("+1.25%");
      expect(view.container.textContent).toContain("+0.75%");
      expect(view.container.textContent).toContain("Insufficient sample");
      expect(view.container.textContent).toContain("30 completed trade outcomes");
      expect(view.container.textContent).toContain("No backtest report exists yet");
    } finally {
      await view.unmount();
    }
  });

  it("shows how to capture a call when the ledger has no completed outcomes", async () => {
    apiMocks.getPerformanceReport.mockResolvedValue({ ...report, sample_size: 0 });
    const view = await renderPage();
    try {
      expect(view.container.textContent).toContain("No evaluated calls yet");
      expect(view.container.textContent).toContain("POST /api/v1/performance/snapshots");
    } finally {
      await view.unmount();
    }
  });

  it("runs a walk-forward backtest from the performance page", async () => {
    apiMocks.getPerformanceReport.mockResolvedValue(report);
    apiMocks.runWalkForwardBacktest.mockResolvedValue({
      folds: [],
      calibration: [],
      total_calls: 0,
      eligible_test_trades: 0,
      insufficient_sample: true,
      limitations: [],
      test_coverage_pct: null,
      test_no_trade_frequency_pct: null,
      test_expectancy_after_costs_pct: null,
      test_btc_buy_hold_expectancy_pct: null,
      test_equal_weight_watchlist_expectancy_pct: null,
      test_simple_trend_expectancy_pct: null,
    });
    const view = await renderPage();
    try {
      const button = [...view.container.querySelectorAll("button")].find((item) =>
        item.textContent?.includes("Run backtest"),
      );
      expect(button).toBeDefined();
      await act(async () => {
        button?.click();
        await new Promise((resolve) => setTimeout(resolve, 0));
      });
      expect(apiMocks.runWalkForwardBacktest).toHaveBeenCalledOnce();
      expect(view.container.textContent).toContain("0 folds");
    } finally {
      await view.unmount();
    }
  });
});
