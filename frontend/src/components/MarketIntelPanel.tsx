import { useCallback, useEffect, useMemo, useState } from "react";
import { Activity, ExternalLink, Gauge, Globe, Newspaper, RefreshCw, Search, TrendingDown, TrendingUp, Users, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { cn } from "@/lib/utils";
import { getJson, postJson, type IntelHistoryRow, type IntelPayload } from "@/lib/api";

const CATEGORIES = ["All", "Fed & Rates", "Macro & Economy", "Indices & Tech", "Geopolitics & Energy"] as const;
const POLARITIES = ["All", "Bullish", "Neutral", "Bearish"] as const;

function formatCompactUsd(value: number) {
  if (value >= 1_000_000) return `$${(value / 1_000_000).toFixed(1)}M`;
  if (value >= 1_000) return `$${(value / 1_000).toFixed(0)}K`;
  return `$${value.toFixed(0)}`;
}

function sentimentTone(label?: string | null) {
  if (label === "Bullish") return "text-emerald-400 border-emerald-400/30 bg-emerald-400/10";
  if (label === "Bearish") return "text-rose-400 border-rose-400/30 bg-rose-400/10";
  return "text-slate-300 border-slate-700 bg-slate-800/70";
}

function sourceDot(status: string) {
  if (status === "ok") return "bg-emerald-400";
  if (status === "partial") return "bg-amber-400";
  return "bg-rose-400";
}

export function MarketIntelPanel({
  onSnapshotLoaded,
}: {
  onSnapshotLoaded?: (intel: IntelPayload) => void;
}) {
  const [intel, setIntel] = useState<IntelPayload | null>(null);
  const [history, setHistory] = useState<IntelHistoryRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState("");
  const [category, setCategory] = useState<string>("All");
  const [polarity, setPolarity] = useState<string>("All");
  const [query, setQuery] = useState("");

  const loadHistory = useCallback(async () => {
    try {
      const res = await getJson<{ rows: IntelHistoryRow[] }>("/api/v1/intel/history?limit=15");
      setHistory(res.rows);
    } catch {
      // Non-critical sidebar history
    }
  }, []);

  const loadIntel = useCallback(async (forceRefresh = false) => {
    setError("");
    if (forceRefresh) setRefreshing(true);
    else setLoading(true);
    try {
      const data = forceRefresh
        ? await postJson<IntelPayload>("/api/v1/intel/refresh")
        : await getJson<IntelPayload>("/api/v1/intel");
      setIntel(data);
      onSnapshotLoaded?.(data);
      await loadHistory();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, [loadHistory, onSnapshotLoaded]);

  useEffect(() => {
    loadIntel(false);
  }, [loadIntel]);

  const filteredHeadlines = useMemo(() => {
    const rows = intel?.headlines ?? [];
    const q = query.trim().toLowerCase();
    return rows.filter((item) => {
      if (category !== "All" && item.category !== category) return false;
      if (polarity !== "All" && item.sentiment_label !== polarity) return false;
      if (q && !`${item.title} ${item.summary} ${item.source} ${item.category}`.toLowerCase().includes(q)) {
        return false;
      }
      return true;
    });
  }, [intel, category, polarity, query]);

  const summary = intel?.summary;
  const gaugePct = summary ? Math.round(((summary.overall_sentiment + 1) / 2) * 100) : 50;

  return (
    <div className="space-y-5">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="mb-2 flex items-center gap-2 text-[11px] font-semibold uppercase tracking-[.2em] text-amber-400">
            <span className="h-1.5 w-1.5 rounded-full bg-amber-400" /> Market intelligence
          </div>
          <h1 className="text-2xl font-semibold tracking-tight text-white md:text-3xl">Market Intel &amp; Sentiment</h1>
          <p className="mt-2 text-sm text-slate-400">
            {intel
              ? `Updated ${intel.generated_et} · ${intel.stale ? "Offline fallback snapshot" : intel.cached ? "Cached snapshot (15m TTL)" : "Live fetch"}`
              : "Cross-asset macro tape, Polymarket probabilities, RSS & Yahoo headlines, and StockTwits crowd read."}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="secondary"
            size="sm"
            disabled={refreshing || loading}
            onClick={() => loadIntel(true)}
          >
            <RefreshCw size={13} className={cn((refreshing || loading) && "animate-spin")} />
            {refreshing ? "Refreshing…" : "Refresh feeds"}
          </Button>
          <div className="rounded-md border border-slate-800 bg-slate-900 px-3 py-2 text-xs text-slate-400">
            Times shown in <span className="font-medium text-slate-200">New York (ET)</span>
          </div>
        </div>
      </header>

      {error && (
        <div role="alert" className="rounded-lg border border-rose-800 bg-rose-950/30 p-3 text-sm text-rose-300">
          {error}
        </div>
      )}

      {/* KPI Summary Row */}
      <section className="grid grid-cols-2 gap-3 xl:grid-cols-4">
        <Card className="p-4">
          <div className="flex items-center justify-between text-xs font-medium uppercase tracking-[.13em] text-slate-500">
            <span>Composite sentiment</span>
            <Gauge size={16} className="text-slate-500" />
          </div>
          <div className="mt-2.5 flex items-baseline justify-between gap-2">
            <span className={cn(
              "text-2xl font-semibold tracking-tight",
              summary?.sentiment_label === "Bullish" && "text-emerald-400",
              summary?.sentiment_label === "Bearish" && "text-rose-400",
              (!summary || summary.sentiment_label === "Neutral") && "text-slate-100",
            )}>
              {summary ? summary.sentiment_label : "—"}
            </span>
            <span className="text-xs font-medium tabular-nums text-slate-400">
              {summary ? `${summary.overall_sentiment >= 0 ? "+" : ""}${summary.overall_sentiment.toFixed(2)}` : ""}
            </span>
          </div>
          <div className="mt-3 h-1.5 w-full overflow-hidden rounded-full bg-slate-800">
            <div
              className="h-full rounded-full bg-gradient-to-r from-rose-500 via-amber-400 to-emerald-400 transition-all"
              style={{ width: `${gaugePct}%` }}
            />
          </div>
        </Card>

        <Card className="p-4">
          <div className="flex items-center justify-between text-xs font-medium uppercase tracking-[.13em] text-slate-500">
            <span>VIX regime</span>
            <Activity size={16} className="text-slate-500" />
          </div>
          <div className="mt-2.5 text-2xl font-semibold tabular-nums text-slate-100">
            {summary?.vix_level != null ? summary.vix_level.toFixed(2) : "—"}
          </div>
          <div className="mt-1.5 text-xs text-slate-400">{summary?.vix_regime ?? "Waiting for quote"}</div>
        </Card>

        <Card className="p-4">
          <div className="flex items-center justify-between text-xs font-medium uppercase tracking-[.13em] text-slate-500">
            <span>ES / NQ Futures</span>
            {summary?.futures_avg_change_pct != null && summary.futures_avg_change_pct < 0
              ? <TrendingDown size={16} className="text-rose-400" />
              : <TrendingUp size={16} className="text-emerald-400" />}
          </div>
          <div className={cn(
            "mt-2.5 text-2xl font-semibold tabular-nums",
            summary?.futures_avg_change_pct == null
              ? "text-slate-100"
              : summary.futures_avg_change_pct >= 0
                ? "text-emerald-400"
                : "text-rose-400",
          )}>
            {summary?.futures_avg_change_pct != null
              ? `${summary.futures_avg_change_pct >= 0 ? "+" : ""}${summary.futures_avg_change_pct.toFixed(2)}%`
              : "—"}
          </div>
          <div className="mt-1.5 text-xs text-slate-400">Average daily index futures move</div>
        </Card>

        <Card className="p-4">
          <div className="flex items-center justify-between text-xs font-medium uppercase tracking-[.13em] text-slate-500">
            <span>Headline mix</span>
            <Newspaper size={16} className="text-slate-500" />
          </div>
          <div className="mt-2.5 text-2xl font-semibold tabular-nums text-slate-100">
            {summary ? `${summary.headline_count}` : "—"}
          </div>
          <div className="mt-1.5 flex items-center gap-2 text-xs tabular-nums">
            <span className="text-emerald-400">{summary?.bullish_headlines ?? 0} Bull</span>
            <span className="text-slate-500">· {summary?.neutral_headlines ?? 0} Neut</span>
            <span className="text-rose-400">· {summary?.bearish_headlines ?? 0} Bear</span>
          </div>
        </Card>
      </section>

      {/* Cross-asset ticker strip */}
      <Card className="p-4">
        <div className="mb-3 flex items-center justify-between">
          <h2 className="text-xs font-semibold uppercase tracking-[.16em] text-slate-400">Cross-Asset Macro Tape</h2>
          <span className="text-[11px] text-slate-500">Daily close / live snapshot</span>
        </div>
        {intel?.pulse.length ? (
          <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-5 xl:grid-cols-9">
            {intel.pulse.map((item) => {
              const up = item.change_pct >= 0;
              return (
                <div key={item.symbol} className="rounded-lg border border-slate-800/90 bg-slate-900/60 px-3 py-2.5">
                  <div className="flex items-center justify-between gap-1 text-[11px]">
                    <span className="font-semibold text-slate-200">{item.symbol}</span>
                    <span className={cn("font-medium tabular-nums", up ? "text-emerald-400" : "text-rose-400")}>
                      {up ? "+" : ""}{item.change_pct.toFixed(2)}%
                    </span>
                  </div>
                  <div className="mt-1 text-sm font-semibold tabular-nums text-white">{item.price.toLocaleString()}</div>
                  <div className="mt-0.5 truncate text-[10px] text-slate-500">{item.label}</div>
                </div>
              );
            })}
          </div>
        ) : (
          <p className="text-sm text-slate-500">{loading ? "Loading cross-asset quotes…" : "Cross-asset quotes unavailable right now."}</p>
        )}
      </Card>

      {/* Main 2-column feeds */}
      <section className="grid min-w-0 gap-5 xl:grid-cols-[minmax(0,1fr)_390px]">
        {/* Headlines Feed */}
        <Card className="min-w-0 overflow-hidden">
          <div className="space-y-3 border-b border-slate-800 px-5 py-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="font-semibold text-white">Curated Headlines &amp; Sentiment</h2>
                <p className="mt-0.5 text-xs text-slate-500">
                  Yahoo Finance symbol + macro search, Federal Reserve, MarketWatch &amp; CNBC RSS ({filteredHeadlines.length} shown)
                </p>
              </div>
              <label className="flex items-center gap-2 rounded-md border border-slate-800 bg-slate-900/80 px-2.5 py-1.5 text-slate-500 focus-within:border-amber-400/50">
                <Search size={13} />
                <input
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="Filter headlines…"
                  className="w-44 bg-transparent text-xs text-slate-200 outline-none placeholder:text-slate-600"
                />
                {query && (
                  <button type="button" onClick={() => setQuery("")} className="text-slate-500 hover:text-slate-200">
                    <X size={12} />
                  </button>
                )}
              </label>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap gap-1.5">
                {CATEGORIES.map((cat) => (
                  <button
                    key={cat}
                    type="button"
                    onClick={() => setCategory(cat)}
                    className={cn(
                      "rounded-md border px-2.5 py-1 text-[11px] font-medium transition-colors",
                      category === cat
                        ? "border-amber-400/40 bg-amber-400/15 text-amber-200"
                        : "border-slate-800 bg-slate-900/60 text-slate-400 hover:text-slate-200",
                    )}
                  >
                    {cat}
                  </button>
                ))}
              </div>
              <div className="flex rounded-md border border-slate-800 bg-slate-900/70 p-0.5 text-[11px]">
                {POLARITIES.map((pol) => (
                  <button
                    key={pol}
                    type="button"
                    onClick={() => setPolarity(pol)}
                    className={cn(
                      "rounded px-2 py-0.5 font-medium transition-colors",
                      polarity === pol ? "bg-slate-800 text-white" : "text-slate-500 hover:text-slate-300",
                    )}
                  >
                    {pol}
                  </button>
                ))}
              </div>
            </div>
          </div>

          <div className="max-h-[760px] divide-y divide-slate-800/70 overflow-y-auto">
            {loading && !intel && (
              <div className="p-8 text-center text-sm text-slate-500">Fetching headlines &amp; scoring sentiment…</div>
            )}
            {!loading && filteredHeadlines.length === 0 && (
              <div className="p-8 text-center text-sm text-slate-500">No headlines match the active filters.</div>
            )}
            {filteredHeadlines.map((item, idx) => (
              <article key={`${item.title}-${idx}`} className="px-5 py-4 transition-colors hover:bg-slate-800/30">
                <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="rounded bg-slate-800 px-2 py-0.5 font-medium text-slate-300">{item.source}</span>
                    <span className="rounded border border-slate-800 px-2 py-0.5 text-slate-400">{item.category}</span>
                    <span className="text-slate-500">{item.published_et}</span>
                  </div>
                  <span className={cn("rounded border px-2 py-0.5 font-medium tabular-nums", sentimentTone(item.sentiment_label))}>
                    {item.sentiment_label} ({item.sentiment >= 0 ? "+" : ""}{item.sentiment.toFixed(2)})
                  </span>
                </div>

                {item.link ? (
                  <a
                    href={item.link}
                    target="_blank"
                    rel="noreferrer"
                    className="mt-2 inline-flex items-start gap-1.5 text-sm font-medium leading-snug text-slate-100 hover:text-amber-300"
                  >
                    <span>{item.title}</span>
                    <ExternalLink size={12} className="mt-1 shrink-0 opacity-60" />
                  </a>
                ) : (
                  <h3 className="mt-2 text-sm font-medium leading-snug text-slate-100">{item.title}</h3>
                )}

                {item.summary && (
                  <p className="mt-1.5 line-clamp-2 text-xs leading-relaxed text-slate-400">{item.summary}</p>
                )}
              </article>
            ))}
          </div>
        </Card>

        {/* Right Column: Polymarket + StockTwits + Sources + History */}
        <div className="space-y-5">
          <Card className="p-5">
            <div className="mb-3 flex items-center justify-between">
              <div className="flex items-center gap-2 text-[11px] font-semibold uppercase tracking-[.16em] text-slate-400">
                <Globe size={14} className="text-amber-300" />
                <span>Polymarket Macro Odds</span>
              </div>
              <span className="text-[11px] text-slate-500">Real-money probabilities</span>
            </div>
            {intel?.polymarket.length ? (
              <div className="space-y-3">
                {intel.polymarket.map((mkt, idx) => (
                  <div key={`${mkt.title}-${idx}`} className="rounded-lg border border-slate-800/90 bg-slate-900/60 p-3">
                    <div className="flex items-start justify-between gap-2">
                      <a
                        href={mkt.url}
                        target="_blank"
                        rel="noreferrer"
                        className="text-xs font-medium leading-snug text-slate-200 hover:text-amber-300"
                      >
                        {mkt.title}
                      </a>
                      <span className="shrink-0 text-sm font-semibold tabular-nums text-amber-300">
                        {mkt.probability.toFixed(1)}%
                      </span>
                    </div>
                    <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-slate-800">
                      <div
                        className="h-full rounded-full bg-amber-400"
                        style={{ width: `${Math.max(2, Math.min(100, mkt.probability))}%` }}
                      />
                    </div>
                    <div className="mt-2 flex items-center justify-between text-[11px] text-slate-500 tabular-nums">
                      <span>{mkt.outcome} · Vol {formatCompactUsd(mkt.volume_usd)}</span>
                      <span>
                        {mkt.one_week_change_pct != null && (
                          <span className={cn("mr-2", mkt.one_week_change_pct >= 0 ? "text-emerald-400" : "text-rose-400")}>
                            1w {mkt.one_week_change_pct >= 0 ? "+" : ""}{mkt.one_week_change_pct.toFixed(1)}%
                          </span>
                        )}
                        {mkt.end_date}
                      </span>
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <p className="text-xs leading-relaxed text-slate-500">
                Polymarket odds unavailable right now (feed offline or filtered).
              </p>
            )}
          </Card>

          <Card className="p-5">
            <div className="mb-3 flex items-center justify-between">
              <div className="flex items-center gap-2 text-[11px] font-semibold uppercase tracking-[.16em] text-slate-400">
                <Users size={14} className="text-slate-400" />
                <span>StockTwits Crowd</span>
              </div>
              <span className="text-[11px] text-slate-500">SPY / QQQ retail tags</span>
            </div>
            {intel?.social.length ? (
              <div className="space-y-3">
                {intel.social.map((stream) => (
                  <div key={stream.symbol} className="rounded-lg border border-slate-800/90 bg-slate-900/60 p-3">
                    <div className="flex items-center justify-between text-xs">
                      <span className="font-semibold text-white">{stream.symbol}</span>
                      <span className="tabular-nums text-slate-400">
                        {stream.bullish} Bull / {stream.bearish} Bear
                        {stream.bullish_pct != null ? ` (${stream.bullish_pct.toFixed(0)}% Bull)` : ""}
                      </span>
                    </div>
                    {stream.bullish_pct != null && (
                      <div className="mt-2 flex h-1.5 overflow-hidden rounded-full bg-rose-500/60">
                        <div className="bg-emerald-400" style={{ width: `${stream.bullish_pct}%` }} />
                      </div>
                    )}
                    {stream.samples.length > 0 && (
                      <div className="mt-2.5 space-y-1.5">
                        {stream.samples.map((msg, i) => (
                          <p key={i} className="line-clamp-2 text-[11px] leading-snug text-slate-400">
                            <span className={cn("mr-1.5 font-medium", msg.sentiment === "Bullish" ? "text-emerald-400" : msg.sentiment === "Bearish" ? "text-rose-400" : "text-slate-500")}>
                              [{msg.sentiment}]
                            </span>
                            {msg.body}
                          </p>
                        ))}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            ) : (
              <p className="text-xs leading-relaxed text-slate-500">
                StockTwits crowd stream unavailable right now (degraded gracefully).
              </p>
            )}
          </Card>

          <Card className="p-5">
            <div className="mb-3 text-[11px] font-semibold uppercase tracking-[.16em] text-slate-400">
              Feed Status &amp; Snapshot Log
            </div>
            <div className="space-y-2">
              {(intel?.sources ?? []).map((src) => (
                <div key={src.name} className="flex items-center justify-between gap-2 text-xs">
                  <span className="flex items-center gap-2 text-slate-300">
                    <span className={cn("h-2 w-2 rounded-full", sourceDot(src.status))} />
                    {src.name}
                  </span>
                  <span className="truncate text-[11px] text-slate-500">{src.detail}</span>
                </div>
              ))}
            </div>

            {history.length > 0 && (
              <div className="mt-4 border-t border-slate-800 pt-3">
                <div className="mb-2 text-[11px] font-medium text-slate-400">Recent Saved Snapshots (SQLite)</div>
                <div className="max-h-40 space-y-1.5 overflow-y-auto pr-1">
                  {history.map((snap) => (
                    <div key={snap.id} className="flex items-center justify-between rounded bg-slate-900/60 px-2.5 py-1.5 text-[11px] tabular-nums">
                      <span className="text-slate-400">{snap.session_date_et}</span>
                      <span className={cn(
                        "font-medium",
                        snap.sentiment_label === "Bullish" && "text-emerald-400",
                        snap.sentiment_label === "Bearish" && "text-rose-400",
                        (!snap.sentiment_label || snap.sentiment_label === "Neutral") && "text-slate-300",
                      )}>
                        {snap.sentiment_label ?? "—"} ({snap.overall_sentiment != null ? snap.overall_sentiment.toFixed(2) : "—"})
                      </span>
                      <span className="text-slate-500">VIX {snap.vix_level != null ? snap.vix_level.toFixed(1) : "—"}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </Card>
        </div>
      </section>
    </div>
  );
}
