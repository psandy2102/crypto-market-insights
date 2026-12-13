export type ApiHealth = {
  service: string;
  status: string;
};

export type RiskGateReason = {
  code: string;
  message: string;
};

export type RiskGateDecision = {
  id?: string;
  candidate_asset_id: string;
  strategy_version: string;
  outcome: "TRADE" | "NO_TRADE";
  approved: boolean;
  reasons: RiskGateReason[];
  evaluated_at: string;
  expires_at: string;
  post_cost_reward_risk: number | null;
};

export type LatestRiskDecisionResponse = RiskGateDecision & {
  risk_reasons?: RiskGateReason[];
};

export type NewsArticle = {
  id: string;
  canonical_url: string;
  title: string;
  publisher: string;
  language: string;
  published_at: string | null;
  retrieved_at: string;
  excerpt: string | null;
  title_fingerprint: string;
  source_count: number;
};

export type NewsFeedHealth = {
  feed_id: string;
  url: string;
  status: string;
  last_attempt_at: string;
  last_success_at: string | null;
  last_error: string | null;
  stale: boolean;
  stale_after_seconds: number;
};

export type NewsHealthResponse = {
  feeds: NewsFeedHealth[];
  recent_runs: unknown[];
};

export type Candle = {
  venue: string;
  venue_pair: string;
  base_symbol: string;
  quote_symbol: string;
  interval: string;
  open_time: string;
  close_time: string;
  open: string;
  high: string;
  low: string;
  close: string;
  volume: string;
  is_complete: boolean;
  source_timestamp: string;
  retrieved_at: string;
};

export type BriefSetup = {
  venue: string;
  market_pair: string;
  as_of: string;
  bias: "long" | "short" | "neutral";
  entry_zone: { low: string; high: string; trigger: string[] };
  invalidation: { price: string; reason: string };
  targets: { price: string; reason: string }[];
  fee_bps: string;
  slippage_bps: string;
  gross_reward_risk: string;
  post_cost_reward_risk: string;
  assumptions: string[];
  expires_at: string;
};

export type DailyBrief = {
  id: string;
  brief_date: string;
  asset_id: string;
  asset_symbol: string;
  venue: string;
  market_pair: string;
  as_of: string;
  published_at: string;
  outcome: "COIN_OF_THE_DAY" | "NO_TRADE";
  bias: "long" | "short" | "neutral";
  thesis: string;
  setup: BriefSetup | null;
  suppression_reasons: string[];
  input_snapshot: Record<string, unknown>;
  universe_run_id: string | null;
  risk_decision_id: string | null;
  strategy_version: string;
  model_identity: string | null;
  prompt_version: string | null;
};

export type ScenarioEvidence = {
  kind: string;
  description: string;
  source_ref: string;
  observed_at: string;
};

export type ScenarioRange = {
  low: string;
  high: string;
};

export type ScenarioBand = {
  price_range: ScenarioRange;
  return_range_pct: ScenarioRange;
  drivers: ScenarioEvidence[];
  assumptions: string[];
  invalidation: string;
  uncertainty: string;
};

export type ScenarioHorizon = {
  horizon: "1w" | "1m" | "1y";
  status: "AVAILABLE" | "INSUFFICIENT_EVIDENCE";
  start_price: string | null;
  as_of: string;
  evidence: ScenarioEvidence[];
  broad_market_context: {
    symbol: string;
    directional_score: string;
    observed_at: string;
  } | null;
  bull: ScenarioBand | null;
  base: ScenarioBand | null;
  bear: ScenarioBand | null;
  uncertainty_treatment: string;
  reasons: string[];
};

export type ScenarioOutlook = {
  id: string;
  asset_id: string;
  asset_symbol: string;
  as_of: string;
  generated_at: string;
  strategy_version: string;
  input_snapshot: Record<string, unknown>;
  horizons: ScenarioHorizon[];
};

