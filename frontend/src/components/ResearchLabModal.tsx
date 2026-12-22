import { useEffect, useMemo, useState } from "react";
import { FlaskConical, Play, Plus, Trash2, X } from "lucide-react";
import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Button } from "@/components/ui/button";
import { experimentPath, getJson, money, percent, type Experiment } from "@/lib/api";

type CostRow = {
  commission_per_contract: number;
  slippage: number;
  net_profit: number | null;
  profit_factor: number | null;
  max_drawdown: number | null;
  win_rate: number | null;
  number_of_trades: number | null;
};

type CostResult = {
  kind: "cost_sensitivity";
  baseline: { commission_per_contract: number; slippage: number };
  commissions: number[];
  slippages: number[];
  rows: CostRow[];
  break_even_brackets: Array<{
    axis: string;
    fixed_commission_per_contract?: number;
    fixed_slippage?: number;
    interval: [number, number];
    net_profit_pair: [number, number];
  }>;
};

type WalkForwardFold = {
  fold: string;
  is_holdout: boolean;
  train_start: string;
  train_end: string;
  test_start: string;
  test_end: string;
  train_sessions: number;
  test_sessions: number;
  selected_candidate: string;
  selected_parameters: Record<string, unknown>;
  train_metrics: Record<string, number | null>;
  oos_metrics: Record<string, number | null>;
};

type WalkForwardResult = {
  kind: "walk_forward";
  training_mode: string;
  objective: string;
  total_sessions: number;
  train_sessions: number;
  test_sessions: number;
  holdout_sessions: number;
  folds: WalkForwardFold[];
  holdout: WalkForwardFold | null;
  aggregate_oos: Record<string, number | null>;
};

type StudyJob = {
  job_id: string;
  run_id: string;
  kind: "cost_sensitivity" | "walk_forward";
  status: "queued" | "running" | "completed" | "failed";
  completed: number;
  total: number;
  label: string;
  created_utc: string;
  error: string | null;
  result: CostResult | WalkForwardResult | null;
};

type CandidateDraft = {
  id: number;
  name: string;
  paramKey: string;
  paramValue: string;
};

const inputClass = "w-full rounded-md border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-slate-100 outline-none focus:border-amber-400";

function parseList(text: string): number[] {
  return text
    .split(",")
    .map((part) => Number(part.trim()))
    .filter((num) => Number.isFinite(num) && num >= 0);
}

function parseParamValue(raw: string, templateValue: unknown): unknown {
  if (typeof templateValue === "boolean") return raw === "true";
  if (typeof templateValue === "number") {
    const num = Number(raw);
    if (!Number.isFinite(num)) throw new Error(`Invalid numeric value: ${raw}`);
    return Number.isInteger(templateValue) ? Math.trunc(num) : num;
  }
  return raw;
}

