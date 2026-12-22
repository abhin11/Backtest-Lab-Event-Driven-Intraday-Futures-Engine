import { useMemo, useState } from "react";
import { X } from "lucide-react";
import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Button } from "@/components/ui/button";
import { money, percent, shortDate, type ExperimentRow } from "@/lib/api";

type EquityPoint = { timestamp: string; equity: number };
type Compared = { run_id: string; name?: string; metrics: Record<string, number | null>; config: Record<string, unknown>; equity?: EquityPoint[] };
type Comparison = { runs: Compared[] };

const METRICS: Array<{ key: string; label: string; higherIsBetter: boolean }> = [
  { key: "net_profit", label: "Net Profit", higherIsBetter: true },
  { key: "total_return", label: "Total Return", higherIsBetter: true },
  { key: "number_of_trades", label: "Number Of Trades", higherIsBetter: true },
  { key: "win_rate", label: "Win Rate", higherIsBetter: true },
  { key: "profit_factor", label: "Profit Factor", higherIsBetter: true },
  { key: "expectancy", label: "Expectancy", higherIsBetter: true },
  { key: "max_drawdown", label: "Max Drawdown", higherIsBetter: false },
  { key: "max_losing_streak", label: "Max Losing Streak", higherIsBetter: false },
  { key: "sharpe", label: "Sharpe", higherIsBetter: true },
  { key: "sortino", label: "Sortino", higherIsBetter: true },
];

const CURVE_COLORS = ["#e5ba6b", "#37c7a2", "#63c5ef", "#b592f1", "#ee7975", "#f97316", "#38bdf8", "#a3e635"];

function flatten(value: unknown, prefix = ""): Record<string, string> {
  if (!value || typeof value !== "object" || Array.isArray(value)) return { [prefix]: JSON.stringify(value) };
  return Object.fromEntries(Object.entries(value).flatMap(([key, item]) =>
    Object.entries(flatten(item, prefix ? `${prefix}.${key}` : key))));
}

function metric(value: number | null | undefined, key: string) {
  if (value == null) return "—";
  if (key === "net_profit" || key === "expectancy" || key === "max_drawdown") return money(value);
  if (key === "win_rate" || key === "total_return") return percent(value);
  return Number.isInteger(value) ? String(value) : value.toFixed(3);
}

function formatDelta(base: number | null | undefined, val: number | null | undefined, key: string, higherIsBetter: boolean) {
  if (base == null || val == null || !Number.isFinite(base) || !Number.isFinite(val)) return null;
  const diff = val - base;
  if (Math.abs(diff) < 1e-9) return { text: "0", tone: "text-slate-500", glyph: "" };
  const better = higherIsBetter ? diff > 0 : diff < 0;
  const sign = diff > 0 ? "+" : "";
  const formatted = (key === "net_profit" || key === "expectancy" || key === "max_drawdown")
    ? `${sign}${money(diff)}`
    : (key === "win_rate" || key === "total_return")
      ? `${sign}${(diff * 100).toFixed(1)}%`
      : Number.isInteger(diff) ? `${sign}${diff}` : `${sign}${diff.toFixed(3)}`;
  return {
    text: formatted,
    tone: better ? "text-emerald-400" : "text-rose-400",
    glyph: better ? "↑" : "↓",
  };
}