export type PerformanceEvaluation = {
  id: string;
  call_id: string;
  asset_id?: string;
  asset_symbol?: string;
  decision?: "COIN_OF_THE_DAY" | "NO_TRADE";
  bias?: "long" | "short" | "neutral";
  strategy_version?: string;
  recorded_at?: string;
  status: "COMPLETE" | "INSUFFICIENT_DATA";
  evaluated_at: string;
  entry_at: string | null;
  exit_at: string | null;
  entry_price: string | null;
  exit_price: string | null;
  actual_entry_delay_minutes: string | null;
  actual_exit_delay_minutes: string | null;
  strategy_gross_return_pct: string | null;
  strategy_net_return_pct: string | null;
  baseline_buy_hold_net_return_pct: string | null;
  fee_cost_pct: string | null;
  spread_cost_pct: string | null;
  slippage_cost_pct: string | null;
  maximum_favourable_excursion_pct: string | null;
  maximum_adverse_excursion_pct: string | null;
  maximum_drawdown_pct: string | null;
  candle_count: number;
  candle_snapshot: Record<string, unknown>[];
  reason: string | null;
};

export type PerformanceReport = {
  generated_at: string;
  sample_size: number;
  trade_sample_size: number;
  pending_count: number;
  insufficient_data_count: number;
  abstention_count: number;
  outcome_coverage_pct: string | null;
  abstention_pct: string | null;
  expectancy_after_costs_pct: string | null;
  baseline_buy_hold_after_costs_pct: string | null;
  average_favourable_excursion_pct: string | null;
  average_adverse_excursion_pct: string | null;
  worst_drawdown_pct: string | null;
  minimum_sample_size: number;
  insufficient_sample: boolean;
  limitations: string[];
  evaluations: PerformanceEvaluation[];
};

export type BacktestPeriodMetrics = {
  start: string;
  end: string;
  calls: number;
  matured_calls: number;
  trade_calls: number;
  executed_trades: number;
  no_trade_calls: number;
  filtered_calls: number;
  coverage_pct: string | null;
  no_trade_frequency_pct: string | null;
  expectancy_after_costs_pct: string | null;
  directional_accuracy_pct: string | null;
};

export type BacktestCalibrationBucket = {
  score_range: string;
  sample_size: number;
  mean_score_pct: string;
  directional_accuracy_pct: string;
  limitations: string[];
};

export type WalkForwardFold = {
  fold: number;
  train: BacktestPeriodMetrics;
  validation: BacktestPeriodMetrics;
  test: BacktestPeriodMetrics;
  selected_score_threshold: string;
  threshold_tuning: string;
  calibration: BacktestCalibrationBucket[];
  cost_sensitivity: {
    base_cost_expectancy_pct: string | null;
    double_cost_expectancy_pct: string | null;
    triple_cost_expectancy_pct: string | null;
  };
  benchmarks: {
    btc_buy_hold_expectancy_pct: string | null;
    btc_buy_hold_coverage: number;
    equal_weight_watchlist_expectancy_pct: string | null;
    equal_weight_watchlist_coverage: number;
    simple_trend_expectancy_pct: string | null;
    simple_trend_coverage: number;
  };
};

export type WalkForwardReport = {
  id: string;
  generated_at: string;
  strategy_version: string;
  total_calls: number;
  complete_outcomes: number;
  eligible_test_trades: number;
  folds: WalkForwardFold[];
  test_expectancy_after_costs_pct: string | null;
  test_btc_buy_hold_expectancy_pct: string | null;
  test_equal_weight_watchlist_expectancy_pct: string | null;
  test_simple_trend_expectancy_pct: string | null;
  test_coverage_pct: string | null;
  test_no_trade_frequency_pct: string | null;
  calibration: BacktestCalibrationBucket[];
  insufficient_sample: boolean;
  limitations: string[];
};

