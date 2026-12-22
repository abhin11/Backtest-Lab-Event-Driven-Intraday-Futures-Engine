import { useEffect, useMemo, useState } from "react";
import {
  Area,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ComposedChart,
  Line,
  LineChart,
  ReferenceArea,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { experimentPath, formatTimezoneLabel, getJson, money, percent, shortDate } from "@/lib/api";

type EquityPoint = { timestamp: string; equity: number; drawdown: number };
type EquityResponse = { points: EquityPoint[]; total_points: number; truncated?: boolean; view?: "recent" | "full" };
type Month = { month: string; net_pnl: number };
type MonthlyResponse = { months: Month[] };

type DrawdownEpisode = {
  peak_time: string;
  trough_time: string;
  recovery_time: string | null;
  depth_dollars: number;
  depth_pct: number;
  peak_to_trough_bars: number;
  trough_to_recovery_bars: number | null;
  duration_bars: number;
  recovered: boolean;
};

type HeatmapCell = { year: number; month: number; net_pnl: number | null; return_pct: number | null };
type AnnualCell = { year: number; net_pnl: number | null; return_pct: number | null };

type Analytics = {
  monthly_returns: { month: string; return_pct: number }[];
  monthly_heatmap?: { years: number[]; cells: HeatmapCell[]; annual: AnnualCell[] };
  drawdown_episodes?: { available: boolean; total: number; items: DrawdownEpisode[]; current: DrawdownEpisode | null };
  trade_distribution: { low: number; high: number; count: number }[];
  daily_total: number;
  daily_rows: { date: string; net_pnl: number; trade_count: number }[];
  regime_total: number;
  regime_rows: { date: string; regime: string; directional_score: number; efficiency: number; opening_rvol: number }[];
  regime_counts: Record<string, number>;
};

type MonteCarlo = {
  available: boolean;
  reason?: string;
  n_trades?: number;
  n_simulations?: number;
  actual_net_profit?: number;
  actual_max_drawdown?: number;
  actual_max_drawdown_pct?: number;
  prob_worse_drawdown?: number;
  p_value_trade_sharpe?: number;
  simulated_dd_p5?: number;
  simulated_dd_p50?: number;
  simulated_dd_p95?: number;
  max_drawdown_limit?: number | null;
  prob_breach_drawdown_limit?: number | null;
  fan?: {
    steps: number[];
    actual: number[];
    p5: number[];
    p25: number[];
    p50: number[];
    p75: number[];
    p95: number[];
  };
};

type BootstrapSharpe = {
  available: boolean;
  reason?: string;
  n_days?: number;
  n_bootstrap?: number;
  confidence?: number;
  observed_daily_sharpe?: number;
  median_sharpe?: number;
  ci_lower?: number;
  ci_upper?: number;
  prob_positive?: number;
};

type ValidationResponse = {
  monte_carlo: MonteCarlo;
  bootstrap_sharpe: BootstrapSharpe;
};

type Analyzer = { run_id: string; name: string; source?: string; created_utc: string };
type RegimePerformance = {
  source_match: boolean;
  analyzer_start?: string | null;
  analyzer_end?: string | null;
  included_trades: number;
  excluded_pre_analysis: number;
  unmatched_trades: number;
  groups: { regime: string; trades: number; net_pnl: number; expectancy: number; win_rate: number }[];
};

const grid = "#263545";
const axis = "#8191a4";
const tooltipStyle = { background: "#152130", border: `1px solid ${grid}`, borderRadius: 8 };
const MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

function heatBg(value: number | null, maxAbs: number): string {
  if (value == null || maxAbs <= 0) return "transparent";
  const intensity = Math.min(1, Math.abs(value) / maxAbs);
  const alpha = (0.12 + intensity * 0.48).toFixed(2);
  return value >= 0 ? `rgba(55, 199, 162, ${alpha})` : `rgba(238, 121, 117, ${alpha})`;
}

export function PerformancePanels({
  runId,
  strategy,
  runSource,
  timeZone = "America/New_York",
}: {
  runId: string;
  strategy?: string;
  runSource?: string;
  timeZone?: string;
}) {
  const [equity, setEquity] = useState<EquityResponse | null>(null);
  const [equityView, setEquityView] = useState<"full" | "recent">("full");
  const [months, setMonths] = useState<Month[]>([]);
  const [equityError, setEquityError] = useState("");
  const [monthlyError, setMonthlyError] = useState("");
  const [analytics, setAnalytics] = useState<Analytics | null>(null);
  const [analyticsError, setAnalyticsError] = useState("");
  const [validation, setValidation] = useState<ValidationResponse | null>(null);
  const [validationError, setValidationError] = useState("");
  const [validationSims, setValidationSims] = useState(500);
  const [validationNonce, setValidationNonce] = useState(0);
  const [validationBusy, setValidationBusy] = useState(false);
  const [heatmapMode, setHeatmapMode] = useState<"pct" | "pnl">("pct");
  const [analyzers, setAnalyzers] = useState<Analyzer[]>([]);
  const [analyzerId, setAnalyzerId] = useState("");
  const [regimePerformance, setRegimePerformance] = useState<RegimePerformance | null>(null);
  const [regimeError, setRegimeError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    setEquity(null);
    setMonths([]);
    setEquityError("");
    setMonthlyError("");
    setAnalytics(null);
    setAnalyticsError("");
    setValidation(null);
    setValidationError("");
    getJson<MonthlyResponse>(`${experimentPath(runId)}/monthly-pnl`, controller.signal)
      .then((response) => setMonths(response.months))
      .catch((error: Error) => { if (!controller.signal.aborted) setMonthlyError(error.message); });
    getJson<Analytics>(`${experimentPath(runId)}/analytics`, controller.signal)
      .then((data) => {
        setAnalytics(data);
        const hasPct = data.monthly_heatmap?.cells.some((cell) => cell.return_pct != null);
        setHeatmapMode(hasPct ? "pct" : "pnl");
      })
      .catch((error: Error) => { if (!controller.signal.aborted) setAnalyticsError(error.message); });
    getJson<{ rows: Analyzer[] }>("/api/v1/regime-analyzers", controller.signal)
      .then((response) => {
        setAnalyzers(response.rows);
        const matching = runSource ? response.rows.find((item) => item.source === runSource) : undefined;
        setAnalyzerId((matching ?? response.rows[0])?.run_id ?? "");
      })
      .catch((error: Error) => { if (!controller.signal.aborted) setRegimeError(error.message); });
    return () => controller.abort();
  }, [runId, runSource]);

  useEffect(() => {
    const controller = new AbortController();
    setEquity(null);
    setEquityError("");
    getJson<EquityResponse>(`${experimentPath(runId)}/equity?view=${equityView}&limit=1200`, controller.signal)
      .then(setEquity).catch((error: Error) => { if (!controller.signal.aborted) setEquityError(error.message); });
    return () => controller.abort();
  }, [runId, equityView]);

  useEffect(() => {
    const controller = new AbortController();
    setValidationBusy(true);
    setValidationError("");
    getJson<ValidationResponse>(
      `${experimentPath(runId)}/validation?n_simulations=${validationSims}&n_bootstrap=${validationSims}`,
      controller.signal,
    )
      .then(setValidation)
      .catch((error: Error) => { if (!controller.signal.aborted) setValidationError(error.message); })
      .finally(() => { if (!controller.signal.aborted) setValidationBusy(false); });
    return () => controller.abort();
  }, [runId, validationSims, validationNonce]);

  useEffect(() => {
    if (!analyzerId) { setRegimePerformance(null); setRegimeError(""); return; }
    const controller = new AbortController();
    setRegimePerformance(null);
    setRegimeError("");
    getJson<RegimePerformance>(`${experimentPath(runId)}/regime-performance?analyzer_id=${encodeURIComponent(analyzerId)}`, controller.signal)
      .then(setRegimePerformance)
      .catch((error: Error) => { if (!controller.signal.aborted) setRegimeError(error.message); });
    return () => controller.abort();
  }, [runId, analyzerId]);

  const tzShort = formatTimezoneLabel(timeZone).short;
  const points = useMemo(() => equity?.points.map((point) => ({
    ...point,
    label: new Intl.DateTimeFormat("en-US", { timeZone, month: "short", day: "numeric" }).format(new Date(point.timestamp)),
    fullTime: `${shortDate(point.timestamp, timeZone)} ${tzShort}`,
  })) ?? [], [equity, timeZone, tzShort]);

  const multiYear = useMemo(() => {
    if (points.length < 2) return false;
    const first = new Date(points[0].timestamp).getTime();
    const last = new Date(points[points.length - 1].timestamp).getTime();
    return last - first > 180 * 86_400_000;
  }, [points]);

  const ddHighlights = useMemo(() => {
    const items = analytics?.drawdown_episodes?.items ?? [];
    if (!points.length || !items.length) return [];
    const pointMs = points.map((p) => new Date(p.timestamp).getTime());
    const firstMs = pointMs[0];
    const lastMs = pointMs[pointMs.length - 1];
    return items.slice(0, 3).flatMap((ep, idx) => {
      const startMs = new Date(ep.peak_time).getTime();
      const endMs = ep.recovery_time ? new Date(ep.recovery_time).getTime() : lastMs;
      if (endMs < firstMs || startMs > lastMs) return [];
      const startIdx = Math.max(0, pointMs.findIndex((t) => t >= startMs));
      let endIdx = pointMs.length - 1;
      for (let i = pointMs.length - 1; i >= startIdx; i--) {
        if (pointMs[i] <= endMs) { endIdx = i; break; }
      }
      if (endIdx <= startIdx) return [];
      return [{
        rank: idx + 1,
        x1: points[startIdx].timestamp,
        x2: points[endIdx].timestamp,
      }];
    });
  }, [analytics, points]);

  const fanData = useMemo(() => {
    const fan = validation?.monte_carlo.fan;
    if (!fan) return [];
    return fan.steps.map((step, i) => ({
      step,
      actual: fan.actual[i],
      p50: fan.p50[i],
      bandOuter: [fan.p5[i], fan.p95[i]] as [number, number],
      bandInner: [fan.p25[i], fan.p75[i]] as [number, number],
    }));
  }, [validation]);

  const heatmap = analytics?.monthly_heatmap;
  const heatmapMaxAbs = useMemo(() => {
    if (!heatmap) return 0;
    let maxVal = 0;
    for (const cell of heatmap.cells) {
      const val = heatmapMode === "pct" ? cell.return_pct : cell.net_pnl;
      if (val != null) maxVal = Math.max(maxVal, Math.abs(val));
    }
    return maxVal;
  }, [heatmap, heatmapMode]);

  const ddEpisodes = analytics?.drawdown_episodes;
  const mc = validation?.monte_carlo;
  const sharpe = validation?.bootstrap_sharpe;

  return <section className="mt-5 grid gap-5 xl:grid-cols-2" aria-label="Performance analytics">
    <Card className="min-w-0 p-5">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h2 className="font-semibold text-white">Equity &amp; drawdown</h2>
          <p className="mt-1 text-xs text-slate-500">
            {equity
              ? equityView === "full"
                ? equity.truncated
                  ? `Full run · ${points.length.toLocaleString()} sampled of ${equity.total_points.toLocaleString()} bars`
                  : `Full run · all ${equity.total_points.toLocaleString()} bars`
                : `Recent ${points.length.toLocaleString()} of ${equity.total_points.toLocaleString()} bars`
              : "Availability varies by run"}
          </p>
        </div>
        <div className="flex rounded-md border border-slate-700 bg-slate-900 p-0.5 text-xs">
          <button onClick={() => setEquityView("full")} className={`rounded px-2 py-0.5 ${equityView === "full" ? "bg-amber-400 font-medium text-slate-950" : "text-slate-400 hover:text-slate-200"}`}>Full run</button>
          <button onClick={() => setEquityView("recent")} className={`rounded px-2 py-0.5 ${equityView === "recent" ? "bg-amber-400 font-medium text-slate-950" : "text-slate-400 hover:text-slate-200"}`}>Recent 1,200</button>
        </div>
      </div>
      {points.length ? <div className="mt-5 h-[235px] w-full">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={points} margin={{ top: 4, right: 12, left: 0, bottom: 0 }}>
            <CartesianGrid stroke={grid} vertical={false} />
            <XAxis dataKey="timestamp" stroke={axis} fontSize={10} minTickGap={55} tickLine={false} tickFormatter={(ts: string) => new Intl.DateTimeFormat("en-US", { timeZone, month: "short", ...(multiYear ? { year: "2-digit" } : { day: "numeric" }) }).format(new Date(ts))} />
            <YAxis yAxisId="equity" stroke={axis} fontSize={10} tickLine={false} tickFormatter={(value: number) => `$${Math.round(value / 1000)}k`} width={42} domain={["auto", "auto"]} />
            <YAxis yAxisId="drawdown" orientation="right" stroke="#ee7975" fontSize={10} tickLine={false} tickFormatter={(value: number) => `$${Math.round(value)}`} width={50} />
            <Tooltip contentStyle={tooltipStyle} labelStyle={{ color: "#a8b5c5" }} labelFormatter={(_, payload) => payload?.[0]?.payload?.fullTime ?? ""} formatter={(value, name) => [money(Number(value)), String(name)]} />
            {ddHighlights.map((zone) => <ReferenceArea key={zone.rank} yAxisId="equity" x1={zone.x1} x2={zone.x2} fill="#ee7975" fillOpacity={0.09} strokeOpacity={0} />)}
            <Line yAxisId="equity" type="monotone" dataKey="equity" name="Equity" stroke="#37c7a2" strokeWidth={2} dot={false} isAnimationActive={false} />
            <Line yAxisId="drawdown" type="monotone" dataKey="drawdown" name="Drawdown" stroke="#ee7975" strokeWidth={1} dot={false} isAnimationActive={false} />
          </LineChart>
        </ResponsiveContainer>
      </div> : <div className="grid h-[235px] place-items-center px-5 text-center text-sm text-slate-500">{equityError || (equity ? "No equity samples in this run." : "Loading equity…")}</div>}
      {points.length > 0 && <p className="mt-2 text-xs text-slate-500">Green: equity (left) · Red: drawdown (right) · Shaded bands: top drawdown zones.</p>}
    </Card>

    <Card className="min-w-0 p-5">
      <div className="flex items-start justify-between gap-2">
        <div>
          <h2 className="font-semibold text-white">Top drawdown episodes</h2>
          <p className="mt-1 text-xs text-slate-500">{ddEpisodes?.available ? `${ddEpisodes.total} observed episodes from saved bar equity` : "Available for runs with saved equity snapshots"}</p>
        </div>
      </div>
      {analyticsError ? <div className="grid h-[220px] place-items-center text-sm text-rose-400">{analyticsError}</div> :
        !analytics ? <div className="grid h-[220px] place-items-center text-sm text-slate-500">Loading drawdowns…</div> :
        ddEpisodes?.items.length ? <div className="mt-4 overflow-x-auto">
          <table className="w-full min-w-[500px] text-xs">
            <thead className="border-b border-slate-800 text-slate-500">
              <tr>
                <th className="py-2 text-left">#</th>
                <th className="py-2 text-right">Depth</th>
                <th className="py-2 text-left">Peak ({tzShort})</th>
                <th className="py-2 text-left">Trough ({tzShort})</th>
                <th className="py-2 text-left">Recovery ({tzShort})</th>
                <th className="py-2 text-right">Bars</th>
              </tr>
            </thead>
            <tbody>
              {ddEpisodes.items.map((ep, idx) => <tr key={`${ep.peak_time}-${idx}`} className="border-t border-slate-800/70">
                <td className="py-2 text-slate-500">{idx + 1}</td>
                <td className="py-2 text-right tabular-nums text-rose-400">-{money(ep.depth_dollars)} <span className="text-slate-500">({percent(ep.depth_pct)})</span></td>
                <td className="py-2 text-slate-300">{shortDate(ep.peak_time, timeZone)}</td>
                <td className="py-2 text-slate-300">{shortDate(ep.trough_time, timeZone)}</td>
                <td className="py-2">{ep.recovery_time ? <span className="text-slate-300">{shortDate(ep.recovery_time, timeZone)}</span> : <span className="rounded bg-rose-950/60 px-1.5 py-0.5 text-[10px] text-rose-300">Open</span>}</td>
                <td className="py-2 text-right tabular-nums text-slate-400">{ep.duration_bars.toLocaleString()}</td>
              </tr>)}
            </tbody>
          </table>
        </div> : <div className="grid h-[220px] place-items-center text-center text-sm text-slate-500">{ddEpisodes?.available ? "No drawdowns observed." : "No saved equity snapshot for this run."}</div>}
    </Card>

    <Card className="min-w-0 p-5 xl:col-span-2">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="font-semibold text-white">Year × Month returns heatmap</h2>
          <p className="mt-1 text-xs text-slate-500">Monthly seasonality and annual totals from saved engine results</p>
        </div>
        {heatmap?.years.length ? <div className="flex rounded-md border border-slate-700 bg-slate-900 p-0.5 text-xs">
          <button onClick={() => setHeatmapMode("pct")} className={`rounded px-2.5 py-1 ${heatmapMode === "pct" ? "bg-amber-400 text-slate-950 font-medium" : "text-slate-400 hover:text-slate-200"}`}>Return %</button>
          <button onClick={() => setHeatmapMode("pnl")} className={`rounded px-2.5 py-1 ${heatmapMode === "pnl" ? "bg-amber-400 text-slate-950 font-medium" : "text-slate-400 hover:text-slate-200"}`}>Net P&amp;L $</button>
        </div> : null}
      </div>
      {!analytics ? <div className="grid h-[140px] place-items-center text-sm text-slate-500">Loading monthly heatmap…</div> :
        heatmap?.years.length ? <div className="mt-4 overflow-x-auto">
          <table className="w-full min-w-[760px] border-separate border-spacing-1 text-center text-xs">
            <thead>
              <tr className="text-slate-500">
                <th className="px-2 py-1 text-left font-medium">Year</th>
                {MONTH_NAMES.map((name) => <th key={name} className="px-1 py-1 font-medium">{name}</th>)}
                <th className="px-2 py-1 text-right font-medium text-slate-300">Annual</th>
              </tr>
            </thead>
            <tbody>
              {heatmap.years.map((year) => {
                const rowCells = heatmap.cells.filter((c) => c.year === year);
                const annual = heatmap.annual.find((a) => a.year === year);
                const annualVal = heatmapMode === "pct" ? annual?.return_pct : annual?.net_pnl;
                return <tr key={year}>
                  <td className="px-2 py-1.5 text-left font-medium tabular-nums text-slate-200">{year}</td>
                  {Array.from({ length: 12 }, (_, idx) => {
                    const cell = rowCells.find((c) => c.month === idx + 1);
                    const val = heatmapMode === "pct" ? cell?.return_pct ?? null : cell?.net_pnl ?? null;
                    const text = val == null ? "—" : heatmapMode === "pct" ? `${val >= 0 ? "+" : ""}${val.toFixed(1)}%` : `${val >= 0 ? "+" : ""}$${Math.round(val).toLocaleString()}`;
                    return <td key={idx} style={{ background: heatBg(val, heatmapMaxAbs) }} title={cell ? `${year}-${String(idx + 1).padStart(2, "0")}: ${cell.net_pnl != null ? money(cell.net_pnl) : "—"} (${cell.return_pct != null ? `${cell.return_pct.toFixed(2)}%` : "—"})` : undefined} className="rounded px-1.5 py-1.5 tabular-nums text-slate-100">{text}</td>;
                  })}
                  <td className={`px-2 py-1.5 text-right font-semibold tabular-nums ${annualVal == null ? "text-slate-500" : annualVal >= 0 ? "text-emerald-400" : "text-rose-400"}`}>
                    {annualVal == null ? "—" : heatmapMode === "pct" ? `${annualVal >= 0 ? "+" : ""}${annualVal.toFixed(2)}%` : money(annualVal)}
                  </td>
                </tr>;
              })}
            </tbody>
          </table>
        </div> : <div className="grid h-[120px] place-items-center text-sm text-slate-500">No monthly trade or equity data available.</div>}
    </Card>

    <Card className="min-w-0 p-5 xl:col-span-2">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="font-semibold text-white">Monte Carlo &amp; Sharpe validation</h2>
          <p className="mt-1 text-xs text-slate-500">Trade-order permutation ({mc?.n_trades ?? "—"} trades) &amp; daily Sharpe bootstrap ({sharpe?.n_days ?? "—"} days)</p>
        </div>
        <div className="flex items-center gap-2 text-xs">
          <label className="text-slate-400">Simulations</label>
          <select aria-label="Monte Carlo simulations" value={validationSims} onChange={(e) => setValidationSims(Number(e.target.value))} className="rounded border border-slate-700 bg-slate-900 px-2 py-1 text-slate-200">
            {[250, 500, 1000, 2000].map((n) => <option key={n} value={n}>{n}</option>)}
          </select>
          <Button size="sm" variant="secondary" disabled={validationBusy} onClick={() => setValidationNonce((n) => n + 1)}>{validationBusy ? "Running…" : "Rerun"}</Button>
        </div>
      </div>
      {validationError ? <div className="mt-4 text-sm text-rose-400">{validationError}</div> :
        !validation ? <div className="grid h-[220px] place-items-center text-sm text-slate-500">Running statistical validation…</div> :
        <div className="mt-4 grid gap-5 lg:grid-cols-[320px_minmax(0,1fr)]">
          <div className="space-y-2.5 text-xs">
            <div className="rounded-lg border border-slate-800 bg-slate-900/50 p-3 space-y-2">
              <div className="font-semibold uppercase tracking-wider text-slate-400">Trade Permutation</div>
              {mc?.available ? <>
                <div className="flex justify-between"><span className="text-slate-400">Observed trade DD</span><span className="tabular-nums text-rose-400">{money(mc.actual_max_drawdown)} ({percent(mc.actual_max_drawdown_pct)})</span></div>
                <div className="flex justify-between"><span className="text-slate-400">MC median / 95th DD</span><span className="tabular-nums text-slate-200">{money(mc.simulated_dd_p50)} / {money(mc.simulated_dd_p95)}</span></div>
                <div className="flex justify-between"><span className="text-slate-400">P(worse DD by chance)</span><span className="tabular-nums text-slate-200">{percent(mc.prob_worse_drawdown)}</span></div>
                {mc.prob_breach_drawdown_limit != null && <div className="flex justify-between"><span className="text-slate-400">P(breach {money(mc.max_drawdown_limit)} limit)</span><span className={`tabular-nums font-medium ${mc.prob_breach_drawdown_limit > 0.1 ? "text-rose-400" : "text-emerald-400"}`}>{percent(mc.prob_breach_drawdown_limit)}</span></div>}
              </> : <p className="text-slate-500">{mc?.reason}</p>}
            </div>
            <div className="rounded-lg border border-slate-800 bg-slate-900/50 p-3 space-y-2">
              <div className="font-semibold uppercase tracking-wider text-slate-400">Daily Sharpe Bootstrap (95% CI)</div>
              {sharpe?.available ? <>
                <div className="flex justify-between"><span className="text-slate-400">Observed daily Sharpe</span><span className="tabular-nums text-slate-100">{sharpe.observed_daily_sharpe?.toFixed(2)}</span></div>
                <div className="flex justify-between"><span className="text-slate-400">95% confidence interval</span><span className="tabular-nums text-slate-200">[{sharpe.ci_lower?.toFixed(2)}, {sharpe.ci_upper?.toFixed(2)}]</span></div>
                <div className="flex justify-between"><span className="text-slate-400">P(Sharpe &gt; 0)</span><span className={`tabular-nums font-medium ${(sharpe.prob_positive ?? 0) >= 0.8 ? "text-emerald-400" : "text-amber-300"}`}>{percent(sharpe.prob_positive)}</span></div>
              </> : <p className="text-slate-500">{sharpe?.reason}</p>}
            </div>
          </div>
          {fanData.length > 0 ? <div className="h-[240px] w-full">
            <ResponsiveContainer width="100%" height="100%">
              <ComposedChart data={fanData} margin={{ top: 6, right: 12, left: 0, bottom: 0 }}>
                <CartesianGrid stroke={grid} vertical={false} />
                <XAxis dataKey="step" stroke={axis} fontSize={10} tickLine={false} label={{ value: "Trade #", position: "insideBottomRight", offset: -4, fill: axis, fontSize: 10 }} />
                <YAxis stroke={axis} fontSize={10} tickLine={false} tickFormatter={(v: number) => `$${Math.round(v / 1000)}k`} width={46} domain={["auto", "auto"]} />
                <Tooltip contentStyle={tooltipStyle} labelStyle={{ color: "#a8b5c5" }} labelFormatter={(v) => `Trade #${v}`} formatter={(value, name) => Array.isArray(value) ? [`${money(value[0])} – ${money(value[1])}`, String(name)] : [money(Number(value)), String(name)]} />
                <Area type="monotone" dataKey="bandOuter" name="p5–p95" stroke="none" fill="#63c5ef" fillOpacity={0.14} isAnimationActive={false} />
                <Area type="monotone" dataKey="bandInner" name="p25–p75" stroke="none" fill="#63c5ef" fillOpacity={0.22} isAnimationActive={false} />
                <Line type="monotone" dataKey="p50" name="Median (p50)" stroke="#80a8ff" strokeWidth={1.5} strokeDasharray="4 3" dot={false} isAnimationActive={false} />
                <Line type="monotone" dataKey="actual" name="Observed path" stroke="#37c7a2" strokeWidth={2} dot={false} isAnimationActive={false} />
              </ComposedChart>
            </ResponsiveContainer>
          </div> : <div className="grid h-[240px] place-items-center text-sm text-slate-500">{mc?.reason || "Need at least 3 trades to plot Monte Carlo fan."}</div>}
        </div>}
    </Card>

    <Card className="min-w-0 p-5">
      <h2 className="font-semibold text-white">Monthly net P&amp;L</h2>
      <p className="mt-1 text-xs text-slate-500">Grouped by Python from saved daily trade results</p>
      {months.length ? <div className="mt-5 h-[235px] w-full">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={months} margin={{ top: 4, right: 12, left: 0, bottom: 0 }}>
            <CartesianGrid stroke={grid} vertical={false} />
            <XAxis dataKey="month" stroke={axis} fontSize={10} minTickGap={28} tickLine={false} />
            <YAxis stroke={axis} fontSize={10} tickLine={false} tickFormatter={(value: number) => `$${Math.round(value)}`} width={52} />
            <Tooltip contentStyle={tooltipStyle} labelStyle={{ color: "#a8b5c5" }} formatter={(value) => [money(Number(value)), "Net P&L"]} />
            <Bar dataKey="net_pnl" name="Net P&L" isAnimationActive={false} maxBarSize={40}>
              {months.map((month) => <Cell key={month.month} fill={month.net_pnl >= 0 ? "#37c7a2" : "#ee7975"} />)}
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div> : <div className="grid h-[235px] place-items-center px-5 text-center text-sm text-slate-500">{monthlyError || "No closed trades or monthly results in this run."}</div>}
    </Card>

    <Card className="min-w-0 p-5"><h2 className="font-semibold text-white">Trade P&amp;L distribution</h2><p className="mt-1 text-xs text-slate-500">Histogram of saved net P&amp;L per trade · calculated in Python</p>
      {analytics?.trade_distribution.length ? <div className="mt-5 h-[235px] w-full"><ResponsiveContainer width="100%" height="100%"><BarChart data={analytics.trade_distribution.map((bin) => ({ ...bin, label: `$${Math.round((bin.low + bin.high) / 2)}` }))} margin={{ top: 4, right: 12, left: 0, bottom: 0 }}><CartesianGrid stroke={grid} vertical={false} /><XAxis dataKey="label" stroke={axis} fontSize={10} minTickGap={20} tickLine={false} /><YAxis stroke={axis} fontSize={10} tickLine={false} allowDecimals={false} width={34} /><Tooltip contentStyle={tooltipStyle} formatter={(value) => [Number(value), "Trades"]} /><Bar dataKey="count" maxBarSize={40} isAnimationActive={false}>{analytics.trade_distribution.map((bin) => <Cell key={`${bin.low}-${bin.high}`} fill={bin.high <= 0 ? "#ee7975" : "#37c7a2"} />)}</Bar></BarChart></ResponsiveContainer></div> : <div className="grid h-[235px] place-items-center text-center text-sm text-slate-500">No closed trades in this run.</div>}
    </Card>

    <Card className="min-w-0 p-5"><h2 className="font-semibold text-white">Daily P&amp;L</h2><p className="mt-1 text-xs text-slate-500">{analytics ? `Latest ${analytics.daily_rows.length} of ${analytics.daily_total} saved trading days` : "Saved daily engine results"}</p><div className="mt-4 max-h-60 overflow-auto"><table className="w-full text-sm"><thead className="sticky top-0 bg-[#121b26] text-xs text-slate-500"><tr><th className="py-2 text-left">Date</th><th className="py-2 text-right">Trades</th><th className="py-2 text-right">Net P&amp;L</th></tr></thead><tbody>{analytics?.daily_rows.map((day) => <tr key={day.date} className="border-t border-slate-800"><td className="py-2">{day.date}</td><td className="py-2 text-right tabular-nums">{day.trade_count}</td><td className={`py-2 text-right tabular-nums ${day.net_pnl >= 0 ? "text-emerald-400" : "text-rose-400"}`}>{money(day.net_pnl)}</td></tr>)}</tbody></table>{analyticsError ? <p className="py-8 text-center text-sm text-rose-400">{analyticsError}</p> : !analytics ? <p className="py-8 text-center text-sm text-slate-500">Loading daily P&amp;L…</p> : !analytics.daily_rows.length && <p className="py-8 text-center text-sm text-slate-500">No closed trades.</p>}</div></Card>

    <Card className="min-w-0 p-5"><h2 className="font-semibold text-white">Market regime</h2><p className="mt-1 text-xs text-slate-500">{analytics?.regime_total ? `${analytics.regime_total} saved analyzer days · latest 100 shown` : "Available for market regime analyzer runs"}</p>{analyticsError ? <div className="grid h-[180px] place-items-center text-center text-sm text-rose-400">{analyticsError}</div> : !analytics ? <div className="grid h-[180px] place-items-center text-center text-sm text-slate-500">Loading regime log…</div> : analytics.regime_total ? <><div className="mt-3 flex flex-wrap gap-2 text-xs">{Object.entries(analytics.regime_counts).map(([name, count]) => <span key={name} className="rounded border border-slate-700 px-2 py-1 text-slate-300">{name.replaceAll("_", " ")}: {count}</span>)}</div><div className="mt-3 max-h-52 overflow-auto"><table className="w-full text-xs"><thead className="sticky top-0 bg-[#121b26] text-slate-500"><tr><th className="py-2 text-left">Date</th><th className="py-2 text-left">Regime</th><th className="py-2 text-right">Score</th></tr></thead><tbody>{analytics.regime_rows.map((row) => <tr key={row.date} className="border-t border-slate-800"><td className="py-2">{row.date}</td><td className="py-2 capitalize">{row.regime.replaceAll("_", " ")}</td><td className="py-2 text-right">{row.directional_score}</td></tr>)}</tbody></table></div></> : <div className="grid h-[180px] place-items-center text-center text-sm text-slate-500">This strategy run has no saved regime log.</div>}</Card>

    <Card className="min-w-0 p-5 xl:col-span-2"><h2 className="font-semibold text-white">Performance by regime</h2><p className="mt-1 text-xs text-slate-500">Join this run's trades to a saved 10:00 ET analyzer · entries before analysis are excluded</p>
      {strategy === "regime_analyzer" ? (
        <div className="grid h-[120px] place-items-center text-center text-sm text-slate-400">
          This is an analyzer run (0 trades). Select a trading strategy run in the sidebar (such as ORB VWAP) and pick this analyzer in its dropdown to see performance by regime.
        </div>
      ) : analyzers.length ? <><select aria-label="Regime analyzer run" className="mt-4 w-full max-w-xl rounded-md border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-slate-200" value={analyzerId} onChange={(event) => setAnalyzerId(event.target.value)}>{analyzers.map((item) => {
        const shortSource = item.source ? item.source.split(/[\\/]/).pop() : "";
        return <option key={item.run_id} value={item.run_id}>{item.name || item.run_id}{shortSource ? ` · ${shortSource}` : ""} · {item.created_utc?.slice(0, 8)}</option>;
      })}</select>
        {regimeError && <p className="mt-3 text-xs text-rose-400">{regimeError}</p>}
        {regimePerformance && <>
          <p className={`mt-3 text-xs ${regimePerformance.source_match ? "text-emerald-400" : "text-amber-400"}`}>
            {regimePerformance.source_match ? "Source settings match" : "Source settings differ — verify that the selected analyzer covers this run's instrument and dates"}
            {regimePerformance.analyzer_start && regimePerformance.analyzer_end ? ` (${regimePerformance.analyzer_start} → ${regimePerformance.analyzer_end})` : ""}
          </p>
          <p className="mt-1 text-xs text-slate-500">Included {regimePerformance.included_trades} · before 10:00 {regimePerformance.excluded_pre_analysis} · outside analyzer dates {regimePerformance.unmatched_trades}</p>
          <div className="mt-3 overflow-x-auto"><table className="w-full min-w-[400px] text-xs"><thead className="text-slate-500"><tr><th className="py-2 text-left">Regime</th><th className="py-2 text-right">Trades</th><th className="py-2 text-right">Win rate</th><th className="py-2 text-right">Net P&amp;L</th></tr></thead><tbody>{regimePerformance.groups.map((group) => <tr key={group.regime} className="border-t border-slate-800"><td className="py-2 capitalize">{group.regime.replaceAll("_", " ")}</td><td className="py-2 text-right tabular-nums">{group.trades}</td><td className="py-2 text-right tabular-nums">{(group.win_rate * 100).toFixed(1)}%</td><td className={`py-2 text-right tabular-nums ${group.net_pnl >= 0 ? "text-emerald-400" : "text-rose-400"}`}>{money(group.net_pnl)}</td></tr>)}</tbody>
          {regimePerformance.groups.length > 0 && (() => {
            const totalTrades = regimePerformance.groups.reduce((acc, g) => acc + g.trades, 0);
            const totalPnl = regimePerformance.groups.reduce((acc, g) => acc + g.net_pnl, 0);
            const weightedWins = regimePerformance.groups.reduce((acc, g) => acc + g.win_rate * g.trades, 0);
            return <tfoot><tr className="border-t border-slate-700 font-semibold text-slate-200"><td className="py-2">Total matched</td><td className="py-2 text-right tabular-nums">{totalTrades}</td><td className="py-2 text-right tabular-nums">{totalTrades > 0 ? `${((weightedWins / totalTrades) * 100).toFixed(1)}%` : "—"}</td><td className={`py-2 text-right tabular-nums ${totalPnl >= 0 ? "text-emerald-400" : "text-rose-400"}`}>{money(totalPnl)}</td></tr></tfoot>;
          })()}
          </table>{!regimePerformance.groups.length && <p className="py-4 text-sm text-slate-500">No trades entered after the saved analysis time on matched days.</p>}</div>
        </>}
      </> : <div className="grid h-[120px] place-items-center text-center text-sm text-slate-500">Run the market regime analyzer on the matching dataset to compare trade performance by regime.</div>}
    </Card>
  </section>;
}
