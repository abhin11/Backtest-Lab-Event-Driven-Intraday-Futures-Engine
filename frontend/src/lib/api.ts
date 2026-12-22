export interface ExperimentRow {
  run_id: string;
  created_utc: string;
  name: string;
  strategy: string;
  source: string;
  net_profit: number | null;
  number_of_trades: number | null;
}

export interface Experiment {
  run_id: string;
  metrics: Record<string, number | null>;
  config: Record<string, unknown>;
  has_market_data: boolean;
  has_equity: boolean;
  has_chart_layers?: boolean;
}

export interface Trade {
  trade_number: number;
  entry_time: string;
  exit_time: string;
  direction: string;
  entry_price: number;
  exit_price: number;
  stop_loss: number | null;
  take_profit: number | null;
  quantity: number;
  net_pnl: number;
  exit_reason: string;
  [key: string]: unknown;
}

export interface Bar {
  bar_index: number;
  timestamp: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

export async function getJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  const response = await fetch(path, { signal });
  if (!response.ok) {
    const body = await response.json().catch(() => null) as { detail?: string } | null;
    throw new Error(body?.detail ?? `Request failed (${response.status})`);
  }
  return response.json() as Promise<T>;
}

export async function postJson<T>(path: string, payload?: unknown, signal?: AbortSignal): Promise<T> {
  const response = await fetch(path, {
    method: "POST",
    headers: payload === undefined ? undefined : { "Content-Type": "application/json" },
    body: payload === undefined ? undefined : JSON.stringify(payload),
    signal,
  });
  if (!response.ok) {
    const body = await response.json().catch(() => null) as { detail?: string } | null;
    throw new Error(body?.detail ?? `Request failed (${response.status})`);
  }
  return response.json() as Promise<T>;
}

export interface IntelPulseItem {
  symbol: string;
  label: string;
  group: string;
  price: number;
  prev_close: number;
  change: number;
  change_pct: number;
}

export interface IntelHeadline {
  title: string;
  summary: string;
  source: string;
  link: string;
  published_utc: string | null;
  published_et: string;
  category: string;
  tag: string;
  sentiment: number;
  sentiment_label: "Bullish" | "Neutral" | "Bearish";
}

export interface IntelPolymarketItem {
  title: string;
  event_title: string;
  outcome: string;
  probability: number;
  volume_usd: number;
  one_week_change_pct: number | null;
  end_date: string;
  url: string;
}

export interface IntelSocialItem {
  symbol: string;
  messages: number;
  bullish: number;
  bearish: number;
  bullish_pct: number | null;
  samples: Array<{ sentiment: string; body: string; created_at: string }>;
}

export interface IntelSourceStatus {
  name: string;
  status: "ok" | "partial" | "unavailable";
  count: number;
  detail: string;
}

export interface IntelPayload {
  schema_version: number;
  generated_utc: string;
  generated_et: string;
  session_date_et: string;
  cached: boolean;
  stale?: boolean;
  summary: {
    overall_sentiment: number;
    sentiment_label: "Bullish" | "Neutral" | "Bearish";
    headline_sentiment: number;
    headline_count: number;
    bullish_headlines: number;
    neutral_headlines: number;
    bearish_headlines: number;
    vix_level: number | null;
    vix_regime: string;
    futures_avg_change_pct: number | null;
    social_bullish_pct: number | null;
  };
  pulse: IntelPulseItem[];
  headlines: IntelHeadline[];
  polymarket: IntelPolymarketItem[];
  social: IntelSocialItem[];
  sources: IntelSourceStatus[];
}

export interface IntelHistoryRow {
  id: number;
  created_utc: string;
  session_date_et: string;
  overall_sentiment: number | null;
  sentiment_label: string | null;
  vix_level: number | null;
}

export interface AIProviderMeta {
  key: string;
  label: string;
  kind: "local" | "api" | "subscription_cli";
  default_base_url: string;
  default_model: string;
  requires_key: boolean;
  has_saved_key: boolean;
  masked_key: string;
  env_var: string | null;
  has_env_key: boolean;
  cli_available: boolean;
}

export interface AISettings {
  provider: string;
  model: string;
  base_url: string;
  temperature: number;
  providers: AIProviderMeta[];
}

export interface AIVerification {
  valid: boolean;
  error?: string | null;
  strategy_key?: string;
  label?: string;
  description?: string;
  smoke_trades?: number;
  yaml_valid?: boolean;
  strategy_class?: string;
}

export interface AIGenerateResponse {
  strategy_key: string;
  label: string;
  description: string;
  summary: string;
  python_code: string;
  yaml_config: string;
  verification: AIVerification;
  provider?: string;
  model?: string;
}

export interface SavedCustomStrategy {
  strategy_key: string;
  label: string;
  description: string;
  python_code: string;
  yaml_config: string;
  yaml_name: string | null;
}

export const experimentPath = (id: string) => `/api/v1/experiments/${encodeURIComponent(id)}`;

export function money(value: number | null | undefined) {
  return value == null ? "—" : new Intl.NumberFormat("en-US", {
    style: "currency", currency: "USD", maximumFractionDigits: 2,
  }).format(value);
}

export function percent(value: number | null | undefined) {
  return value == null ? "—" : `${(value * 100).toFixed(1)}%`;
}

export function formatTimezoneLabel(timeZone?: string | null): { long: string; short: string } {
  const tz = timeZone || "America/New_York";
  if (tz === "America/New_York") return { long: "New York (ET)", short: "ET" };
  if (tz === "Asia/Kolkata" || tz === "Asia/Calcutta") return { long: "India (IST)", short: "IST" };
  if (tz === "UTC") return { long: "UTC", short: "UTC" };
  const city = tz.split("/").pop()?.replaceAll("_", " ") || tz;
  return { long: city, short: city };
}

export function shortDate(value: string, timeZone = "America/New_York") {
  try {
    return new Intl.DateTimeFormat("en-US", {
      timeZone, month: "short", day: "numeric", year: "numeric",
      hour: "2-digit", minute: "2-digit", hourCycle: "h23",
    }).format(new Date(value));
  } catch {
    return new Intl.DateTimeFormat("en-US", {
      timeZone: "America/New_York", month: "short", day: "numeric", year: "numeric",
      hour: "2-digit", minute: "2-digit", hourCycle: "h23",
    }).format(new Date(value));
  }
}