export type DataHealthResponse = {
  providers: {
    venue: string;
    status: string;
    last_attempt_at: string;
    last_success_at: string | null;
    last_error: string | null;
    last_run_id: string;
  }[];
  freshness: {
    venue: string;
    venue_pair: string;
    interval: string;
    latest_close_time: string;
    last_retrieved_at: string;
    candle_count: number;
  }[];
  recent_failed_runs: {
    id: string;
    venue: string;
    venue_pair: string;
    interval: string;
    started_at: string;
    error_message: string | null;
    diagnostics: { code: string; severity: string; message: string }[];
  }[];
};

export type UniverseResponse = {
  run: {
    evaluated_at: string;
    venue: string;
    no_trade: boolean;
  };
  candidates: {
    provider_asset_id: string;
    canonical_asset_id: string;
    symbol: string;
    name: string;
    venue_pair: string | null;
    selected: boolean;
    selection_rank: number | null;
    exclusion_reasons: string[];
  }[];
  rankings: {
    provider_asset_id: string;
    canonical_asset_id: string;
    symbol: string;
    venue_pair: string;
    strategy_version: string;
    component_scores: Record<string, number> | null;
    total_score: number | null;
    rank: number | null;
    gate_failures: string[];
  }[];
};

export type ApiClient = {
  getHealth: () => Promise<ApiHealth>;
  getLatestBrief: () => Promise<DailyBrief>;
  getLatestScenarioOutlook: (assetId?: string) => Promise<ScenarioOutlook>;
  getPerformanceReport: () => Promise<PerformanceReport>;
  evaluatePerformance: () => Promise<PerformanceReport>;
  getLatestWalkForwardReport: () => Promise<WalkForwardReport>;
  runWalkForwardBacktest: () => Promise<WalkForwardReport>;
  getLatestRiskDecision: (candidateAssetId?: string) => Promise<LatestRiskDecisionResponse>;
  getNewsArticles: (limit?: number) => Promise<NewsArticle[]>;
  getNewsHealth: () => Promise<NewsHealthResponse>;
  getDataHealth: () => Promise<DataHealthResponse>;
  getLatestUniverse: (venue?: string) => Promise<UniverseResponse>;
  getCandles: (venue: string, venuePair: string, interval: string, limit?: number) => Promise<Candle[]>;
};

const apiBaseUrl = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";

async function getHealth(): Promise<ApiHealth> {
  const response = await fetch(`${apiBaseUrl}/health`);

  if (!response.ok) {
    throw new Error(`API health request failed with status ${response.status}`);
  }

  return response.json() as Promise<ApiHealth>;
}

async function getLatestRiskDecision(
  candidateAssetId?: string,
): Promise<LatestRiskDecisionResponse> {
  const params = new URLSearchParams();
  if (candidateAssetId) {
    params.set("candidate_asset_id", candidateAssetId);
  }
  const query = params.size > 0 ? `?${params.toString()}` : "";
  const response = await fetch(`${apiBaseUrl}/api/v1/risk-gates/latest${query}`);

  if (response.status === 404) {
    throw new Error("No published risk decision is available.");
  }
  if (!response.ok) {
    throw new Error(`Risk gate request failed with status ${response.status}`);
  }

  return response.json() as Promise<LatestRiskDecisionResponse>;
}

async function getLatestBrief(): Promise<DailyBrief> {
  const response = await fetch(`${apiBaseUrl}/api/v1/briefs/latest`);
  if (response.status === 404) throw new Error("No daily brief has been published.");
  if (!response.ok) throw new Error(`Daily brief request failed with status ${response.status}`);
  return response.json() as Promise<DailyBrief>;
}

async function getLatestScenarioOutlook(assetId?: string): Promise<ScenarioOutlook> {
  const params = new URLSearchParams();
  if (assetId) params.set("asset_id", assetId);
  const query = params.size > 0 ? `?${params.toString()}` : "";
  const response = await fetch(`${apiBaseUrl}/api/v1/outlooks/latest${query}`);
  if (response.status === 404) throw new Error("No scenario outlook has been generated.");
  if (!response.ok) {
    throw new Error(`Scenario outlook request failed with status ${response.status}`);
  }
  return response.json() as Promise<ScenarioOutlook>;
}

