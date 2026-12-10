import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ScenarioHorizon, ScenarioOutlook } from "@/lib/api";
import ScenarioOutlookPage from "./scenario-outlook";

const apiMocks = vi.hoisted(() => ({
  getLatestScenarioOutlook: vi.fn(),
}));

vi.mock("@/lib/api", () => ({ apiClient: apiMocks }));

function makeHorizon(
  horizon: ScenarioHorizon["horizon"],
  status: ScenarioHorizon["status"],
): ScenarioHorizon {
  const scenario = {
    price_range: { low: "85000", high: "95000" },
    return_range_pct: { low: "-5.55", high: "5.55" },
    drivers: [],
    assumptions: ["Volatility-scaled range, not a probability."],
    invalidation: "A confirmed support break invalidates this case.",
    uncertainty: "Price can move beyond the scenario range.",
  };
  return {
    horizon,
    status,
    start_price: status === "AVAILABLE" ? "90000" : null,
    as_of: "2026-12-10T12:00:00Z",
    evidence: [],
    broad_market_context: null,
    bull: status === "AVAILABLE" ? scenario : null,
    base: status === "AVAILABLE" ? scenario : null,
    bear: status === "AVAILABLE" ? scenario : null,
    uncertainty_treatment: `${horizon} uncertainty treatment.`,
    reasons: status === "AVAILABLE" ? [] : ["Not enough horizon-specific evidence."],
  };
}

const outlook: ScenarioOutlook = {
  id: "outlook-1",
  asset_id: "bitcoin",
  asset_symbol: "BTC",
  as_of: "2026-12-10T12:00:00Z",
  generated_at: "2026-12-10T12:01:00Z",
  strategy_version: "volatility-scenarios-v1",
  input_snapshot: {},
  horizons: [
    makeHorizon("1w", "AVAILABLE"),
    makeHorizon("1m", "INSUFFICIENT_EVIDENCE"),
    makeHorizon("1y", "INSUFFICIENT_EVIDENCE"),
  ],
};

async function renderPage(): Promise<{ container: HTMLDivElement; unmount: () => Promise<void> }> {
  const container = document.createElement("div");
  document.body.append(container);
  const root = createRoot(container);
  await act(async () => {
    root.render(<ScenarioOutlookPage />);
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

describe("scenario outlook page", () => {
  it("renders price ranges and explicit evidence gaps per horizon", async () => {
    apiMocks.getLatestScenarioOutlook.mockResolvedValue(outlook);
    const view = await renderPage();
    try {
      expect(view.container.textContent).toContain("BTC outlook");
      expect(view.container.textContent).toContain("85,000 – 95,000");
      expect(view.container.textContent).toContain("INSUFFICIENT_EVIDENCE");
      expect(view.container.textContent).toContain("Not enough horizon-specific evidence.");
    } finally {
      await view.unmount();
    }
  });

  it("shows a missing outlook as an explicit error", async () => {
    apiMocks.getLatestScenarioOutlook.mockRejectedValue(
      new Error("No scenario outlook has been generated."),
    );
    const view = await renderPage();
    try {
      expect(view.container.textContent).toContain("No scenario outlook has been generated.");
    } finally {
      await view.unmount();
    }
  });
});
