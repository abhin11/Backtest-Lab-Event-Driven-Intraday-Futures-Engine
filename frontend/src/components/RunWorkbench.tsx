import { useEffect, useMemo, useRef, useState } from "react";
import { Play, Save, SlidersHorizontal, Sparkles, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { getJson } from "@/lib/api";

type Scalar = string | number | boolean | null;
type Section = Record<string, Scalar>;
type DataConfig = {
  source: string;
  path: string;
  folder: string;
  pattern: string;
  interval: string;
  source_timezone: string;
  target_timezone: string;
  timestamps_are_bar_end: boolean;
  source_bar_interval?: string;
  yfinance?: Section;
  [key: string]: Scalar | Section | undefined;
};
type Config = {
  experiment: { name: string; tags?: string[] };
  strategy: { name: string; parameters: Section; filters: Record<string, boolean> };
  data: DataConfig;
  execution: Section;
  risk: Section;
  output: Section;
};
type Strategy = {
  key: string;
  label: string;
  description: string;
  parameters: Section;
  filters: Record<string, boolean>;
  required_data_interval: string | null;
};
type ConfigResponse = { config: Config };
type StrategiesResponse = { strategies: Strategy[] };
type ConfigsResponse = { names: string[] };
type LocalFile = { path: string; label: string; category: string };
type DataFilesResponse = { files: LocalFile[]; has_continuous_mes: boolean };
type Validated = { config: Config; yaml: string };
type RunJob = {
  job_id: string;
  status: "queued" | "running" | "completed" | "failed";
  phase: string;
  run_id: string | null;
  error: string | null;
};
type AsyncRunResponse = { job: RunJob; detail?: string };
type ConfigTab = "filters" | "parameters" | "risk" | "advanced";

const UPPER_WORDS = new Set(["orb", "vwap", "ema", "sma", "atr", "adx", "rvol", "rth", "ny", "ist", "utc", "id", "or"]);

function formatLabel(key: string): string {
  return key
    .split("_")
    .filter(Boolean)
    .map((word) => (UPPER_WORDS.has(word.toLowerCase()) ? word.toUpperCase() : word[0].toUpperCase() + word.slice(1)))
    .join(" ");
}

const inputClass =
  "w-full rounded-lg border border-slate-700/90 bg-slate-900/90 px-3 py-2 text-sm text-slate-100 outline-none transition-colors focus:border-amber-400";

const numericNullable = new Set([
  "quantity",
  "fixed_quantity",
  "max_risk_per_trade",
  "max_daily_loss",
  "max_drawdown",
  "target_range_multiple",
  "min_opening_range",
  "max_opening_range",
]);

const choices: Record<string, (string | number)[]> = {
  setup: ["both", "range_boundary", "vwap_deviation"],
  signal_timeframe_minutes: [1, 5],
  breakeven_trigger_mode: ["target_fraction", "initial_r"],
  speed_milestone_mode: ["points", "initial_r"],
  runner_exit_mode: ["target_or_trail", "trail_only"],
  intrabar_priority: ["stop", "target"],
  sizing_mode: ["fixed", "percent"],
};

const COMMON_TIMEZONES = ["America/New_York", "Asia/Kolkata", "UTC", "Europe/London", "America/Chicago"];

function ToggleSwitch({
  checked,
  onChange,
  label,
}: {
  checked: boolean;
  onChange: (next: boolean) => void;
  label: string;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      onClick={() => onChange(!checked)}
      className={cn(
        "flex w-full items-center justify-between gap-3 rounded-lg border px-3 py-2.5 text-left text-sm transition-colors",
        checked
          ? "border-amber-400/30 bg-amber-400/[0.06] text-slate-100"
          : "border-slate-800/90 bg-slate-900/50 text-slate-400 hover:border-slate-700 hover:text-slate-200",
      )}
    >
      <span className="truncate">{label}</span>
      <span
        className={cn(
          "relative inline-flex h-5 w-9 shrink-0 items-center rounded-full transition-colors",
          checked ? "bg-amber-400" : "bg-slate-700",
        )}
      >
        <span
          className={cn(
            "inline-block h-3.5 w-3.5 transform rounded-full bg-slate-950 transition-transform",
            checked ? "translate-x-[18px]" : "translate-x-1",
          )}
        />
      </span>
    </button>
  );
}

function Field({ name, value, onChange }: { name: string; value: Scalar; onChange: (value: Scalar) => void }) {
  if (typeof value === "boolean") {
    return <ToggleSwitch checked={value} onChange={onChange} label={formatLabel(name)} />;
  }
  if (choices[name]) {
    return (
      <label className="block text-xs text-slate-400">
        {formatLabel(name)}
        <select
          className={`${inputClass} mt-1`}
          value={String(value ?? "")}
          onChange={(event) => onChange(typeof value === "number" ? Number(event.target.value) : event.target.value)}
        >
          {choices[name].map((choice) => (
            <option key={choice} value={String(choice)}>
              {typeof choice === "number" ? `${choice}` : formatLabel(choice)}
            </option>
          ))}
        </select>
      </label>
    );
  }
  const numeric = typeof value === "number" || (value === null && numericNullable.has(name));
  return (
    <label className="block text-xs text-slate-400">
      {formatLabel(name)}
      <input
        className={`${inputClass} mt-1`}
        type={numeric ? "number" : "text"}
        step={numeric ? "any" : undefined}
        value={value ?? ""}
        onChange={(event) => {
          if (!numeric) {
            onChange(event.target.value);
            return;
          }
          if (event.target.value === "") {
            onChange(null);
            return;
          }
          const parsed = Number(event.target.value);
          if (Number.isFinite(parsed)) onChange(parsed);
        }}
      />
    </label>
  );
}

function groupFilterEntries(entries: Array<[string, boolean]>) {
  const exitKeys = ["breakeven", "speed_exit", "trailing", "fixed_point_stop", "fixed_point_target"];
  const entryFilters: Array<[string, boolean]> = [];
  const exitFilters: Array<[string, boolean]> = [];
  for (const pair of entries) {
    if (exitKeys.some((token) => pair[0].includes(token))) exitFilters.push(pair);
    else entryFilters.push(pair);
  }
  return { entryFilters, exitFilters };
}

function groupParameterEntries(entries: Array<[string, Scalar]>) {
  const groups: Record<string, Array<[string, Scalar]>> = {
    "Session & Timeframe": [],
    "Signals & Indicators": [],
    "Stops, Targets & Exits": [],
    "Trade Controls": [],
  };
  for (const [key, value] of entries) {
    if (
      key.includes("session_") ||
      key.includes("time") ||
      key === "opening_range_minutes" ||
      key === "classification_time" ||
      key === "entry_cutoff" ||
      key === "force_flat_time"
    ) {
      groups["Session & Timeframe"].push([key, value]);
    } else if (
      key.includes("stop") ||
      key.includes("target") ||
      key.includes("risk_reward") ||
      key.includes("breakeven") ||
      key.includes("speed") ||
      key.includes("slow_") ||
      key.includes("trailing") ||
      key.includes("runner") ||
      key === "tick_size"
    ) {
      groups["Stops, Targets & Exits"].push([key, value]);
    } else if (key.startsWith("max_") || key.startsWith("trade_")) {
      groups["Trade Controls"].push([key, value]);
    } else {
      groups["Signals & Indicators"].push([key, value]);
    }
  }
  return Object.entries(groups).filter(([, items]) => items.length > 0);
}

function suggestNextRunName(baseName: string, existingNames: string[]): string {
  const raw = (baseName || "Backtest run").trim();
  const root = raw.replace(/\s+test\s+\d+$/i, "").trim() || "Backtest run";
  const escaped = root.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const matcher = new RegExp(`^${escaped}(?:\\s+test\\s+(\\d+))?$`, "i");
  let highest = 0;
  for (const item of existingNames) {
    const match = matcher.exec((item || "").trim());
    if (!match) continue;
    const num = match[1] ? Number(match[1]) : 1;
    if (Number.isFinite(num) && num > highest) highest = num;
  }
  return highest === 0 ? root : `${root} test ${highest + 1}`;
}

export function RunWorkbench({
  onClose,
  onFinished,
  initialConfig,
  initialPresetName,
  existingRunNames = [],
}: {
  onClose: () => void;
  onFinished: (id: string) => void;
  initialConfig?: unknown;
  initialPresetName?: string | null;
  existingRunNames?: string[];
}) {
  const [names, setNames] = useState<string[]>([]);
  const [selectedName, setSelectedName] = useState(
    initialPresetName ? initialPresetName : initialConfig ? "__selected_run__" : "",
  );
  const [strategies, setStrategies] = useState<Strategy[]>([]);
  const [localFiles, setLocalFiles] = useState<LocalFile[]>([]);
  const [hasContinuousMes, setHasContinuousMes] = useState(false);
  const [config, setConfig] = useState<Config | null>(() => {
    if (!initialConfig) return null;
    const cloned = structuredClone(initialConfig as Config);
    cloned.experiment = {
      ...cloned.experiment,
      name: suggestNextRunName(cloned.experiment?.name ?? "", existingRunNames),
    };
    return cloned;
  });
  const [upload, setUpload] = useState<File | null>(null);
  const [saveName, setSaveName] = useState("");
  const [activeTab, setActiveTab] = useState<ConfigTab>("filters");
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);
  const unmountedRef = useRef(false);
  const nameEditedRef = useRef(false);

  useEffect(() => {
    unmountedRef.current = false;
    return () => {
      unmountedRef.current = true;
    };
  }, []);

  useEffect(() => {
    Promise.all([
      getJson<ConfigsResponse>("/api/v1/configs"),
      getJson<StrategiesResponse>("/api/v1/strategies"),
      getJson<DataFilesResponse>("/api/v1/data-files"),
    ])
      .then(([saved, catalog, dataFiles]) => {
        setNames(saved.names);
        if (!initialConfig && !initialPresetName) {
          setSelectedName(saved.names.includes("default.yaml") ? "default.yaml" : saved.names[0] ?? "");
        }
        setStrategies(catalog.strategies);
        setLocalFiles(dataFiles.files);
        setHasContinuousMes(dataFiles.has_continuous_mes);
      })
      .catch((cause: Error) => setError(cause.message));
  }, []);

  useEffect(() => {
    if (!selectedName || selectedName === "__selected_run__") return;
    const controller = new AbortController();
    getJson<ConfigResponse>(`/api/v1/configs/${encodeURIComponent(selectedName)}`, controller.signal)
      .then((response) => {
        const next = response.config;
        if (
          selectedName === "default.yaml" &&
          !initialConfig &&
          next.data.source === "file" &&
          !localFiles.some((item) => item.path === next.data.path)
        ) {
          next.data = {
            ...next.data,
            source: localFiles.length ? "file" : "upload",
            path: localFiles[0]?.path ?? next.data.path,
          };
        }
        next.experiment = {
          ...next.experiment,
          name: suggestNextRunName(next.experiment?.name ?? "", existingRunNames),
        };
        nameEditedRef.current = false;
        setConfig(next);
        setUpload(null);
        setError("");
      })
      .catch((cause: Error) => {
        if (!controller.signal.aborted) setError(cause.message);
      });
    return () => controller.abort();
  }, [selectedName, localFiles]);

  function changeSection(section: "execution" | "risk" | "data" | "output", key: string, value: Scalar) {
    setConfig((old) => (old ? { ...old, [section]: { ...old[section], [key]: value } } : old));
  }

  function changeStrategyField(section: "parameters" | "filters", key: string, value: Scalar) {
    setConfig((old) =>
      old
        ? { ...old, strategy: { ...old.strategy, [section]: { ...old.strategy[section], [key]: value } } }
        : old,
    );
  }

  function applyMarketSession(preset: "us" | "nse") {
    setConfig((old) => {
      if (!old) return old;
      const nextParams = { ...old.strategy.parameters };
      if (preset === "nse") {
        if ("session_start" in nextParams) nextParams.session_start = "09:15";
        if ("session_end" in nextParams) nextParams.session_end = "15:30";
        if ("entry_cutoff" in nextParams) nextParams.entry_cutoff = "15:00";
        if ("force_flat_time" in nextParams) nextParams.force_flat_time = "15:20";
        if ("tick_size" in nextParams) nextParams.tick_size = 0.05;
        return {
          ...old,
          strategy: { ...old.strategy, parameters: nextParams },
          data: { ...old.data, source_timezone: "Asia/Kolkata", target_timezone: "Asia/Kolkata" },
          execution: { ...old.execution, tick_size: 0.05 },
        };
      }
      if ("session_start" in nextParams) nextParams.session_start = "09:30";
      if ("session_end" in nextParams) nextParams.session_end = "16:00";
      if ("entry_cutoff" in nextParams) nextParams.entry_cutoff = "15:30";
      if ("force_flat_time" in nextParams) nextParams.force_flat_time = "15:55";
      if ("tick_size" in nextParams) nextParams.tick_size = 0.25;
      return {
        ...old,
        strategy: { ...old.strategy, parameters: nextParams },
        data: { ...old.data, target_timezone: "America/New_York" },
        execution: { ...old.execution, tick_size: 0.25 },
      };
    });
  }

  function switchStrategy(key: string) {
    const spec = strategies.find((item) => item.key === key);
    if (!spec) return;
    setConfig((old) => {
      if (!old) return old;
      const nextParams = { ...spec.parameters };
      // Preserve NSE session hours if the user is configured for Asia/Kolkata
      if (old.data.target_timezone === "Asia/Kolkata") {
        if ("session_start" in nextParams) nextParams.session_start = old.strategy.parameters.session_start ?? "09:15";
        if ("session_end" in nextParams) nextParams.session_end = old.strategy.parameters.session_end ?? "15:30";
        if ("entry_cutoff" in nextParams) nextParams.entry_cutoff = old.strategy.parameters.entry_cutoff ?? "15:00";
        if ("force_flat_time" in nextParams) nextParams.force_flat_time = old.strategy.parameters.force_flat_time ?? "15:20";
        if ("tick_size" in nextParams && typeof old.execution.tick_size === "number") {
          nextParams.tick_size = old.execution.tick_size;
        }
      }
      return {
        ...old,
        experiment: nameEditedRef.current
          ? old.experiment
          : { ...old.experiment, name: suggestNextRunName(`${spec.label} baseline`, existingRunNames) },
        strategy: { name: key, parameters: nextParams, filters: { ...spec.filters } },
        data: { ...old.data, interval: spec.required_data_interval ?? "1min" },
      };
    });
  }

  function switchDataSource(source: string) {
    setUpload(null);
    setConfig((old) =>
      old
        ? {
            ...old,
            data: {
              ...old.data,
              source,
              ...(source === "folder"
                ? {
                    folder: "input",
                    pattern: "MES *.Last.txt",
                    back_adjust: true,
                    exclude_incomplete_rth_sessions: true,
                    expected_rth_bars: 390,
                  }
                : {}),
              ...(source === "file" && !localFiles.some((item) => item.path === old.data.path)
                ? { path: localFiles[0]?.path ?? old.data.path }
                : {}),
            },
          }
        : old,
    );
  }

  async function validate(): Promise<Validated> {
    if (!config) throw new Error("Setup is still loading");
    const response = await fetch("/api/v1/configs/validate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ config }),
    });
    const body = (await response.json()) as Validated & { detail?: string };
    if (!response.ok) throw new Error(body.detail ?? `Validation failed (${response.status})`);
    return body;
  }

  async function run() {
    setBusy(true);
    setError("");
    setStatus("Validating setup…");
    try {
      const { config: checked } = await validate();
      if (checked.data.source === "upload" && !upload) {
        throw new Error("Choose a CSV, Parquet, or NinjaTrader TXT file");
      }
      setStatus("Submitting backtest job…");
      let response: Response;
      if (checked.data.source === "upload") {
        const form = new FormData();
        form.append("config_json", JSON.stringify(checked));
        form.append("file", upload!);
        response = await fetch("/api/v1/runs/upload/async", { method: "POST", body: form });
      } else {
        response = await fetch("/api/v1/runs/async", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ config: checked }),
        });
      }
      const body = (await response.json()) as AsyncRunResponse & { detail?: string };
      if (!response.ok || !body.job) throw new Error(body.detail ?? `Run failed (${response.status})`);

      let job = body.job;
      while (job.status === "queued" || job.status === "running") {
        if (unmountedRef.current) return;
        setStatus(`${job.phase || "Running Python backtest"}…`);
        await new Promise((resolve) => window.setTimeout(resolve, 400));
        if (unmountedRef.current) return;
        const poll = await getJson<{ job: RunJob }>(`/api/v1/run-jobs/${encodeURIComponent(job.job_id)}`);
        job = poll.job;
      }
      if (unmountedRef.current) return;
      if (job.status === "failed" || !job.run_id) {
        throw new Error(job.error ?? "Backtest job failed");
      }
      onFinished(job.run_id);
    } catch (cause) {
      if (!unmountedRef.current) setError((cause as Error).message);
    } finally {
      if (!unmountedRef.current) {
        setBusy(false);
        setStatus("");
      }
    }
  }

  async function save() {
    setBusy(true);
    setError("");
    try {
      const { config: checked } = await validate();
      const trimmed = saveName.trim();
      if (!trimmed) throw new Error("Enter a name for the new YAML setup");
      const name = trimmed.endsWith(".yaml") ? trimmed : `${trimmed}.yaml`;
      const response = await fetch("/api/v1/configs", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, config: checked }),
      });
      const body = (await response.json()) as { detail?: string };
      if (!response.ok) throw new Error(body.detail ?? `Save failed (${response.status})`);
      setNames((old) => Array.from(new Set([...old, name])).sort());
      setStatus(`Saved ${name}. It is now available in the Preset selector.`);
    } catch (cause) {
      setError((cause as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const spec = strategies.find((item) => item.key === config?.strategy.name);
  const filterEntries = Object.entries(config?.strategy.filters ?? {});
  const activeFilterCount = filterEntries.filter(([, enabled]) => enabled).length;
  const { entryFilters, exitFilters } = useMemo(() => groupFilterEntries(filterEntries), [config?.strategy.filters]);
  const paramGroups = useMemo(
    () => groupParameterEntries(Object.entries(config?.strategy.parameters ?? {})),
    [config?.strategy.parameters],
  );
  const isNseSession = config?.data.target_timezone === "Asia/Kolkata";
  const datasetSummary =
    config?.data.source === "upload"
      ? upload?.name || "File upload"
      : config?.data.source === "folder"
        ? "Continuous MES folder"
        : config?.data.source === "yfinance"
          ? String(config.data.yfinance?.ticker ?? "Yahoo Finance")
          : (config?.data.path?.split(/[/\\]/).pop() ?? "Dataset");

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-3 backdrop-blur-xs sm:p-6"
      role="dialog"
      aria-modal="true"
      aria-label="Configure backtest"
      onClick={(event) => {
        if (event.target === event.currentTarget && !busy) onClose();
      }}
    >
      <div className="flex max-h-[92vh] w-full max-w-[1040px] flex-col overflow-hidden rounded-2xl border border-slate-700/80 bg-[#0e1520] shadow-2xl">
        {/* Sticky Header */}
        <header className="flex shrink-0 items-center justify-between gap-4 border-b border-slate-800 px-6 py-4">
          <div className="flex items-center gap-3">
            <div className="grid h-9 w-9 place-items-center rounded-lg bg-amber-400/12 text-amber-300 ring-1 ring-amber-400/25">
              <SlidersHorizontal size={16} />
            </div>
            <div>
              <h2 className="text-lg font-semibold text-white">New backtest</h2>
              <p className="text-xs text-slate-500">Configure strategy rules, data source, and risk without editing code</p>
            </div>
          </div>
          <Button variant="ghost" size="icon" aria-label="Close setup" onClick={onClose}>
            <X size={18} />
          </Button>
        </header>

        {/* Scrollable Body */}
        <div className="min-h-0 flex-1 space-y-5 overflow-y-auto px-6 py-5">
          {error && (
            <div role="alert" className="rounded-lg border border-rose-800 bg-rose-950/35 p-3 text-sm text-rose-300">
              {error}
            </div>
          )}
          {status && (
            <div className="rounded-lg border border-emerald-800 bg-emerald-950/35 p-3 text-sm text-emerald-300">
              {status}
            </div>
          )}

          {config && (
            <>
              {/* Quick-start Preset & Market Session Bar */}
              <div className="grid gap-3 rounded-xl border border-slate-800/90 bg-slate-900/45 p-4 md:grid-cols-3">
                <label className="text-xs text-slate-400">
                  <span className="flex items-center gap-1.5 font-medium text-slate-300">
                    <Sparkles size={12} className="text-amber-300" />
                    Preset setup
                  </span>
                  <select
                    className={`${inputClass} mt-1.5`}
                    value={selectedName}
                    onChange={(event) => {
                      setSelectedName(event.target.value);
                      if (event.target.value === "__selected_run__" && initialConfig) {
                        const cloned = structuredClone(initialConfig as Config);
                        cloned.experiment = {
                          ...cloned.experiment,
                          name: suggestNextRunName(cloned.experiment?.name ?? "", existingRunNames),
                        };
                        nameEditedRef.current = false;
                        setConfig(cloned);
                      }
                    }}
                  >
                    {initialConfig ? <option value="__selected_run__">Selected experiment</option> : null}
                    {names.map((name) => (
                      <option key={name}>{name}</option>
                    ))}
                  </select>
                </label>

                <label className="text-xs text-slate-400">
                  <span className="font-medium text-slate-300">Run name</span>
                  <input
                    className={`${inputClass} mt-1.5`}
                    value={config.experiment.name}
                    onChange={(event) => {
                      nameEditedRef.current = true;
                      setConfig({ ...config, experiment: { ...config.experiment, name: event.target.value } });
                    }}
                    placeholder="e.g. ORB VWAP baseline"
                  />
                </label>

                <div className="text-xs text-slate-400">
                  <span className="font-medium text-slate-300">Market session hours</span>
                  <div className="mt-1.5 grid grid-cols-2 rounded-lg border border-slate-800 bg-slate-950/60 p-0.5">
                    <button
                      type="button"
                      onClick={() => applyMarketSession("us")}
                      className={cn(
                        "rounded-md px-2 py-2 text-xs font-medium transition-colors",
                        !isNseSession ? "bg-slate-800 text-white" : "text-slate-400 hover:text-slate-200",
                      )}
                    >
                      US RTH (ET)
                    </button>
                    <button
                      type="button"
                      onClick={() => applyMarketSession("nse")}
                      className={cn(
                        "rounded-md px-2 py-2 text-xs font-medium transition-colors",
                        isNseSession ? "bg-amber-400/20 text-amber-200" : "text-slate-400 hover:text-slate-200",
                      )}
                    >
                      NSE Nifty (IST)
                    </button>
                  </div>
                </div>
              </div>

              {/* 2-Column Core Cards: Strategy | Market Data */}
              <div className="grid gap-4 md:grid-cols-2">
                <section className="rounded-xl border border-slate-800 bg-slate-900/35 p-4">
                  <div className="mb-3 flex items-center justify-between">
                    <h3 className="text-sm font-semibold text-white">1. Strategy</h3>
                    <span className="rounded bg-slate-800 px-2 py-0.5 text-[11px] text-slate-400">
                      {spec?.required_data_interval ?? "1min"} bars
                    </span>
                  </div>
                  <select
                    className={inputClass}
                    value={config.strategy.name}
                    onChange={(event) => switchStrategy(event.target.value)}
                  >
                    {strategies.map((item) => (
                      <option key={item.key} value={item.key}>
                        {item.label}
                      </option>
                    ))}
                  </select>
                  {spec?.description && (
                    <p className="mt-2.5 text-xs leading-relaxed text-slate-400">{spec.description}</p>
                  )}
                </section>

                <section className="rounded-xl border border-slate-800 bg-slate-900/35 p-4">
                  <div className="mb-3 flex items-center justify-between">
                    <h3 className="text-sm font-semibold text-white">2. Market data</h3>
                    <span className="text-[11px] text-slate-500">{config.data.target_timezone || "America/New_York"}</span>
                  </div>

                  <div className="grid gap-3 sm:grid-cols-2">
                    <label className="text-xs text-slate-400">
                      Data source
                      <select
                        className={`${inputClass} mt-1`}
                        value={String(config.data.source)}
                        onChange={(event) => switchDataSource(event.target.value)}
                      >
                        <option value="file">File in input folder</option>
                        {hasContinuousMes && <option value="folder">Full MES quarterly folder</option>}
                        <option value="upload">Upload from computer</option>
                        <option value="yfinance">Yahoo Finance</option>
                        {config.data.source === "folder" && !hasContinuousMes && (
                          <option value="folder">Saved folder setup</option>
                        )}
                      </select>
                    </label>

                    <label className="text-xs text-slate-400">
                      Display timezone
                      <select
                        className={`${inputClass} mt-1`}
                        value={
                          COMMON_TIMEZONES.includes(String(config.data.target_timezone))
                            ? String(config.data.target_timezone)
                            : "__custom__"
                        }
                        onChange={(event) => {
                          if (event.target.value !== "__custom__") {
                            changeSection("data", "target_timezone", event.target.value);
                          }
                        }}
                      >
                        <option value="America/New_York">New York (America/New_York)</option>
                        <option value="Asia/Kolkata">India (Asia/Kolkata)</option>
                        <option value="UTC">UTC</option>
                        <option value="Europe/London">London (Europe/London)</option>
                        <option value="America/Chicago">Chicago (America/Chicago)</option>
                        {!COMMON_TIMEZONES.includes(String(config.data.target_timezone)) && (
                          <option value="__custom__">{config.data.target_timezone}</option>
                        )}
                      </select>
                    </label>

                    {config.data.source === "file" && (
                      <label className="text-xs text-slate-400 sm:col-span-2">
                        Dataset
                        <select
                          className={`${inputClass} mt-1`}
                          value={config.data.path ?? ""}
                          onChange={(event) => changeSection("data", "path", event.target.value)}
                        >
                          {!localFiles.some((item) => item.path === config.data.path) && (
                            <option value={config.data.path}>{config.data.path || "Choose a file"}</option>
                          )}
                          {["Quarterly MES", "Monthly MES", "Other files"].map((category) => (
                            <optgroup key={category} label={category}>
                              {localFiles
                                .filter((item) => item.category === category)
                                .map((item) => (
                                  <option key={item.path} value={item.path}>
                                    {item.label}
                                  </option>
                                ))}
                            </optgroup>
                          ))}
                        </select>
                      </label>
                    )}

                    {config.data.source === "upload" && (
                      <label className="text-xs text-slate-400 sm:col-span-2">
                        Upload CSV, Parquet, or NinjaTrader TXT
                        <input
                          className={`${inputClass} mt-1`}
                          type="file"
                          accept=".csv,.parquet,.pq,.txt"
                          onChange={(event) => setUpload(event.target.files?.[0] ?? null)}
                        />
                      </label>
                    )}

                    {config.data.source === "folder" && (
                      <p className="text-xs text-slate-400 sm:col-span-2">
                        Combines all MES quarterly files in <code className="text-slate-300">input/</code> (back-adjusted).
                      </p>
                    )}

                    {config.data.source === "yfinance" &&
                      Object.entries(config.data.yfinance ?? {}).map(([key, value]) => (
                        <Field
                          key={key}
                          name={key}
                          value={value}
                          onChange={(next) =>
                            setConfig((old) =>
                              old
                                ? { ...old, data: { ...old.data, yfinance: { ...old.data.yfinance, [key]: next } } }
                                : old,
                            )
                          }
                        />
                      ))}
                  </div>

                  {config.data.source === "file" &&
                    config.data.path?.startsWith("input/") &&
                    !localFiles.some((item) => item.path === config.data.path) && (
                      <p className="mt-2.5 text-xs text-amber-300">
                        This saved file is missing. Choose another dataset or upload it.
                      </p>
                    )}
                </section>
              </div>

              {/* Clean Tabbed Configuration Workspace */}
              <div className="rounded-xl border border-slate-800 bg-slate-900/30">
                <div className="flex flex-wrap gap-1 border-b border-slate-800 px-3 pt-2.5">
                  {([
                    ["filters", `Filters (${activeFilterCount}/${filterEntries.length})`],
                    ["parameters", `Parameters (${Object.keys(config.strategy.parameters).length})`],
                    ["risk", "Risk & Execution"],
                    ["advanced", "Data, Output & Save"],
                  ] as const).map(([tabKey, tabLabel]) => (
                    <button
                      key={tabKey}
                      type="button"
                      onClick={() => setActiveTab(tabKey)}
                      className={cn(
                        "border-b-2 px-3.5 pb-2.5 pt-1 text-xs font-medium transition-colors",
                        activeTab === tabKey
                          ? "border-amber-400 text-amber-300"
                          : "border-transparent text-slate-400 hover:text-slate-200",
                      )}
                    >
                      {tabLabel}
                    </button>
                  ))}
                </div>

                <div className="p-4">
                  {activeTab === "filters" && (
                    <div className="space-y-5">
                      {filterEntries.length === 0 ? (
                        <p className="text-sm text-slate-500">This strategy has no toggleable filters.</p>
                      ) : (
                        <>
                          {entryFilters.length > 0 && (
                            <div>
                              <h4 className="mb-2.5 text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-400">
                                Opening Range &amp; Trend Filters
                              </h4>
                              <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
                                {entryFilters.map(([key, value]) => (
                                  <ToggleSwitch
                                    key={key}
                                    checked={value}
                                    label={formatLabel(key)}
                                    onChange={(next) => changeStrategyField("filters", key, next)}
                                  />
                                ))}
                              </div>
                            </div>
                          )}

                          {exitFilters.length > 0 && (
                            <div>
                              <h4 className="mb-2.5 text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-400">
                                Stops, Breakeven &amp; Exit Controls
                              </h4>
                              <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
                                {exitFilters.map(([key, value]) => (
                                  <ToggleSwitch
                                    key={key}
                                    checked={value}
                                    label={formatLabel(key)}
                                    onChange={(next) => changeStrategyField("filters", key, next)}
                                  />
                                ))}
                              </div>
                            </div>
                          )}
                        </>
                      )}
                    </div>
                  )}

                  {activeTab === "parameters" && (
                    <div className="space-y-5">
                      {paramGroups.map(([groupTitle, items]) => (
                        <div key={groupTitle}>
                          <h4 className="mb-2.5 text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-400">
                            {groupTitle}
                          </h4>
                          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                            {items.map(([key, value]) => (
                              <Field
                                key={key}
                                name={key}
                                value={value}
                                onChange={(next) => changeStrategyField("parameters", key, next)}
                              />
                            ))}
                          </div>
                        </div>
                      ))}
                    </div>
                  )}

                  {activeTab === "risk" && (
                    <div className="grid gap-6 lg:grid-cols-2">
                      <div>
                        <h4 className="mb-3 text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-400">
                          Risk &amp; Position Sizing
                        </h4>
                        <div className="grid gap-3 sm:grid-cols-2">
                          {Object.entries(config.risk).map(([key, value]) => (
                            <Field
                              key={key}
                              name={key}
                              value={value}
                              onChange={(next) => changeSection("risk", key, next)}
                            />
                          ))}
                        </div>
                      </div>

                      <div>
                        <h4 className="mb-3 text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-400">
                          Execution &amp; Transaction Costs
                        </h4>
                        <div className="grid gap-3 sm:grid-cols-2">
                          {Object.entries(config.execution).map(([key, value]) => (
                            <Field
                              key={key}
                              name={key}
                              value={value}
                              onChange={(next) => changeSection("execution", key, next)}
                            />
                          ))}
                        </div>
                      </div>
                    </div>
                  )}

                  {activeTab === "advanced" && (
                    <div className="space-y-5">
                      <div>
                        <h4 className="mb-3 text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-400">
                          Data Ingestion &amp; Resampling
                        </h4>
                        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                          <Field
                            name="interval"
                            value={config.data.interval}
                            onChange={(value) => changeSection("data", "interval", value)}
                          />
                          <Field
                            name="source_timezone"
                            value={config.data.source_timezone}
                            onChange={(value) => changeSection("data", "source_timezone", value)}
                          />
                          <Field
                            name="target_timezone"
                            value={config.data.target_timezone}
                            onChange={(value) => changeSection("data", "target_timezone", value)}
                          />
                          <Field
                            name="source_bar_interval"
                            value={config.data.source_bar_interval ?? "1min"}
                            onChange={(value) => changeSection("data", "source_bar_interval", value)}
                          />
                          <Field
                            name="timestamps_are_bar_end"
                            value={config.data.timestamps_are_bar_end}
                            onChange={(value) => changeSection("data", "timestamps_are_bar_end", value)}
                          />
                          {config.data.source === "file" && (
                            <Field
                              name="path"
                              value={config.data.path}
                              onChange={(value) => changeSection("data", "path", value)}
                            />
                          )}
                          {config.data.source === "folder" && (
                            <>
                              <Field
                                name="folder"
                                value={config.data.folder}
                                onChange={(value) => changeSection("data", "folder", value)}
                              />
                              <Field
                                name="pattern"
                                value={config.data.pattern}
                                onChange={(value) => changeSection("data", "pattern", value)}
                              />
                              <Field
                                name="expected_rth_bars"
                                value={Number(config.data.expected_rth_bars ?? 390)}
                                onChange={(value) => changeSection("data", "expected_rth_bars", value)}
                              />
                              <Field
                                name="back_adjust"
                                value={Boolean(config.data.back_adjust ?? true)}
                                onChange={(value) => changeSection("data", "back_adjust", value)}
                              />
                              <Field
                                name="exclude_incomplete_rth_sessions"
                                value={Boolean(config.data.exclude_incomplete_rth_sessions ?? true)}
                                onChange={(value) => changeSection("data", "exclude_incomplete_rth_sessions", value)}
                              />
                            </>
                          )}
                        </div>
                      </div>

                      <div>
                        <h4 className="mb-3 text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-400">
                          Output Artifacts
                        </h4>
                        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                          {Object.entries(config.output).map(([key, value]) => (
                            <Field
                              key={key}
                              name={key}
                              value={value}
                              onChange={(next) => changeSection("output", key, next)}
                            />
                          ))}
                        </div>
                      </div>

                      <div className="rounded-lg border border-slate-800 bg-slate-950/40 p-3.5">
                        <div className="flex flex-wrap items-end gap-2">
                          <label className="min-w-[220px] flex-1 text-xs text-slate-400">
                            Save current setup as reusable YAML
                            <input
                              className={`${inputClass} mt-1`}
                              placeholder="my_setup.yaml"
                              value={saveName}
                              onChange={(event) => setSaveName(event.target.value)}
                            />
                          </label>
                          <Button variant="secondary" onClick={save} disabled={busy}>
                            <Save size={14} />
                            Save preset
                          </Button>
                        </div>
                      </div>

                      <details className="rounded-lg border border-slate-800">
                        <summary className="cursor-pointer px-4 py-2.5 text-xs font-medium text-slate-400 hover:text-slate-200">
                          Inspect raw configuration JSON
                        </summary>
                        <pre className="max-h-64 overflow-auto border-t border-slate-800 p-4 text-[11px] text-slate-400">
                          {JSON.stringify(config, null, 2)}
                        </pre>
                      </details>
                    </div>
                  )}
                </div>
              </div>
            </>
          )}
        </div>

        {/* Sticky Footer CTA */}
        <footer className="flex shrink-0 flex-wrap items-center justify-between gap-3 border-t border-slate-800 bg-[#0b111a] px-6 py-3.5">
          <div className="text-xs text-slate-400">
            {config ? (
              <span>
                <strong className="font-medium text-slate-200">{spec?.label ?? config.strategy.name}</strong>
                <span className="mx-1.5 text-slate-600">·</span>
                <span>{datasetSummary}</span>
                <span className="mx-1.5 text-slate-600">·</span>
                <span>{activeFilterCount} filters active</span>
              </span>
            ) : (
              "Loading configuration…"
            )}
          </div>
          <div className="flex items-center gap-2">
            <Button variant="ghost" onClick={onClose} disabled={busy}>
              Cancel
            </Button>
            <Button onClick={run} disabled={busy || !config} className="font-semibold">
              <Play size={14} />
              {busy ? "Working…" : "Run backtest"}
            </Button>
          </div>
        </footer>
      </div>
    </div>
  );
}