async function getPerformanceReport(): Promise<PerformanceReport> {
  const response = await fetch(`${apiBaseUrl}/api/v1/performance/report`);
  if (!response.ok) {
    throw new Error(`Performance report request failed with status ${response.status}`);
  }
  return response.json() as Promise<PerformanceReport>;
}

async function evaluatePerformance(): Promise<PerformanceReport> {
  const response = await fetch(`${apiBaseUrl}/api/v1/performance/evaluate`, { method: "POST" });
  if (!response.ok) {
    throw new Error(`Performance evaluation request failed with status ${response.status}`);
  }
  return response.json() as Promise<PerformanceReport>;
}

async function getLatestWalkForwardReport(): Promise<WalkForwardReport> {
  const response = await fetch(`${apiBaseUrl}/api/v1/backtests/walk-forward/latest`);
  if (response.status === 404) throw new Error("No walk-forward report is available.");
  if (!response.ok) {
    throw new Error(`Walk-forward report request failed with status ${response.status}`);
  }
  return response.json() as Promise<WalkForwardReport>;
}

async function runWalkForwardBacktest(): Promise<WalkForwardReport> {
  const response = await fetch(`${apiBaseUrl}/api/v1/backtests/walk-forward`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      train_days: 180,
      validation_days: 60,
      test_days: 60,
      step_days: 60,
      minimum_validation_trades: 5,
      btc_venue_pair: "XBT/USD",
      btc_asset_id: "bitcoin",
    }),
  });
  if (!response.ok) {
    throw new Error(`Walk-forward backtest request failed with status ${response.status}`);
  }
  return response.json() as Promise<WalkForwardReport>;
}

export const apiClient: ApiClient = {
  getHealth,
  getLatestBrief,
  getLatestScenarioOutlook,
  getPerformanceReport,
  evaluatePerformance,
  getLatestWalkForwardReport,
  runWalkForwardBacktest,
  getLatestRiskDecision,
  getNewsArticles: async (limit = 50) => {
    const response = await fetch(`${apiBaseUrl}/api/v1/news/articles?limit=${limit}`);
    if (!response.ok) throw new Error(`News articles request failed with status ${response.status}`);
    return response.json() as Promise<NewsArticle[]>;
  },
  getNewsHealth: async () => {
    const response = await fetch(`${apiBaseUrl}/api/v1/news/health`);
    if (!response.ok) throw new Error(`News health request failed with status ${response.status}`);
    return response.json() as Promise<NewsHealthResponse>;
  },
  getDataHealth: async () => {
    const response = await fetch(`${apiBaseUrl}/api/v1/data-health`);
    if (!response.ok) throw new Error(`Data health request failed with status ${response.status}`);
    return response.json() as Promise<DataHealthResponse>;
  },
  getLatestUniverse: async (venue) => {
    const query = venue ? `?venue=${encodeURIComponent(venue)}` : "";
    const response = await fetch(`${apiBaseUrl}/api/v1/universe/latest${query}`);
    if (response.status === 404) throw new Error("No universe snapshot is available.");
    if (!response.ok) throw new Error(`Universe request failed with status ${response.status}`);
    return response.json() as Promise<UniverseResponse>;
  },
  getCandles: async (venue, venuePair, interval, limit = 180) => {
    const params = new URLSearchParams({ venue, venue_pair: venuePair, interval, limit: String(limit) });
    const response = await fetch(`${apiBaseUrl}/api/v1/candles?${params.toString()}`);
    if (!response.ok) throw new Error(`Candles request failed with status ${response.status}`);
    return response.json() as Promise<Candle[]>;
  },
};