export function ComparePanel({ runs, initial, onClose }: { runs: ExperimentRow[]; initial: string | null; onClose: () => void }) {
  const [picked, setPicked] = useState<string[]>(initial ? [initial] : []);
  const [comparison, setComparison] = useState<Comparison | null>(null);
  const [rebase, setRebase] = useState(true);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [query, setQuery] = useState("");
  const choices = runs.filter((run) => `${run.name} ${run.strategy} ${run.run_id}`.toLowerCase().includes(query.toLowerCase()));

  function toggle(id: string) {
    setPicked((old) => old.includes(id) ? old.filter((item) => item !== id) : old.length >= 8 ? old : [...old, id]);
    setComparison(null);
  }
  async function compare() {
    setBusy(true); setError("");
    try {
      const response = await fetch("/api/v1/compare", { method: "POST",
        headers: { "Content-Type": "application/json" }, body: JSON.stringify({ run_ids: picked }) });
      const body = await response.json() as Comparison & { detail?: string };
      if (!response.ok) throw new Error(body.detail ?? `Comparison failed (${response.status})`);
      setComparison(body);
    } catch (cause) { setError((cause as Error).message); }
    finally { setBusy(false); }
  }

  const runNames = new Map(runs.map((item) => [item.run_id, item.name || item.strategy]));
  const labelOf = (run: Compared) => run.name || runNames.get(run.run_id) || run.run_id.slice(0, 20);

  const equityData = useMemo(() => {
    if (!comparison) return [];
    const hasAny = comparison.runs.some((r) => (r.equity?.length ?? 0) > 0);
    if (!hasAny) return [];
    const timeSet = new Set<string>();
    const maps = comparison.runs.map((run) => {
      const pts = run.equity ?? [];
      const base = pts[0]?.equity || 0;
      const m = new Map<string, number>();
      for (const p of pts) {
        timeSet.add(p.timestamp);
        m.set(p.timestamp, rebase && base > 0 ? Number(((p.equity / base) * 100).toFixed(3)) : p.equity);
      }
      return m;
    });
    const sortedTimes = Array.from(timeSet).sort((a, b) => new Date(a).getTime() - new Date(b).getTime());
    return sortedTimes.map((ts) => {
      const row: Record<string, string | number | null> = {
        timestamp: ts,
        label: new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", month: "short", day: "numeric" }).format(new Date(ts)),
        fullTime: `${shortDate(ts)} ET`,
      };
      comparison.runs.forEach((run, idx) => {
        row[run.run_id] = maps[idx].get(ts) ?? null;
      });
      return row;
    });
  }, [comparison, rebase]);

  const configRows = comparison?.runs.map((run) => flatten(run.config)) ?? [];
  const allKeys = Array.from(new Set(configRows.flatMap((row) => Object.keys(row))));
  const changed = configRows.length ? allKeys.filter((key) =>
    (key.startsWith("strategy.") || key.startsWith("risk.") || key.startsWith("execution.") || key.startsWith("data.")) &&
    configRows.some((row) => row[key] !== configRows[0][key])) : [];

  return <div className="fixed inset-0 z-50 overflow-y-auto bg-black/75 p-3 md:p-8" role="dialog" aria-modal="true" aria-label="Compare experiments">
    <div className="mx-auto max-w-[1250px] rounded-xl border border-slate-700 bg-[#101923] shadow-2xl">
      <header className="sticky top-0 z-10 flex items-center justify-between border-b border-slate-800 bg-[#101923] px-5 py-4"><div><h2 className="text-xl font-semibold text-white">Compare experiments</h2><p className="mt-1 text-xs text-slate-500">Select 2–8 saved runs · metrics and equity are read from Python results</p></div><Button variant="ghost" size="icon" aria-label="Close comparison" onClick={onClose}><X size={18} /></Button></header>
      <div className="space-y-5 p-5">
        {error && <div role="alert" className="rounded border border-rose-800 bg-rose-950/30 p-3 text-sm text-rose-300">{error}</div>}
        <input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search saved runs" className="w-full rounded-md border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-slate-200 outline-none focus:border-amber-400" />
        <div className="grid max-h-52 gap-2 overflow-auto sm:grid-cols-2 lg:grid-cols-3">{choices.map((run) => <label key={run.run_id} className="flex cursor-pointer items-start gap-2 rounded-md border border-slate-800 p-2 text-sm hover:bg-slate-800/50"><input type="checkbox" checked={picked.includes(run.run_id)} onChange={() => toggle(run.run_id)} className="mt-1 accent-amber-400" /><span className="min-w-0"><span className="block truncate text-slate-200">{run.name || run.strategy}</span><span className="block truncate text-xs text-slate-500">{run.strategy} · {run.run_id}</span></span></label>)}</div>
        <Button onClick={compare} disabled={busy || picked.length < 2}>{busy ? "Comparing…" : `Compare ${picked.length} runs`}</Button>
        {comparison && <div className="space-y-6 overflow-x-auto">
          {equityData.length > 0 && (
            <div className="rounded-lg border border-slate-800 bg-slate-900/40 p-4">
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h3 className="text-sm font-semibold text-white">Equity Curve Overlay</h3>
                  <p className="text-xs text-slate-500">Aligned across saved runs · {rebase ? "Indexed to 100 at start" : "Raw account equity ($)"}</p>
                </div>
                <div className="flex rounded-md border border-slate-700 bg-slate-900 p-0.5 text-xs">
                  <button onClick={() => setRebase(true)} className={`rounded px-2.5 py-1 ${rebase ? "bg-amber-400 font-medium text-slate-950" : "text-slate-400 hover:text-slate-200"}`}>Rebase = 100</button>
                  <button onClick={() => setRebase(false)} className={`rounded px-2.5 py-1 ${!rebase ? "bg-amber-400 font-medium text-slate-950" : "text-slate-400 hover:text-slate-200"}`}>Raw $</button>
                </div>
              </div>
              <div className="h-[250px] w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={equityData} margin={{ top: 6, right: 12, left: 0, bottom: 0 }}>
                    <CartesianGrid stroke="#263545" vertical={false} />
                    <XAxis dataKey="label" stroke="#8191a4" fontSize={10} minTickGap={50} tickLine={false} />
                    <YAxis stroke="#8191a4" fontSize={10} tickLine={false} width={54} domain={["auto", "auto"]} tickFormatter={(v: number) => rebase ? `${v.toFixed(0)}` : `$${Math.round(v / 1000)}k`} />
                    <Tooltip contentStyle={{ background: "#152130", border: "1px solid #263545", borderRadius: 8 }} labelStyle={{ color: "#a8b5c5" }} labelFormatter={(_, payload) => String(payload?.[0]?.payload?.fullTime ?? "")} formatter={(value, name) => [rebase ? Number(value).toFixed(2) : money(Number(value)), String(name)]} />
                    <Legend wrapperStyle={{ fontSize: 11 }} />
                    {comparison.runs.map((run, idx) => (
                      <Line key={run.run_id} type="monotone" dataKey={run.run_id} name={labelOf(run)} stroke={CURVE_COLORS[idx % CURVE_COLORS.length]} strokeWidth={2} dot={false} connectNulls isAnimationActive={false} />
                    ))}
                  </LineChart>
                </ResponsiveContainer>
              </div>
            </div>
          )}

          <div><h3 className="mb-2 text-sm font-semibold text-white">Performance <span className="text-xs font-normal text-slate-500">(deltas compared vs. first column)</span></h3>
            <table className="w-full min-w-[650px] text-sm">
              <thead>
                <tr className="border-b border-slate-700 text-left text-xs text-slate-500">
                  <th className="px-3 py-2">Metric</th>
                  {comparison.runs.map((run, idx) => (
                    <th key={run.run_id} className="max-w-[220px] truncate px-3 py-2" title={run.run_id}>
                      <span className="inline-block mr-1.5 h-2 w-2 rounded-full align-middle" style={{ backgroundColor: CURVE_COLORS[idx % CURVE_COLORS.length] }} />
                      {labelOf(run)}{idx === 0 ? " (Baseline)" : ""}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {METRICS.map(({ key, label, higherIsBetter }) => {
                  const baseVal = comparison.runs[0].metrics[key];
                  const maxAbs = Math.max(0, ...comparison.runs.map((r) => Math.abs(r.metrics[key] ?? 0)));
                  return (
                    <tr key={key} className="border-b border-slate-800">
                      <td className="px-3 py-2 text-slate-500">{label}</td>
                      {comparison.runs.map((run, idx) => {
                        const val = run.metrics[key];
                        const share = val != null && maxAbs > 0 ? Math.abs(val) / maxAbs : 0;
                        const delta = idx > 0 ? formatDelta(baseVal, val, key, higherIsBetter) : null;
                        return (
                          <td key={run.run_id} className="relative px-3 py-2 tabular-nums text-slate-200">
                            {share > 0 && <span aria-hidden="true" className="pointer-events-none absolute inset-y-1.5 left-2 rounded-sm" style={{ width: `${Math.round(share * 60)}%`, backgroundColor: CURVE_COLORS[idx % CURVE_COLORS.length], opacity: 0.1 }} />}
                            <span className="relative">{metric(val, key)}</span>
                            {delta && delta.glyph && <span className={`relative ml-2 text-xs font-medium ${delta.tone}`}>{delta.glyph} {delta.text}</span>}
                          </td>
                        );
                      })}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          <div><h3 className="mb-2 text-sm font-semibold text-white">Changed settings</h3>{changed.length ? <table className="w-full min-w-[650px] text-sm"><thead><tr className="border-b border-slate-700 text-left text-xs text-slate-500"><th className="px-3 py-2">Setting</th>{comparison.runs.map((run) => <th key={run.run_id} className="max-w-[200px] truncate px-3 py-2" title={run.run_id}>{labelOf(run)}</th>)}</tr></thead><tbody>{changed.map((key) => <tr key={key} className="border-b border-slate-800"><td className="px-3 py-2 text-slate-500">{key}</td>{configRows.map((row, index) => <td key={comparison.runs[index].run_id} className="px-3 py-2 text-slate-200">{row[key] ?? "—"}</td>)}</tr>)}</tbody></table> : <p className="text-sm text-slate-500">These runs use the same strategy, risk, execution, and data settings.</p>}</div>
        </div>}
      </div>
    </div>
  </div>;
}
