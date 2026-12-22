import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Activity, Clock3, Download, Target, TrendingDown, Wallet } from "lucide-react";
import { PriceChart } from "@/components/PriceChart";
import { Sidebar, type WorkspaceMode } from "@/components/Sidebar";
import { TradeLedger } from "@/components/TradeLedger";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { cn } from "@/lib/utils";
import { experimentPath, formatTimezoneLabel, getJson, money, percent, shortDate, type Bar, type Experiment, type ExperimentRow, type Trade } from "@/lib/api";

type IndexResponse = { rows: ExperimentRow[]; total: number };
type TradesResponse = { rows: Trade[]; total: number };
type ChartLayer = { timestamp: string; bar_index: number; [key: string]: string | number | null };
type ChartResponse = { bars: Bar[]; layers: ChartLayer[]; trades: Trade[]; total_bars: number; truncated: boolean };
const PerformancePanels = lazy(() => import("@/components/PerformancePanels").then((module) => ({ default: module.PerformancePanels })));
const RunWorkbench = lazy(() => import("@/components/RunWorkbench").then((module) => ({ default: module.RunWorkbench })));
const ComparePanel = lazy(() => import("@/components/ComparePanel").then((module) => ({ default: module.ComparePanel })));
const ResearchLabModal = lazy(() => import("@/components/ResearchLabModal").then((module) => ({ default: module.ResearchLabModal })));
const MarketIntelPanel = lazy(() => import("@/components/MarketIntelPanel").then((module) => ({ default: module.MarketIntelPanel })));
const AIStudioPanel = lazy(() => import("@/components/AIStudioPanel").then((module) => ({ default: module.AIStudioPanel })));

function Metric({ label, value, icon: Icon, tone = "neutral" }: {
  label: string; value: string; icon: typeof Activity; tone?: "positive" | "negative" | "neutral";
}) {
  return <Card className="min-w-0 p-4">
    <div className="flex items-center justify-between text-xs font-medium uppercase tracking-[.13em] text-slate-500">
      <span>{label}</span><Icon size={16} className="text-slate-500" />
    </div>
    <div className={cn("mt-3 truncate text-2xl font-semibold tabular-nums tracking-tight", tone === "positive" && "text-emerald-400", tone === "negative" && "text-rose-400", tone === "neutral" && "text-slate-100")}>{value}</div>
  </Card>;
}

function timeWindow(trade: Trade) {
  const start = new Date(new Date(trade.entry_time).getTime() - 45 * 60_000).toISOString();
  const end = new Date(new Date(trade.exit_time).getTime() + 45 * 60_000).toISOString();
  return new URLSearchParams({ start, end, limit: "10000" }).toString();
}

