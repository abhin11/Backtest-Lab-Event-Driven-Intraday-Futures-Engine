import { useMemo, useState } from "react";
import {
  Activity,
  Bot,
  CandlestickChart,
  ChevronDown,
  ChevronUp,
  Copy,
  FlaskConical,
  GitCompareArrows,
  Newspaper,
  Plus,
  RefreshCw,
  Search,
  X,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { money, type ExperimentRow } from "@/lib/api";

export type WorkspaceMode = "backtester" | "ai" | "intel";
type RunFilter = "all" | "strategies" | "regime";

interface SidebarProps {
  workspace: WorkspaceMode;
  onWorkspaceChange: (mode: WorkspaceMode) => void;
  runs: ExperimentRow[];
  runTotal: number;
  activeRunId: string | null;
  hasExperiment: boolean;
  onSelectRun: (runId: string) => void;
  onRefresh: () => Promise<void> | void;
  onLoadOlder: () => Promise<void> | void;
  onNewBacktest: () => void;
  onCloneSetup: () => void;
  onOpenLab: () => void;
  onOpenCompare: () => void;
}

const UPPER_TOKENS = new Set(["orb", "vwap", "rsi", "ema", "sma", "atr", "bb", "ny"]);

function formatStrategyLabel(strategy: string) {
  return strategy
    .split("_")
    .filter(Boolean)
    .map((part) => (UPPER_TOKENS.has(part.toLowerCase()) ? part.toUpperCase() : part[0].toUpperCase() + part.slice(1)))
    .join(" ");
}

function formatSourceName(source: string) {
  if (!source) return "Dataset";
  const lower = source.toLowerCase();
  if (lower.startsWith("continuous-folder:")) return "Continuous MES";
  if (lower.startsWith("yfinance:")) return source.slice("yfinance:".length);
  const file = source.split(/[/\\]/).pop() ?? source;
  const cleaned = file.replace(/\.(Last\.txt|txt|csv|parquet|pq)$/i, "");
  if (cleaned.startsWith("NIFTY50")) return "NIFTY 50";
  if (cleaned.startsWith("MNQ")) return "MNQ";
  return cleaned.replaceAll("_", " ");
}

function parseCreatedUtc(createdUtc?: string): Date | null {
  if (!createdUtc) return null;
  const match = /^(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})Z$/.exec(createdUtc);
  if (!match) return null;
  const [, y, m, d, hh, mm, ss] = match;
  const date = new Date(Date.UTC(Number(y), Number(m) - 1, Number(d), Number(hh), Number(mm), Number(ss)));
  return Number.isNaN(date.getTime()) ? null : date;
}

function formatGroupDate(date: Date | null): string {
  if (!date) return "Earlier";
  const now = new Date();
  const fmt = (d: Date) =>
    new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", year: "numeric" }).format(d);
  const todayStr = fmt(now);
  const yesterday = new Date(now.getTime() - 86_400_000);
  const label = fmt(date);
  if (label === todayStr) return "Today";
  if (label === fmt(yesterday)) return "Yesterday";
  return label;
}