export function ResearchLabModal({
  runId,
  experiment,
  onClose,
}: {
  runId: string;
  experiment: Experiment;
  onClose: () => void;
}) {
  const [tab, setTab] = useState<"cost" | "walkforward">("cost");
  const [jobs, setJobs] = useState<StudyJob[]>([]);
  const [activeJob, setActiveJob] = useState<StudyJob | null>(null);
  const [error, setError] = useState("");

  // Cost sensitivity inputs
  const execCfg = (experiment.config.execution ?? {}) as Record<string, unknown>;
  const baseComm = Number(execCfg.commission_per_contract ?? 0.62);
  const baseSlip = Number(execCfg.slippage ?? 0.25);
  const [commText, setCommText] = useState(
    Array.from(new Set([0, baseComm, Number((baseComm * 2).toFixed(2)), 2.5])).sort((a, b) => a - b).join(", "),
  );
  const [slipText, setSlipText] = useState(
    Array.from(new Set([0, baseSlip, 0.25, 0.5, 1.0])).sort((a, b) => a - b).slice(0, 4).join(", "),
  );

  // Walk-forward inputs
  const strategyCfg = (experiment.config.strategy ?? {}) as { parameters?: Record<string, unknown> };
  const strategyParams = strategyCfg.parameters ?? {};
  const tunableKeys = useMemo(
    () => Object.keys(strategyParams).filter((k) => typeof strategyParams[k] === "number" || typeof strategyParams[k] === "boolean"),
    [strategyParams],
  );
  const defaultKey = tunableKeys[0] ?? "";
  const [trainSessions, setTrainSessions] = useState(40);
  const [testSessions, setTestSessions] = useState(20);
  const [holdoutSessions, setHoldoutSessions] = useState(0);
  const [maxFolds, setMaxFolds] = useState(6);
  const [trainingMode, setTrainingMode] = useState<"rolling" | "expanding">("rolling");
  const [objective, setObjective] = useState<"net_profit" | "sharpe" | "profit_factor" | "expectancy">("net_profit");
  const [candidates, setCandidates] = useState<CandidateDraft[]>(() => [
    { id: 1, name: "Baseline", paramKey: defaultKey, paramValue: defaultKey ? String(strategyParams[defaultKey]) : "" },
  ]);

  useEffect(() => {
    getJson<{ jobs: StudyJob[] }>(`${experimentPath(runId)}/studies`)
      .then((res) => {
        setJobs(res.jobs);
        if (res.jobs[0]) setActiveJob(res.jobs[0]);
      })
      .catch((err: Error) => setError(err.message));
  }, [runId]);

  useEffect(() => {
    if (!activeJob || (activeJob.status !== "queued" && activeJob.status !== "running")) return;
    const timer = window.setInterval(() => {
      getJson<{ job: StudyJob }>(`/api/v1/studies/${encodeURIComponent(activeJob.job_id)}`)
        .then((res) => {
          setActiveJob(res.job);
          setJobs((old) => [res.job, ...old.filter((j) => j.job_id !== res.job.job_id)]);
        })
        .catch((err: Error) => setError(err.message));
    }, 600);
    return () => window.clearInterval(timer);
  }, [activeJob]);

  const busy = activeJob?.status === "queued" || activeJob?.status === "running";
  const parsedComms = useMemo(() => Array.from(new Set(parseList(commText))), [commText]);
  const parsedSlips = useMemo(() => Array.from(new Set(parseList(slipText))), [slipText]);
  const scenarioCount = parsedComms.length * parsedSlips.length;

  async function runCostStudy() {
    setError("");
    if (!parsedComms.length || !parsedSlips.length) {
      setError("Enter at least one non-negative commission and slippage value.");
      return;
    }
    if (scenarioCount > 20) {
      setError(`Grid has ${scenarioCount} scenarios; maximum allowed is 20.`);
      return;
    }
    try {
      const response = await fetch(`${experimentPath(runId)}/studies/cost-sensitivity`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ commission_values: parsedComms, slippage_values: parsedSlips }),
      });
      const body = await response.json() as { job?: StudyJob; detail?: string };
      if (!response.ok || !body.job) throw new Error(body.detail ?? `Request failed (${response.status})`);
      setActiveJob(body.job);
      setJobs((old) => [body.job!, ...old]);
    } catch (err) {
      setError((err as Error).message);
    }
  }

  async function runWalkForwardStudy() {
    setError("");
    try {
      const payloadCandidates = candidates.map((cand) => ({
        name: cand.name.trim() || "Candidate",
        parameters: cand.paramKey
          ? { [cand.paramKey]: parseParamValue(cand.paramValue, strategyParams[cand.paramKey]) }
          : {},
      }));
      const response = await fetch(`${experimentPath(runId)}/studies/walk-forward`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          candidates: payloadCandidates,
          train_sessions: trainSessions,
          test_sessions: testSessions,
          holdout_sessions: holdoutSessions,
          max_folds: maxFolds,
          training_mode: trainingMode,
          objective,
        }),
      });
      const body = await response.json() as { job?: StudyJob; detail?: string };
      if (!response.ok || !body.job) throw new Error(body.detail ?? `Request failed (${response.status})`);
      setActiveJob(body.job);
      setJobs((old) => [body.job!, ...old]);
    } catch (err) {
      setError((err as Error).message);
    }
  }

  const costResult = activeJob?.result?.kind === "cost_sensitivity" ? activeJob.result : null;
  const wfResult = activeJob?.result?.kind === "walk_forward" ? activeJob.result : null;

  return <div className="fixed inset-0 z-50 overflow-y-auto bg-black/75 p-3 md:p-8" role="dialog" aria-modal="true" aria-label="Research Lab">
    <div className="mx-auto max-w-[1250px] rounded-xl border border-slate-700 bg-[#101923] shadow-2xl">
      <header className="sticky top-0 z-10 flex items-center justify-between border-b border-slate-800 bg-[#101923] px-5 py-4">
        <div className="flex items-center gap-3">
          <FlaskConical size={20} className="text-amber-400" />
          <div>
            <h2 className="text-xl font-semibold text-white">Research Lab</h2>
            <p className="mt-0.5 text-xs text-slate-500">Read-only stress &amp; out-of-sample studies on exact saved bars ({runId})</p>
          </div>
        </div>
        <Button variant="ghost" size="icon" aria-label="Close Research Lab" onClick={onClose}><X size={18} /></Button>
      </header>

      <div className="space-y-5 p-5">
        {!experiment.has_market_data && (
          <div className="rounded-lg border border-amber-800/60 bg-amber-950/30 p-4 text-sm text-amber-200">
            This older experiment does not have a saved <code>market_data.parquet</code> snapshot. Run or re-run an experiment through the app to enable Cost Sensitivity and Walk-Forward studies.
          </div>
        )}

        {error && <div role="alert" className="rounded-md border border-rose-800 bg-rose-950/30 p-3 text-sm text-rose-300">{error}</div>}

        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 pb-3">
          <div className="flex gap-2">
            <Button variant={tab === "cost" ? "default" : "secondary"} size="sm" onClick={() => setTab("cost")}>Cost Sensitivity</Button>
            <Button variant={tab === "walkforward" ? "default" : "secondary"} size="sm" onClick={() => setTab("walkforward")}>Walk-Forward (Train → Test)</Button>
          </div>
          {jobs.length > 0 && (
            <select
              aria-label="Saved studies"
              className="rounded-md border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-slate-200"
              value={activeJob?.job_id ?? ""}
              onChange={(e) => {
                const picked = jobs.find((j) => j.job_id === e.target.value) ?? null;
                setActiveJob(picked);
                if (picked?.kind === "cost_sensitivity") setTab("cost");
                if (picked?.kind === "walk_forward") setTab("walkforward");
              }}
            >
              {jobs.map((j) => (
                <option key={j.job_id} value={j.job_id}>
                  {j.kind === "cost_sensitivity" ? "Cost Grid" : "Walk-Forward"} · {j.status} · {j.created_utc.slice(0, 19).replace("T", " ")}
                </option>
              ))}
            </select>
          )}
        </div>

        {tab === "cost" ? (
          <div className="space-y-4">
            <div className="grid gap-4 sm:grid-cols-2">
              <label className="text-xs text-slate-400">
                Commission / contract / side ($) — comma-separated
                <input className={`${inputClass} mt-1`} value={commText} onChange={(e) => setCommText(e.target.value)} />
              </label>
              <label className="text-xs text-slate-400">
                Slippage (points per fill) — comma-separated
                <input className={`${inputClass} mt-1`} value={slipText} onChange={(e) => setSlipText(e.target.value)} />
              </label>
            </div>
            <div className="flex flex-wrap items-center justify-between gap-3">
              <span className="text-xs text-slate-400">Scenarios in grid: <strong className={scenarioCount > 20 ? "text-rose-400" : "text-slate-200"}>{scenarioCount}</strong> / 20 max</span>
              <Button disabled={busy || !experiment.has_market_data || scenarioCount > 20} onClick={runCostStudy}>
                <Play size={14} />{busy ? "Running…" : "Run Cost Sensitivity"}
              </Button>
            </div>
          </div>
        ) : (
          <div className="space-y-4">
            <div className="grid gap-3 sm:grid-cols-3 lg:grid-cols-6">
              <label className="text-xs text-slate-400">Train sessions<input type="number" min={5} className={`${inputClass} mt-1`} value={trainSessions} onChange={(e) => setTrainSessions(Number(e.target.value) || 5)} /></label>
              <label className="text-xs text-slate-400">Test sessions<input type="number" min={5} className={`${inputClass} mt-1`} value={testSessions} onChange={(e) => setTestSessions(Number(e.target.value) || 5)} /></label>
              <label className="text-xs text-slate-400">Holdout sessions<input type="number" min={0} className={`${inputClass} mt-1`} value={holdoutSessions} onChange={(e) => setHoldoutSessions(Math.max(0, Number(e.target.value) || 0))} /></label>
              <label className="text-xs text-slate-400">Max folds (1–8)<input type="number" min={1} max={8} className={`${inputClass} mt-1`} value={maxFolds} onChange={(e) => setMaxFolds(Math.min(8, Math.max(1, Number(e.target.value) || 1)))} /></label>
              <label className="text-xs text-slate-400">Window mode
                <select className={`${inputClass} mt-1`} value={trainingMode} onChange={(e) => setTrainingMode(e.target.value as "rolling" | "expanding")}>
                  <option value="rolling">Rolling</option>
                  <option value="expanding">Expanding</option>
                </select>
              </label>
              <label className="text-xs text-slate-400">Train objective
                <select className={`${inputClass} mt-1`} value={objective} onChange={(e) => setObjective(e.target.value as typeof objective)}>
                  <option value="net_profit">Net profit</option>
                  <option value="sharpe">Sharpe</option>
                  <option value="profit_factor">Profit factor</option>
                  <option value="expectancy">Expectancy</option>
                </select>
              </label>
            </div>

            <div className="space-y-2 rounded-lg border border-slate-800 bg-slate-900/40 p-3">
              <div className="flex items-center justify-between">
                <span className="text-xs font-medium uppercase tracking-wider text-slate-400">Parameter Candidates ({candidates.length}/12)</span>
                <Button
                  size="sm"
                  variant="secondary"
                  disabled={candidates.length >= 12}
                  onClick={() => setCandidates((old) => [
                    ...old,
                    { id: Date.now(), name: `Candidate ${old.length + 1}`, paramKey: defaultKey, paramValue: defaultKey ? String(strategyParams[defaultKey]) : "" },
                  ])}
                >
                  <Plus size={14} /> Add candidate
                </Button>
              </div>
              <div className="space-y-2">
                {candidates.map((cand) => (
                  <div key={cand.id} className="grid items-center gap-2 sm:grid-cols-[1fr_1fr_140px_auto]">
                    <input className={inputClass} placeholder="Candidate label" value={cand.name} onChange={(e) => setCandidates((old) => old.map((c) => c.id === cand.id ? { ...c, name: e.target.value } : c))} />
                    <select
                      className={inputClass}
                      value={cand.paramKey}
                      onChange={(e) => {
                        const key = e.target.value;
                        setCandidates((old) => old.map((c) => c.id === cand.id ? { ...c, paramKey: key, paramValue: key ? String(strategyParams[key]) : "" } : c));
                      }}
                    >
                      <option value="">No override (baseline)</option>
                      {tunableKeys.map((key) => <option key={key} value={key}>{key}</option>)}
                    </select>
                    {cand.paramKey && typeof strategyParams[cand.paramKey] === "boolean" ? (
                      <select className={inputClass} value={cand.paramValue} onChange={(e) => setCandidates((old) => old.map((c) => c.id === cand.id ? { ...c, paramValue: e.target.value } : c))}>
                        <option value="true">true</option>
                        <option value="false">false</option>
                      </select>
                    ) : (
                      <input className={inputClass} disabled={!cand.paramKey} value={cand.paramValue} onChange={(e) => setCandidates((old) => old.map((c) => c.id === cand.id ? { ...c, paramValue: e.target.value } : c))} />
                    )}
                    <Button variant="ghost" size="icon" disabled={candidates.length <= 1} onClick={() => setCandidates((old) => old.filter((c) => c.id !== cand.id))} aria-label="Remove candidate">
                      <Trash2 size={14} />
                    </Button>
                  </div>
                ))}
              </div>
            </div>

            <div className="flex justify-end">
              <Button disabled={busy || !experiment.has_market_data} onClick={runWalkForwardStudy}>
                <Play size={14} />{busy ? "Running…" : "Run Walk-Forward Study"}
              </Button>
            </div>
          </div>
        )}

        {activeJob && (activeJob.status === "queued" || activeJob.status === "running") && (
          <div className="rounded-lg border border-slate-800 bg-slate-900/60 p-4 text-xs">
            <div className="flex justify-between text-slate-300">
              <span>Running {activeJob.kind === "cost_sensitivity" ? "cost sensitivity" : "walk-forward"}: {activeJob.label}</span>
              <span className="tabular-nums">{activeJob.completed} / {activeJob.total}</span>
            </div>
            <div className="mt-2 h-1.5 w-full overflow-hidden rounded bg-slate-800">
              <div className="h-full bg-amber-400 transition-all" style={{ width: `${Math.round((activeJob.completed / Math.max(1, activeJob.total)) * 100)}%` }} />
            </div>
          </div>
        )}

        {activeJob?.status === "failed" && (
          <div role="alert" className="rounded-md border border-rose-800 bg-rose-950/30 p-3 text-sm text-rose-300">
            Study failed: {activeJob.error}
          </div>
        )}

        {costResult && (
          <div className="space-y-4 border-t border-slate-800 pt-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-sm font-semibold text-white">Commission × Slippage Matrix</h3>
              <span className="text-xs text-slate-400">Baseline: ${costResult.baseline.commission_per_contract}/ct · {costResult.baseline.slippage} pts slip</span>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[600px] border-separate border-spacing-1 text-xs">
                <thead>
                  <tr className="text-slate-400">
                    <th className="px-2 py-1.5 text-left">Comm \ Slippage</th>
                    {costResult.slippages.map((slip) => <th key={slip} className="px-2 py-1.5 text-right">{slip} pts</th>)}
                  </tr>
                </thead>
                <tbody>
                  {costResult.commissions.map((comm) => (
                    <tr key={comm}>
                      <td className="px-2 py-2 font-medium text-slate-300">${comm.toFixed(2)}</td>
                      {costResult.slippages.map((slip) => {
                        const cell = costResult.rows.find((r) => r.commission_per_contract === comm && r.slippage === slip);
                        const pnl = cell?.net_profit ?? null;
                        const bg = pnl == null ? "transparent" : pnl >= 0 ? "rgba(55, 199, 162, 0.14)" : "rgba(238, 121, 117, 0.14)";
                        return (
                          <td key={slip} style={{ background: bg }} className="rounded px-2.5 py-2 text-right">
                            <div className={`font-semibold tabular-nums ${pnl == null ? "text-slate-400" : pnl >= 0 ? "text-emerald-300" : "text-rose-300"}`}>{money(pnl)}</div>
                            <div className="text-[11px] text-slate-400">PF {cell?.profit_factor?.toFixed(2) ?? "—"} · DD {money(cell?.max_drawdown)}</div>
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {costResult.break_even_brackets.length > 0 && (
              <div className="rounded-lg border border-slate-800 bg-slate-900/50 p-3 text-xs text-slate-300">
                <div className="mb-1 font-semibold text-amber-300">Observed break-even brackets</div>
                {costResult.break_even_brackets.map((b, i) => (
                  <div key={i}>
                    {b.axis === "slippage"
                      ? `At $${b.fixed_commission_per_contract?.toFixed(2)}/ct, net profit crosses $0 between ${b.interval[0]} and ${b.interval[1]} pts slippage.`
                      : `At ${b.fixed_slippage} pts slippage, net profit crosses $0 between $${b.interval[0].toFixed(2)} and $${b.interval[1].toFixed(2)}/ct.`}
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {wfResult && (
          <div className="space-y-4 border-t border-slate-800 pt-4">
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
              <div className="rounded-lg border border-slate-800 bg-slate-900/50 p-3"><div className="text-[11px] uppercase text-slate-500">Aggregate OOS Profit</div><div className={`mt-1 text-lg font-semibold tabular-nums ${(wfResult.aggregate_oos.net_profit ?? 0) >= 0 ? "text-emerald-400" : "text-rose-400"}`}>{money(wfResult.aggregate_oos.net_profit)}</div></div>
              <div className="rounded-lg border border-slate-800 bg-slate-900/50 p-3"><div className="text-[11px] uppercase text-slate-500">OOS Trades</div><div className="mt-1 text-lg font-semibold tabular-nums text-white">{wfResult.aggregate_oos.number_of_trades ?? 0}</div></div>
              <div className="rounded-lg border border-slate-800 bg-slate-900/50 p-3"><div className="text-[11px] uppercase text-slate-500">OOS Win Rate</div><div className="mt-1 text-lg font-semibold tabular-nums text-white">{percent(wfResult.aggregate_oos.win_rate)}</div></div>
              <div className="rounded-lg border border-slate-800 bg-slate-900/50 p-3"><div className="text-[11px] uppercase text-slate-500">OOS Profit Factor</div><div className="mt-1 text-lg font-semibold tabular-nums text-white">{wfResult.aggregate_oos.profit_factor?.toFixed(2) ?? "—"}</div></div>
              <div className="rounded-lg border border-slate-800 bg-slate-900/50 p-3"><div className="text-[11px] uppercase text-slate-500">OOS Max DD</div><div className="mt-1 text-lg font-semibold tabular-nums text-rose-400">{money(wfResult.aggregate_oos.max_drawdown)}</div></div>
            </div>

            {wfResult.folds.length > 0 && (
              <div className="h-[190px] w-full rounded-lg border border-slate-800 bg-slate-900/40 p-3">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={wfResult.folds.map((f) => ({ fold: f.fold, oos_pnl: f.oos_metrics.net_profit ?? 0 }))}>
                    <CartesianGrid stroke="#263545" vertical={false} />
                    <XAxis dataKey="fold" stroke="#8191a4" fontSize={10} tickLine={false} />
                    <YAxis stroke="#8191a4" fontSize={10} tickLine={false} tickFormatter={(v: number) => `$${Math.round(v)}`} width={48} />
                    <Tooltip contentStyle={{ background: "#152130", border: "1px solid #263545", borderRadius: 8 }} formatter={(v) => [money(Number(v)), "OOS Net Profit"]} />
                    <Bar dataKey="oos_pnl" maxBarSize={42} isAnimationActive={false}>
                      {wfResult.folds.map((f) => <Cell key={f.fold} fill={(f.oos_metrics.net_profit ?? 0) >= 0 ? "#37c7a2" : "#ee7975"} />)}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
            )}

            <div className="overflow-x-auto">
              <table className="w-full min-w-[780px] text-xs">
                <thead className="border-b border-slate-800 text-slate-500">
                  <tr>
                    <th className="py-2 text-left">Fold</th>
                    <th className="py-2 text-left">Train Window</th>
                    <th className="py-2 text-left">Test Window</th>
                    <th className="py-2 text-left">Frozen Winner</th>
                    <th className="py-2 text-right">Train {wfResult.objective}</th>
                    <th className="py-2 text-right">OOS Trades</th>
                    <th className="py-2 text-right">OOS Net P&amp;L</th>
                    <th className="py-2 text-right">OOS PF</th>
                  </tr>
                </thead>
                <tbody>
                  {[...wfResult.folds, ...(wfResult.holdout ? [wfResult.holdout] : [])].map((f) => (
                    <tr key={f.fold} className={`border-t border-slate-800/70 ${f.is_holdout ? "bg-amber-400/5" : ""}`}>
                      <td className="py-2 font-medium text-slate-200">{f.fold}</td>
                      <td className="py-2 text-slate-400">{f.train_start} → {f.train_end}</td>
                      <td className="py-2 text-slate-400">{f.test_start} → {f.test_end}</td>
                      <td className="py-2 text-amber-300">{f.selected_candidate}</td>
                      <td className="py-2 text-right tabular-nums text-slate-300">
                        {wfResult.objective === "net_profit" || wfResult.objective === "expectancy"
                          ? money(f.train_metrics[wfResult.objective])
                          : f.train_metrics[wfResult.objective]?.toFixed(2) ?? "—"}
                      </td>
                      <td className="py-2 text-right tabular-nums text-slate-300">{f.oos_metrics.number_of_trades ?? 0}</td>
                      <td className={`py-2 text-right font-medium tabular-nums ${(f.oos_metrics.net_profit ?? 0) >= 0 ? "text-emerald-400" : "text-rose-400"}`}>{money(f.oos_metrics.net_profit)}</td>
                      <td className="py-2 text-right tabular-nums text-slate-300">{f.oos_metrics.profit_factor?.toFixed(2) ?? "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </div>
    </div>
  </div>;
}