export default function App() {
  const [runs, setRuns] = useState<ExperimentRow[]>([]);
  const [runTotal, setRunTotal] = useState(0);
  const [runId, setRunId] = useState<string | null>(null);
  const [experiment, setExperiment] = useState<Experiment | null>(null);
  const [trades, setTrades] = useState<Trade[]>([]);
  const [tradeTotal, setTradeTotal] = useState(0);
  const [selectedTrade, setSelectedTrade] = useState<Trade | null>(null);
  const [chart, setChart] = useState<ChartResponse | null>(null);
  const [chartLimit, setChartLimit] = useState<1200 | 3000 | 8000>(1200);
  const [loadingEarlier, setLoadingEarlier] = useState(false);
  const loadingEarlierRef = useRef(false);
  const chartContextRef = useRef("");
  const chartSectionRef = useRef<HTMLElement>(null);
  const [error, setError] = useState("");
  const [chartError, setChartError] = useState("");
  const [chartBusy, setChartBusy] = useState(false);
  const [hiddenLayers, setHiddenLayers] = useState<string[]>([]);
  const [workspace, setWorkspace] = useState<WorkspaceMode>("backtester");
  const [setupOpen, setSetupOpen] = useState(false);
  const [setupFromSelected, setSetupFromSelected] = useState(false);
  const [setupPresetName, setSetupPresetName] = useState<string | null>(null);
  const [compareOpen, setCompareOpen] = useState(false);
  const [labOpen, setLabOpen] = useState(false);

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (event.key !== "Escape") return;
      if (setupOpen) setSetupOpen(false);
      else if (labOpen) setLabOpen(false);
      else if (compareOpen) setCompareOpen(false);
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [setupOpen, compareOpen, labOpen]);

  async function refreshRuns(preferred?: string) {
    const data = await getJson<IndexResponse>("/api/v1/experiments?limit=200&sort=desc");
    setRuns(data.rows);
    setRunTotal(data.total);
    setRunId((current) => preferred ?? current ?? data.rows[0]?.run_id ?? null);
  }

  async function loadOlderRuns() {
    const data = await getJson<IndexResponse>(`/api/v1/experiments?limit=200&offset=${runs.length}&sort=desc`);
    setRuns((current) => [...current, ...data.rows]);
  }

  useEffect(() => {
    refreshRuns().catch((err: Error) => setError(`Could not load experiments: ${err.message}`));
  }, []);

  useEffect(() => {
    if (!runId) return;
    const controller = new AbortController();
    setExperiment(null);
    setTrades([]);
    setSelectedTrade(null);
    setChart(null);
    setError("");
    Promise.all([
      getJson<Experiment>(experimentPath(runId), controller.signal),
      getJson<TradesResponse>(`${experimentPath(runId)}/trades?limit=500`, controller.signal),
    ]).then(([detail, tradePage]) => {
      setExperiment(detail);
      setTrades(tradePage.rows);
      setTradeTotal(tradePage.total);
    }).catch((err: Error) => { if (!controller.signal.aborted) setError(err.message); });
    return () => controller.abort();
  }, [runId]);

  useEffect(() => {
    if (!runId || !experiment) return;
    const controller = new AbortController();
    const contextKey = `${runId}::${selectedTrade?.trade_number ?? "recent"}::${chartLimit}`;
    chartContextRef.current = contextKey;
    setChartBusy(true);
    setChartError("");
    setLoadingEarlier(false);
    loadingEarlierRef.current = false;
    const window = selectedTrade ? `?${timeWindow(selectedTrade)}` : `?limit=${chartLimit}`;
    getJson<ChartResponse>(`${experimentPath(runId)}/chart${window}`, controller.signal)
      .then(setChart)
      .catch((err: Error) => { if (!controller.signal.aborted) { setChart(null); setChartError(err.message); } })
      .finally(() => { if (!controller.signal.aborted) setChartBusy(false); });
    return () => controller.abort();
  }, [runId, experiment, selectedTrade, chartLimit]);

  const hasMoreLeft = Boolean(chart && chart.bars.length > 0 && chart.bars[0].bar_index > 0);

  const loadEarlierBars = useCallback(async () => {
    if (!runId || !chart || !chart.bars.length || chart.bars[0].bar_index <= 0 || loadingEarlierRef.current) return;
    const expectedContext = chartContextRef.current;
    const oldest = chart.bars[0].timestamp;
    loadingEarlierRef.current = true;
    setLoadingEarlier(true);
    try {
      const older = await getJson<ChartResponse>(`${experimentPath(runId)}/chart?end=${encodeURIComponent(oldest)}&limit=1200`);
      if (chartContextRef.current !== expectedContext) return;
      if (!older.bars.length) return;
      setChart((current) => {
        if (!current) return older;
        const barMap = new Map<number, Bar>();
        for (const b of older.bars) barMap.set(b.bar_index, b);
        for (const b of current.bars) barMap.set(b.bar_index, b);
        const mergedBars = Array.from(barMap.values()).sort((a, b) => a.bar_index - b.bar_index);

        const layerMap = new Map<number, ChartLayer>();
        for (const l of older.layers) layerMap.set(l.bar_index, l);
        for (const l of current.layers) layerMap.set(l.bar_index, l);
        const mergedLayers = Array.from(layerMap.values()).sort((a, b) => a.bar_index - b.bar_index);

        const tradeMap = new Map<number, Trade>();
        for (const t of older.trades) tradeMap.set(t.trade_number, t);
        for (const t of current.trades) tradeMap.set(t.trade_number, t);
        const mergedTrades = Array.from(tradeMap.values()).sort((a, b) => a.trade_number - b.trade_number);

        return {
          ...current,
          bars: mergedBars,
          layers: mergedLayers,
          trades: mergedTrades,
          truncated: older.truncated || current.truncated,
        };
      });
    } catch (err) {
      setChartError((err as Error).message);
    } finally {
      loadingEarlierRef.current = false;
      setLoadingEarlier(false);
    }
  }, [runId, chart]);

  async function loadMoreTrades() {
    if (!runId || trades.length >= tradeTotal) return;
    try {
      const page = await getJson<TradesResponse>(`${experimentPath(runId)}/trades?offset=${trades.length}&limit=500`);
      setTrades((current) => [...current, ...page.rows]);
    } catch (err) { setError((err as Error).message); }
  }

  function handleSelectTrade(trade: Trade) {
    setSelectedTrade(trade);
    window.setTimeout(() => {
      const el = chartSectionRef.current;
      if (!el) return;
      const top = el.getBoundingClientRect().top + window.scrollY - 16;
      window.scrollTo({ top: Math.max(0, top), behavior: "smooth" });
    }, 40);
  }

  const metrics = experiment?.metrics;
  const activeRun = runs.find((run) => run.run_id === runId);
  const targetTz = ((experiment?.config?.data as Record<string, unknown> | undefined)?.target_timezone as string | undefined) || "America/New_York";
  const tzLabel = formatTimezoneLabel(targetTz);
  const availableLayers = useMemo(() => chart?.layers.length ? Object.keys(chart.layers[0]).filter((key) => key !== "timestamp" && key !== "bar_index" && chart.layers.some((row) => typeof row[key] === "number")) : [], [chart]);
  const visibleLayers = useMemo(() => availableLayers.filter((key) => !hiddenLayers.includes(key)), [availableLayers, hiddenLayers]);

  return <div className="min-h-screen bg-[#0b1018] text-slate-200">
    <div className="mx-auto flex min-h-screen max-w-[1900px] flex-col lg:flex-row">
      <Sidebar
        workspace={workspace}
        onWorkspaceChange={setWorkspace}
        runs={runs}
        runTotal={runTotal}
        activeRunId={runId}
        hasExperiment={Boolean(experiment)}
        onSelectRun={(id) => { setWorkspace("backtester"); setRunId(id); }}
        onRefresh={() => refreshRuns().catch((err: Error) => setError(err.message))}
        onLoadOlder={() => loadOlderRuns().catch((cause: Error) => setError(cause.message))}
        onNewBacktest={() => { setSetupPresetName(null); setSetupFromSelected(false); setSetupOpen(true); }}
        onCloneSetup={() => { setSetupPresetName(null); setSetupFromSelected(true); setSetupOpen(true); }}
        onOpenLab={() => setLabOpen(true)}
        onOpenCompare={() => setCompareOpen(true)}
      />

      <main className="min-w-0 flex-1 px-4 py-5 md:px-8 md:py-7">
        {workspace === "ai" ? (
          <Suspense fallback={<div className="py-12 text-center text-sm text-slate-500">Loading AI Studio…</div>}>
            <AIStudioPanel
              onOpenInBacktester={(yamlName) => {
                setWorkspace("backtester");
                setSetupFromSelected(false);
                setSetupPresetName(yamlName);
                setSetupOpen(true);
              }}
            />
          </Suspense>
        ) : workspace === "intel" ? (
          <Suspense fallback={<div className="py-12 text-center text-sm text-slate-500">Loading Market Intel…</div>}>
            <MarketIntelPanel />
          </Suspense>
        ) : (
          <>
        <header className="mb-7 flex flex-wrap items-start justify-between gap-4">
          <div><div className="mb-2 flex items-center gap-2 text-[11px] font-semibold uppercase tracking-[.2em] text-amber-400"><span className="h-1.5 w-1.5 rounded-full bg-amber-400" /> Research workspace</div><h1 className="text-2xl font-semibold tracking-tight text-white md:text-3xl">{activeRun?.name || "Experiment overview"}</h1>{!activeRun && <p className="mt-2 text-sm text-slate-500">Select an experiment to inspect saved results.</p>}</div>
          <div className="flex flex-wrap items-center gap-2">
            {runId && experiment && (
              <>
                <Button asChild variant="secondary" size="sm">
                  <a href={`${experimentPath(runId)}/export/metrics`} download><Download size={13} />Metrics JSON</a>
                </Button>
                <Button asChild variant="secondary" size="sm">
                  <a href={`${experimentPath(runId)}/export/config`} download><Download size={13} />Config YAML</a>
                </Button>
              </>
            )}
            <div className="rounded-md border border-slate-800 bg-slate-900 px-3 py-2 text-xs text-slate-400">Times shown in <span className="font-medium text-slate-200">{tzLabel.long}</span></div>
          </div>
        </header>
        {error && <div role="alert" className="mb-5 rounded-lg border border-rose-800 bg-rose-950/30 p-3 text-sm text-rose-300">{error}</div>}
        <section className="grid grid-cols-2 gap-3 xl:grid-cols-4">
          <Metric label="Net profit" value={money(metrics?.net_profit)} icon={Wallet} tone={metrics?.net_profit == null ? "neutral" : metrics.net_profit >= 0 ? "positive" : "negative"} />
          <Metric label="Win rate" value={percent(metrics?.win_rate)} icon={Target} />
          <Metric label="Profit factor" value={metrics?.profit_factor == null ? "—" : metrics.profit_factor.toFixed(2)} icon={Activity} />
          <Metric label="Max drawdown" value={money(metrics?.max_drawdown)} icon={TrendingDown} tone={metrics?.max_drawdown == null ? "neutral" : "negative"} />
        </section>
        <section ref={chartSectionRef} className="mt-5 grid min-w-0 scroll-mt-4 gap-5 2xl:grid-cols-[minmax(0,1fr)_320px]">
          <Card className="min-w-0 overflow-hidden">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 px-5 py-4">
              <div><h2 className="font-semibold text-white">Market replay</h2><p className="mt-1 text-xs text-slate-500">Exact saved candles · {selectedTrade ? `Trade #${selectedTrade.trade_number} focus` : `recent ${chartLimit.toLocaleString()} window · pan left for history`}</p></div>
              <div className="flex flex-wrap items-center gap-3">
                <div className="flex rounded-md border border-slate-700 bg-slate-900 p-0.5 text-xs">
                  {([1200, 3000, 8000] as const).map((preset) => (
                    <button
                      key={preset}
                      onClick={() => { setSelectedTrade(null); setChartLimit(preset); }}
                      className={cn("rounded px-2 py-0.5", !selectedTrade && chartLimit === preset ? "bg-amber-400 font-medium text-slate-950" : "text-slate-400 hover:text-slate-200")}
                    >
                      {preset === 1200 ? "1.2K" : preset === 3000 ? "3K" : "8K"}
                    </button>
                  ))}
                </div>
                <div className="flex items-center gap-2 text-xs text-slate-400"><span className="h-2 w-2 rounded-full bg-emerald-400" /> Entry <span className="ml-2 h-2 w-2 rounded-full bg-rose-400" /> Exit</div>
              </div>
            </div>
            {selectedTrade && <div className="flex flex-wrap items-center gap-2 border-b border-slate-800 px-5 py-2 text-xs"><span className="text-amber-300">Entry {selectedTrade.entry_price}</span><span className="text-rose-400">Initial stop {selectedTrade.stop_loss ?? "—"}</span><span className="text-emerald-400">Initial target {selectedTrade.take_profit ?? "—"}</span><Button variant="ghost" size="sm" onClick={() => setSelectedTrade(null)}>Show recent</Button></div>}
            {availableLayers.length > 0 && <div className="flex flex-wrap gap-2 border-b border-slate-800 px-5 py-2">{availableLayers.map((key) => <button key={key} onClick={() => setHiddenLayers((old) => old.includes(key) ? old.filter((item) => item !== key) : [...old, key])} className={cn("rounded border px-2 py-1 text-xs capitalize", hiddenLayers.includes(key) ? "border-slate-800 text-slate-600" : "border-slate-600 text-slate-200")}>{key.replaceAll("_", " ")}</button>)}</div>}
            <div className="relative min-h-[470px] md:min-h-[590px]">{chart?.bars.length ? <PriceChart bars={chart.bars} layers={chart.layers} visibleLayers={visibleLayers} trades={chart.trades} selected={selectedTrade} hasMoreLeft={hasMoreLeft} loadingEarlier={loadingEarlier} onNeedEarlierBars={loadEarlierBars} resetFitKey={`${runId ?? ""}::${selectedTrade?.trade_number ?? "recent"}::${chartLimit}`} timeZone={targetTz} /> : <div className="grid h-[470px] place-items-center px-6 text-center text-sm text-slate-500 md:h-[590px]">{chartError || (chartBusy ? "Loading exact candles…" : experiment ? "No candles in this window." : "Choose an experiment to view its chart.")}</div>}</div>
            {chart && <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-800 px-5 py-3 text-xs text-slate-500"><span>Showing {chart.bars.length.toLocaleString()} of {chart.total_bars.toLocaleString()} saved candles{hasMoreLeft ? " · pan left to load earlier bars" : ""}.</span>{hasMoreLeft && <Button variant="ghost" size="sm" disabled={loadingEarlier} onClick={loadEarlierBars}>{loadingEarlier ? "Loading…" : "Load earlier 1,200 bars"}</Button>}</div>}
          </Card>
          <div className="space-y-5"><Card className="p-5"><div className="mb-4 text-[11px] font-semibold uppercase tracking-[.18em] text-slate-500">Run summary</div><div className="space-y-3 text-sm">{[["Trades", metrics?.number_of_trades?.toString() ?? "—"], ["Expectancy", money(metrics?.expectancy)], ["Average R", metrics?.average_r?.toFixed(2) ?? "—"], ["Losing streak", metrics?.max_losing_streak?.toString() ?? "—"], ["Sharpe", metrics?.sharpe?.toFixed(2) ?? "—"]].map(([label, value]) => <div className="flex justify-between border-b border-slate-800 pb-2 last:border-0 last:pb-0" key={label}><span className="text-slate-500">{label}</span><span className="tabular-nums text-slate-200">{value}</span></div>)}</div></Card>
          <Card className="p-5"><div className="mb-4 flex items-center gap-2 text-[11px] font-semibold uppercase tracking-[.18em] text-slate-500"><Clock3 size={14} />Selected trade</div>{selectedTrade ? <div className="space-y-3 text-sm"><div className="flex items-center justify-between"><span className={selectedTrade.direction === "LONG" ? "text-emerald-400" : "text-rose-400"}>{selectedTrade.direction} · {selectedTrade.quantity} contracts</span><strong className={selectedTrade.net_pnl >= 0 ? "text-emerald-400" : "text-rose-400"}>{money(selectedTrade.net_pnl)}</strong></div><p className="text-xs text-slate-400">Entry {shortDate(selectedTrade.entry_time, targetTz)} {tzLabel.short}<br />Exit {shortDate(selectedTrade.exit_time, targetTz)} {tzLabel.short}</p><p className="text-xs text-slate-500">{selectedTrade.entry_price} → {selectedTrade.exit_price} · {selectedTrade.exit_reason}</p></div> : <p className="text-sm leading-6 text-slate-500">Select a trade below to focus its candles and inspect its execution.</p>}</Card></div>
        </section>
        <TradeLedger
          runId={runId}
          hasExperiment={Boolean(experiment)}
          trades={trades}
          tradeTotal={tradeTotal}
          selectedTrade={selectedTrade}
          timeZone={targetTz}
          tzShort={tzLabel.short}
          onSelectTrade={handleSelectTrade}
          onLoadMore={loadMoreTrades}
        />
        {runId && <Suspense fallback={<div className="mt-5 text-sm text-slate-500">Loading analytics…</div>}><PerformancePanels runId={runId} strategy={activeRun?.strategy} runSource={activeRun?.source} timeZone={targetTz} /></Suspense>}
        <footer className="py-6 text-xs text-slate-600">Backtest Lab · Trading Kit · Performance calculated by the Python engine</footer>
          </>
        )}
      </main>
    </div>
    {setupOpen && <Suspense fallback={<div className="fixed inset-0 z-50 grid place-items-center bg-black/70 text-slate-300">Loading setup…</div>}><RunWorkbench existingRunNames={runs.map((r) => r.name).filter(Boolean)} initialPresetName={setupPresetName} initialConfig={setupFromSelected ? experiment?.config : undefined} onClose={() => { setSetupPresetName(null); setSetupOpen(false); }} onFinished={(id) => { setSetupPresetName(null); setSetupOpen(false); refreshRuns(id).catch((cause: Error) => setError(cause.message)); }} /></Suspense>}
    {compareOpen && <Suspense fallback={<div className="fixed inset-0 z-50 grid place-items-center bg-black/70 text-slate-300">Loading comparison…</div>}><ComparePanel runs={runs} initial={runId} onClose={() => setCompareOpen(false)} /></Suspense>}
    {labOpen && runId && experiment && <Suspense fallback={<div className="fixed inset-0 z-50 grid place-items-center bg-black/70 text-slate-300">Loading Research Lab…</div>}><ResearchLabModal runId={runId} experiment={experiment} onClose={() => setLabOpen(false)} /></Suspense>}
  </div>;
}