function formatRunClock(date: Date | null, fallback?: string): string {
  if (!date) return fallback?.slice(0, 8) ?? "";
  return new Intl.DateTimeFormat("en-US", {
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).format(date);
}

export function Sidebar({
  workspace,
  onWorkspaceChange,
  runs,
  runTotal,
  activeRunId,
  hasExperiment,
  onSelectRun,
  onRefresh,
  onLoadOlder,
  onNewBacktest,
  onCloneSetup,
  onOpenLab,
  onOpenCompare,
}: SidebarProps) {
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<RunFilter>("all");
  const [refreshing, setRefreshing] = useState(false);
  const [loadingOlder, setLoadingOlder] = useState(false);
  const [mobileExpanded, setMobileExpanded] = useState(false);

  const counts = useMemo(() => {
    let regime = 0;
    for (const run of runs) {
      if (run.strategy === "regime_analyzer") regime += 1;
    }
    return { all: runs.length, strategies: runs.length - regime, regime };
  }, [runs]);

  const visibleRuns = useMemo(() => {
    const q = query.trim().toLowerCase();
    return runs.filter((run) => {
      if (filter === "strategies" && run.strategy === "regime_analyzer") return false;
      if (filter === "regime" && run.strategy !== "regime_analyzer") return false;
      if (!q) return true;
      return `${run.name} ${run.strategy} ${run.source} ${run.created_utc} ${run.run_id}`.toLowerCase().includes(q);
    });
  }, [runs, filter, query]);

  const groupedRuns = useMemo(() => {
    const groups: Array<{ label: string; items: Array<{ run: ExperimentRow; parsedDate: Date | null }> }> = [];
    const indexByLabel = new Map<string, number>();
    for (const run of visibleRuns) {
      const parsedDate = parseCreatedUtc(run.created_utc);
      const label = formatGroupDate(parsedDate);
      const existingIdx = indexByLabel.get(label);
      if (existingIdx == null) {
        indexByLabel.set(label, groups.length);
        groups.push({ label, items: [{ run, parsedDate }] });
      } else {
        groups[existingIdx].items.push({ run, parsedDate });
      }
    }
    return groups;
  }, [visibleRuns]);

  async function handleRefresh() {
    setRefreshing(true);
    try {
      await onRefresh();
    } finally {
      setRefreshing(false);
    }
  }

  async function handleLoadOlder() {
    setLoadingOlder(true);
    try {
      await onLoadOlder();
    } finally {
      setLoadingOlder(false);
    }
  }

  return (
    <aside className="flex flex-col border-b border-white/[0.06] bg-[#0b111a] lg:sticky lg:top-0 lg:h-screen lg:w-[300px] lg:flex-none lg:border-b-0 lg:border-r">
      {/* Brand header */}
      <div className="flex shrink-0 items-center justify-between gap-2 px-4 pt-3.5 pb-2.5">
        <div className="flex min-w-0 items-center gap-2.5">
          <div className="grid h-8 w-8 shrink-0 place-items-center rounded-lg bg-amber-400/12 text-amber-300 ring-1 ring-amber-400/25">
            <CandlestickChart size={16} />
          </div>
          <div className="min-w-0">
            <div className="truncate text-[13.5px] font-semibold tracking-tight text-white">Backtest Lab</div>
            <div className="text-[10px] font-medium tracking-wider text-slate-500">TRADING KIT</div>
          </div>
        </div>
        <div className="flex items-center gap-0.5">
          <button
            type="button"
            title="Refresh experiments"
            aria-label="Refresh experiments"
            onClick={handleRefresh}
            className="grid h-7 w-7 place-items-center rounded-md text-slate-500 transition-colors hover:bg-white/[0.06] hover:text-slate-200"
          >
            <RefreshCw size={13} className={cn(refreshing && "animate-spin text-amber-300")} />
          </button>
          <button
            type="button"
            aria-label={mobileExpanded ? "Collapse sidebar" : "Expand sidebar"}
            onClick={() => setMobileExpanded((open) => !open)}
            className="grid h-7 w-7 place-items-center rounded-md text-slate-500 transition-colors hover:bg-white/[0.06] hover:text-slate-200 lg:hidden"
          >
            {mobileExpanded ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
          </button>
        </div>
      </div>

      {/* Subtle segmented kit tabs */}
      <div className="shrink-0 px-3.5 pb-3">
        <div className="flex rounded-lg bg-white/[0.03] p-0.5 ring-1 ring-white/[0.06] text-[11.5px]">
          <button
            type="button"
            onClick={() => onWorkspaceChange("backtester")}
            className={cn(
              "inline-flex flex-1 items-center justify-center gap-1 whitespace-nowrap rounded-md px-2 py-1.5 font-medium transition-all",
              workspace === "backtester"
                ? "bg-white/[0.09] text-white shadow-xs"
                : "text-slate-400 hover:text-slate-200",
            )}
          >
            <Activity size={12} className={workspace === "backtester" ? "text-amber-300" : "text-slate-500"} />
            <span>Backtest</span>
          </button>
          <button
            type="button"
            onClick={() => onWorkspaceChange("ai")}
            className={cn(
              "inline-flex flex-1 items-center justify-center gap-1 whitespace-nowrap rounded-md px-2 py-1.5 font-medium transition-all",
              workspace === "ai"
                ? "bg-white/[0.09] text-white shadow-xs"
                : "text-slate-400 hover:text-slate-200",
            )}
          >
            <Bot size={12} className={workspace === "ai" ? "text-amber-300" : "text-slate-500"} />
            <span>AI Studio</span>
          </button>
          <button
            type="button"
            onClick={() => onWorkspaceChange("intel")}
            className={cn(
              "inline-flex flex-1 items-center justify-center gap-1 whitespace-nowrap rounded-md px-2 py-1.5 font-medium transition-all",
              workspace === "intel"
                ? "bg-white/[0.09] text-white shadow-xs"
                : "text-slate-400 hover:text-slate-200",
            )}
          >
            <Newspaper size={12} className={workspace === "intel" ? "text-amber-300" : "text-slate-500"} />
            <span>Intel</span>
          </button>
        </div>
      </div>

      {workspace === "ai" ? (
        <div className="flex flex-1 flex-col justify-between border-t border-white/[0.06] p-4 text-xs text-slate-400">
          <div className="space-y-3">
            <div className="rounded-lg bg-white/[0.025] p-3.5 ring-1 ring-white/[0.06]">
              <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-amber-300/90">AI Strategy Layer</div>
              <div className="mt-1 text-[13px] font-medium text-white">English → Python &amp; YAML</div>
              <p className="mt-1.5 leading-relaxed text-slate-400">
                Describe rules in plain English, generate causal strategies, smoke-test safely, and launch directly in Backtest Lab.
              </p>
            </div>
            <div className="rounded-lg bg-white/[0.025] p-3.5 ring-1 ring-white/[0.06]">
              <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">Supported Providers</div>
              <p className="mt-1 leading-relaxed text-slate-400">
                OpenAI, Gemini, Anthropic, Groq/DeepSeek, local Ollama, and Codex / Claude / Gemini subscription CLIs.
              </p>
            </div>
          </div>
          <Button variant="secondary" className="w-full" onClick={() => onWorkspaceChange("backtester")}>
            <Activity size={13} />
            Return to Backtester ({runTotal})
          </Button>
        </div>
      ) : workspace === "intel" ? (
        <div className="flex flex-1 flex-col justify-between border-t border-white/[0.06] p-4 text-xs text-slate-400">
          <div className="space-y-3">
            <div className="rounded-lg bg-white/[0.025] p-3.5 ring-1 ring-white/[0.06]">
              <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-amber-300/90">Market Intelligence</div>
              <div className="mt-1 text-[13px] font-medium text-white">Live Macro &amp; Sentiment</div>
              <p className="mt-1.5 leading-relaxed text-slate-400">
                Cross-asset futures &amp; VIX tape, Yahoo &amp; RSS headlines, Polymarket macro odds, and StockTwits crowd read.
              </p>
            </div>
            <div className="rounded-lg bg-white/[0.025] p-3.5 ring-1 ring-white/[0.06]">
              <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">Snapshot Archive</div>
              <p className="mt-1 leading-relaxed text-slate-400">
                Snapshots cache cleanly in <code className="text-slate-300">output/intel/intel.db</code> for future catalyst attribution.
              </p>
            </div>
          </div>
          <Button variant="secondary" className="w-full" onClick={() => onWorkspaceChange("backtester")}>
            <Activity size={13} />
            Return to Backtester ({runTotal})
          </Button>
        </div>
      ) : (
        <>
          {/* Primary CTA + quiet utility strip */}
          <div className="shrink-0 space-y-2 border-b border-white/[0.06] px-3.5 pb-3">
            <Button
              className="h-9 w-full rounded-lg text-[13px] font-semibold shadow-sm"
              onClick={onNewBacktest}
            >
              <Plus size={15} strokeWidth={2.4} />
              <span>New backtest</span>
            </Button>

            <div className="flex items-center justify-between gap-1 pt-0.5">
              {hasExperiment && (
                <>
                  <button
                    type="button"
                    onClick={onCloneSetup}
                    title="Load selected run settings into New backtest"
                    className="inline-flex flex-1 items-center justify-center gap-1.5 whitespace-nowrap rounded-md px-2 py-1.5 text-[11px] font-medium text-slate-400 transition-colors hover:bg-white/[0.05] hover:text-slate-100"
                  >
                    <Copy size={12} className="shrink-0 opacity-75" />
                    <span>Use setup</span>
                  </button>
                  <button
                    type="button"
                    onClick={onOpenLab}
                    title="Monte Carlo, Bootstrap & Walk-Forward studies"
                    className="inline-flex flex-1 items-center justify-center gap-1.5 whitespace-nowrap rounded-md px-2 py-1.5 text-[11px] font-medium text-slate-400 transition-colors hover:bg-white/[0.05] hover:text-amber-300"
                  >
                    <FlaskConical size={12} className="shrink-0 text-amber-300/80" />
                    <span>Lab</span>
                  </button>
                </>
              )}
              <button
                type="button"
                onClick={onOpenCompare}
                title="Compare saved runs side-by-side"
                className="inline-flex flex-1 items-center justify-center gap-1.5 whitespace-nowrap rounded-md px-2 py-1.5 text-[11px] font-medium text-slate-400 transition-colors hover:bg-white/[0.05] hover:text-slate-100"
              >
                <GitCompareArrows size={12} className="shrink-0 opacity-75" />
                <span>Compare</span>
              </button>
            </div>
          </div>

          {/* Search & filter bar */}
          <div className={cn("min-h-0 flex-1 flex-col", mobileExpanded ? "flex" : "hidden lg:flex")}>
            <div className="shrink-0 space-y-2 px-3.5 pt-3 pb-2">
              <label className="flex items-center gap-2 rounded-lg bg-white/[0.03] px-2.5 py-1.5 text-slate-500 ring-1 ring-white/[0.07] transition-all focus-within:bg-white/[0.05] focus-within:text-slate-300 focus-within:ring-amber-400/40">
                <Search size={13} className="shrink-0" />
                <input
                  className="w-full bg-transparent text-xs text-slate-200 outline-none placeholder:text-slate-600"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder={`Search ${runTotal} runs…`}
                />
                {query && (
                  <button
                    type="button"
                    aria-label="Clear search"
                    onClick={() => setQuery("")}
                    className="rounded p-0.5 text-slate-500 hover:bg-white/[0.08] hover:text-slate-200"
                  >
                    <X size={12} />
                  </button>
                )}
              </label>

              <div className="flex items-center gap-1 text-[11px]">
                {([
                  ["all", "All", counts.all],
                  ["strategies", "Strategies", counts.strategies],
                  ["regime", "Regime", counts.regime],
                ] as const).map(([key, label, count]) => (
                  <button
                    key={key}
                    type="button"
                    onClick={() => setFilter(key)}
                    className={cn(
                      "inline-flex flex-1 items-center justify-center gap-1 whitespace-nowrap rounded-md px-2 py-1 font-medium transition-colors",
                      filter === key
                        ? "bg-white/[0.08] text-white"
                        : "text-slate-500 hover:bg-white/[0.03] hover:text-slate-300",
                    )}
                  >
                    <span>{label}</span>
                    <span className="text-[10px] tabular-nums text-slate-500">{count}</span>
                  </button>
                ))}
              </div>
            </div>

            {/* Chronological grouped experiments list */}
            <div className="min-h-0 max-h-[44vh] flex-1 overflow-y-auto px-2.5 pb-4 lg:max-h-none">
              {visibleRuns.length === 0 && (
                <div className="mx-1 mt-2 rounded-lg border border-dashed border-white/[0.08] px-3 py-6 text-center text-xs text-slate-500">
                  No matching runs found.
                </div>
              )}

              {groupedRuns.map((group) => (
                <div key={group.label} className="mb-2 last:mb-0">
                  <div className="sticky top-0 z-10 bg-[#0b111a]/95 px-2.5 py-1.5 text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500 backdrop-blur-xs">
                    {group.label}
                  </div>
                  <div className="space-y-0.5">
                    {group.items.map(({ run, parsedDate }) => {
                      const active = activeRunId === run.run_id;
                      const isRegime = run.strategy === "regime_analyzer";
                      const dataset = formatSourceName(run.source);
                      const strategyLabel = formatStrategyLabel(run.strategy);
                      const clock = formatRunClock(parsedDate, run.created_utc);

                      return (
                        <button
                          key={run.run_id}
                          type="button"
                          aria-current={active ? "true" : undefined}
                          title={`${run.name || strategyLabel}\n${run.run_id}\n${run.source}`}
                          onClick={() => onSelectRun(run.run_id)}
                          className={cn(
                            "group relative w-full rounded-lg px-2.5 py-2 text-left transition-all",
                            active
                              ? "bg-amber-400/[0.09] ring-1 ring-amber-400/25"
                              : "hover:bg-white/[0.04]",
                          )}
                        >
                          {active && (
                            <span
                              aria-hidden="true"
                              className="absolute inset-y-2 left-0 w-[2.5px] rounded-r-full bg-amber-400"
                            />
                          )}

                          <div className="flex items-baseline justify-between gap-2">
                            <span
                              className={cn(
                                "truncate text-[12.5px] font-medium leading-snug",
                                active ? "text-white" : "text-slate-200 group-hover:text-white",
                              )}
                            >
                              {run.name || strategyLabel}
                            </span>

                            {isRegime ? (
                              <span className="shrink-0 rounded-full bg-amber-400/12 px-2 py-0.5 text-[10px] font-medium text-amber-300">
                                Regime
                              </span>
                            ) : (
                              <span
                                className={cn(
                                  "shrink-0 text-[12px] font-semibold tabular-nums",
                                  run.net_profit == null
                                    ? "text-slate-500"
                                    : run.net_profit >= 0
                                      ? "text-emerald-400"
                                      : "text-rose-400",
                                )}
                              >
                                {money(run.net_profit)}
                              </span>
                            )}
                          </div>

                          <div className="mt-1 flex items-center justify-between gap-2 text-[11px] leading-none text-slate-500">
                            <span className="truncate">
                              <span className={active ? "text-slate-300" : "text-slate-400"}>{strategyLabel}</span>
                              <span className="mx-1 opacity-50">·</span>
                              <span>{dataset}</span>
                            </span>
                            <span className="shrink-0 tabular-nums">
                              {!isRegime && run.number_of_trades != null ? `${run.number_of_trades}t · ` : ""}
                              {clock}
                            </span>
                          </div>
                        </button>
                      );
                    })}
                  </div>
                </div>
              ))}

              {runs.length < runTotal && (
                <div className="px-1 pt-2">
                  <Button
                    variant="ghost"
                    size="sm"
                    className="h-8 w-full text-xs text-slate-400 hover:bg-white/[0.04] hover:text-slate-200"
                    disabled={loadingOlder}
                    onClick={handleLoadOlder}
                  >
                    {loadingOlder ? "Loading…" : `Load older runs (${runTotal - runs.length} more)`}
                  </Button>
                </div>
              )}
            </div>
          </div>
        </>
      )}
    </aside>
  );
}
