export type Amount = string | number | null;
export interface ManagementAmendment {
  id: string;
  decision: "RETAIN" | "EXIT_REVIEW" | "FOLLOW_FROZEN";
  purpose: string;
  horizon: string;
  stop: Amount;
  stop_basis: "PRICE" | "COMPLETED_CLOSE" | "NONE";
  exit_policy: "REVIEW" | "FIXED_TARGET" | "FOLLOW_FROZEN";
  target: Amount;
  review_at: string;
  effective_at?: string;
  created_at: string;
  reason: string;
  acknowledge_policy_exception?: boolean;
  policy_exception?: boolean;
}
export interface Holding {
  account_id: string;
  account_name: string;
  security_id: string;
  symbol: string;
  name: string;
  quantity: string;
  average_cost: Amount;
  price: Amount;
  price_session: string | null;
  price_as_of: string | null;
  currency: string;
  account_currency: string;
  market_value: Amount;
  unrealized: Amount;
  allocation: Amount;
  stale: boolean;
  sleeve: string;
  asset_class: string;
  source_url: string;
  plan: Record<string, unknown> | null;
  risk_status?: string;
  management_state?: {
    status: string;
    stop: Amount;
    stop_trigger_basis: string;
    target: Amount;
    target_is_exit: boolean;
    triggers: string[];
    requires_resolution: boolean;
    ambiguity: string[];
    overridden: boolean;
    review_required?: boolean;
    reasons?: string[];
    review_at?: string | null;
    review_id?: string;
    lifecycle_key?: string;
    plan_id?: string | null;
    frozen_stop?: Amount;
    frozen_stop_basis?: string;
    frozen_target?: Amount;
    frozen_target_is_exit?: boolean;
    current_amendment?: ManagementAmendment | null;
    note: string;
    latest_human_decision: {
      action: string;
      status: string;
      reason: string;
      decided_at: string;
    } | null;
  };
}
export interface Account {
  account_id: string;
  account_name: string;
  account_type: string;
  broker: string;
  strategy_profile: string;
  fractional_shares: boolean;
  execution_fee_rate?: Amount;
  currency: string;
  cash: Amount;
  cash_verified: boolean;
  market_value: Amount;
  reporting_value: Amount;
  invested: Amount;
  unrealized: Amount;
  confirmed_at: string | null;
  confirmed_equity: Amount;
  confirmed_equity_as_of?: string | null;
  last_reported_equity?: Amount;
  last_reported_equity_as_of?: string | null;
  orders_verified?: boolean;
  order_verification_as_of?: string | null;
  holdings: Holding[];
  warnings: string[];
  source: string | null;
  history_complete: boolean;
  performance: Performance;
}
export interface Performance {
  measurement_health?: {
    status: string;
    method?: string;
    reason?: string;
    missing_history_symbols?: string[];
    next_step?: string;
    observed_complete_marks?: number;
    historical_complete_marks?: number;
    comparable_observed_marks?: number;
    latest_observed_at?: string | null;
    blockers?: string[];
    convention?: string;
  };
  observed_history?: { date: string; at: string; value: Amount; complete: boolean; comparable: boolean; in_measurement_window: boolean; blocking_reasons: string[] }[];
  valuation_method?: string;
  history: {
    date: string;
    value: Amount;
    complete: boolean;
    in_measurement_window?: boolean;
  }[];
  twr: Amount;
  reason: string;
  benchmark_symbol?: string;
  benchmark_name?: string;
  measurement_epoch?: string | null;
  from_date?: string | null;
  through_date?: string | null;
  from_at?: string | null;
  through_at?: string | null;
  benchmark_return?: Amount;
  excess_return?: Amount;
  starting_value?: Amount;
  ending_value?: Amount;
  net_external_flows?: Amount;
  broker_gain?: Amount;
  benchmark_value?: Amount;
  opportunity_gap?: Amount;
  after_direct_api_gap?: Amount;
  all_in_opportunity_gap?: Amount;
  observed_max_drawdown?: Amount;
  benchmark_observed_max_drawdown?: Amount;
  benchmark_method?: string;
  limitations?: string[];
  costs?: {
    from_at: string;
    through_at: string;
    account_api_usd: Amount;
    shared_api_usd: Amount;
    account_api_in_account_currency: Amount;
    unresolved_account_requests: number;
    unresolved_shared_requests: number;
    reason: string;
  } | null;
}
export interface PerformanceSummary {
  reason: string;
  api_cost_usd: Amount;
  unresolved_api_requests: number;
  cost_from_at: string;
  cost_through_at: string;
  cost_reason: string;
  decision_scorecard: {
    proposed_buy_actions: number;
    eligible_buy_actions: number;
    blocked_buy_actions: number;
    review_decisions: Record<string, number>;
    fills_recorded: number;
    saved_fill_records?: number;
    corrected_fill_records?: number;
    fills_linked_to_recommendation: number;
    reason: string;
  };
}
export interface Portfolio {
  accounts: Account[];
  holdings: Holding[];
  totals: Record<string, Amount>;
  reporting_currency: string;
  performance_summary?: PerformanceSummary;
  issues: {
    id: string;
    account_id: string | null;
    code: string;
    description: string;
  }[];
}
export interface Claim {
  text: string;
  source_url: string | null;
  inference: boolean;
}
export interface Proposal {
  readiness?: Readiness;
  thesis: string;
  priority?: string;
  strategy: string;
  setup?: string;
  supporting_evidence: Claim[];
  counterarguments: string[];
  risks: string[];
  entry_conditions: string;
  invalidation: string;
  profit_management?: string;
  holding_period: string;
  missing_information: string[];
  evidence_quality: string;
  research_status: string;
}
export interface Recommendation {
  remaining_quantity?: Amount;
  id: string;
  run_id: string | null;
  account_id: string;
  symbol: string;
  action: string;
  status: string;
  created_at: string;
  expires_at: string;
  proposal: Proposal;
  validation: {
    readiness?: Readiness;
    eligible: boolean;
    blockers: string[];
    quantity: Amount;
    entry: Amount;
    stop: Amount;
    target: Amount;
    capital_required: Amount;
    potential_loss: Amount;
    currency: string;
    account_currency: string;
  };
}
export interface Run {
  id: string;
  created_at: string;
  model: string;
  reasoning_effort: string;
  job_id?: string;
  sources?: SourceReference[];
  validity?: { by_account: Record<string, string>; strategy_current: boolean };
  context?: {
    source_registry?: SourceReference[];
    [key: string]: unknown;
  };
  result: {
    actions?: Array<
      Proposal & { ticker: string; action: string; account_id: string }
    >;
    summary: string;
    market_assessment: string;
    cash_plan: string;
    strategy_review: string;
    next_review: string;
    data_gaps: string[];
    watchlist_notes: Claim[];
  };
}
export interface SourceReference {
  source_id: string;
  source_url: string;
}
export interface ReadinessGroup {
  status: string;
  gaps: string[];
  public_coverage?: string;
  action_research_status?: string;
  quality?: string;
  review_at?: string | null;
}
export interface Readiness {
  overall: string;
  research: ReadinessGroup;
  account: ReadinessGroup;
  strategy: ReadinessGroup;
  execution: ReadinessGroup;
  management: ReadinessGroup;
  history: ReadinessGroup;
}
export interface Job {
  id: string;
  kind: string;
  status: string;
  progress: string;
  error: string | null;
  created_at: string;
  completed_at?: string | null;
  params: { account_id?: string | null; ai_requested?: boolean };
}
export interface Watch {
  id: string;
  symbol: string;
  name: string;
  currency: string;
  asset_class: string;
  reference: { price: Amount; stale: boolean; session: string };
  setup: {
    status: string;
    reason: string;
    data: Record<string, unknown>;
  } | null;
}
export interface Settings {
  model: string;
  reasoning_effort: string;
  monthly_budget: string;
  per_job_budget: string;
  web_search_calls: number;
  daily_enabled: boolean;
  automatic_ai: boolean;
  enforce_daily_budget?: boolean;
  post_market_hour: number;
  post_market_minute: number;
  universe: string[];
  core_symbols: string[];
  candidate_limit: number;
  reason: string;
  [key: string]: unknown;
}
export interface SourceHealth {
  checked_at: string;
  counts: Record<string, number>;
  sources: {
    security_id: string;
    symbol: string;
    feed: string;
    status: string;
    source_url: string;
    retrieved_at: string;
    last_success_at: string | null;
    latest_published_at?: string | null;
    publication_age_seconds?: number | null;
    publication_stale?: boolean;
    stale: boolean;
    error?: { type: string; category: string; http_status?: number };
  }[];
}
export interface ActivityRecord {
  id: string;
  account_id?: string;
  kind?: string;
  symbol?: string;
  quantity?: string;
  price?: string;
  amount?: string;
  currency?: string;
  executed_at?: string;
  created_at?: string;
  event?: string;
  data?: Record<string, unknown>;
  status?: string;
  as_of?: string;
  source?: string;
  reversed?: boolean;
  fee?: string;
  execution_price?: string | null;
  execution_currency?: string | null;
  fx_rate?: string | null;
  settlement_amount?: string | null;
  reference?: string | null;
  note?: string;
  correction_reason?: string | null;
  [key: string]: unknown;
}

export type Issue = Portfolio["issues"][number];
export interface BrokerOrder {
  id: string;
  account_id: string;
  intent_id: string | null;
  symbol: string;
  side: string;
  order_type: string;
  quantity: string;
  filled_quantity: string;
  remaining_quantity: string;
  status: string;
  limit_price: Amount;
  stop_price: Amount;
  broker_reference: string;
  placed_at: string;
  created_at: string;
  expires_at: string | null;
  reviewed_at: string;
}
export interface Intent {
  id: string;
  recommendation_id: string;
  quantity: string;
  side: string;
}
export interface Orders {
  orders: BrokerOrder[];
  intents: Intent[];
}
