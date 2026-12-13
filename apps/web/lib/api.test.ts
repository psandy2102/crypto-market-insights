import { afterEach, describe, expect, it, vi } from "vitest";
import { apiClient } from "./api";

describe("dashboard API client", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("requests stored candles with an exact venue, pair, interval, and bounded limit", async () => {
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
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => [candle],
    });
    vi.stubGlobal("fetch", fetchMock);

    await expect(apiClient.getCandles("kraken", "XBT/USD", "1h", 120)).resolves.toEqual([candle]);

    const requestUrl = new URL(fetchMock.mock.calls[0][0] as string);
    expect(requestUrl.pathname).toBe("/api/v1/candles");
    expect(requestUrl.searchParams.get("venue")).toBe("kraken");
    expect(requestUrl.searchParams.get("venue_pair")).toBe("XBT/USD");
    expect(requestUrl.searchParams.get("interval")).toBe("1h");
    expect(requestUrl.searchParams.get("limit")).toBe("120");
  });

  it("keeps a missing published brief as an explicit unavailable result", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ status: 404, ok: false }));

    await expect(apiClient.getLatestBrief()).rejects.toThrow("No daily brief has been published.");
  });

  it("requests the latest scenario outlook for an encoded asset id", async () => {
    const outlook = { asset_id: "asset/with space" };
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => outlook,
    });
    vi.stubGlobal("fetch", fetchMock);

    await expect(apiClient.getLatestScenarioOutlook("asset/with space")).resolves.toEqual(outlook);

    const requestUrl = new URL(fetchMock.mock.calls[0][0] as string);
    expect(requestUrl.pathname).toBe("/api/v1/outlooks/latest");
    expect(requestUrl.searchParams.get("asset_id")).toBe("asset/with space");
  });

  it("keeps a missing scenario outlook as an explicit unavailable result", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ status: 404, ok: false }));

    await expect(apiClient.getLatestScenarioOutlook()).rejects.toThrow(
      "No scenario outlook has been generated.",
    );
  });

  it("requests performance reports and evaluates matured calls with POST", async () => {
    const report = { sample_size: 0 };
    const fetchMock = vi.fn()
      .mockResolvedValueOnce({ ok: true, json: async () => report })
      .mockResolvedValueOnce({ ok: true, json: async () => report });
    vi.stubGlobal("fetch", fetchMock);

    await expect(apiClient.getPerformanceReport()).resolves.toEqual(report);
    await expect(apiClient.evaluatePerformance()).resolves.toEqual(report);

    expect(new URL(fetchMock.mock.calls[0][0] as string).pathname).toBe(
      "/api/v1/performance/report",
    );
    expect(fetchMock.mock.calls[1]).toEqual([
      "http://localhost:8000/api/v1/performance/evaluate",
      { method: "POST" },
    ]);
  });

  it("runs a walk-forward backtest with explicit chronological windows", async () => {
    const report = { folds: [] };
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => report,
    });
    vi.stubGlobal("fetch", fetchMock);

    await expect(apiClient.runWalkForwardBacktest()).resolves.toEqual(report);

    expect(fetchMock).toHaveBeenCalledWith(
      "http://localhost:8000/api/v1/backtests/walk-forward",
      expect.objectContaining({ method: "POST" }),
    );
    const body = JSON.parse(fetchMock.mock.calls[0][1].body as string) as {
      train_days: number;
      validation_days: number;
      test_days: number;
    };
    expect(body).toMatchObject({ train_days: 180, validation_days: 60, test_days: 60 });
  });
});
