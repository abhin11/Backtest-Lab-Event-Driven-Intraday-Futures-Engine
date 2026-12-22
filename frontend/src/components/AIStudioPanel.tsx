import { useCallback, useEffect, useState } from "react";
import {
  Bot,
  Check,
  CheckCircle2,
  Code2,
  Copy,
  FileCode2,
  Play,
  RefreshCw,
  Save,
  Settings2,
  Sparkles,
  Trash2,
  Wand2,
  XCircle,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { cn } from "@/lib/utils";
import {
  getJson,
  postJson,
  type AIGenerateResponse,
  type AISettings,
  type AIVerification,
  type SavedCustomStrategy,
} from "@/lib/api";

const IDEA_PROMPTS = [
  {
    title: "ORB + EMA Slope",
    prompt:
      "Trade 15-min opening range breakouts aligned with 20-period EMA slope, 1 breakout per direction max 2 trades/day, fixed stop and 2.5R target, flatten 10 min before close.",
  },
  {
    title: "RSI Pullback in Trend",
    prompt:
      "Enter long when price is above 50 EMA and 14-period RSI drops below 35 then crosses back above 35; short opposite. Use fixed stop distance and 2.0R take profit.",
  },
  {
    title: "Opening Range Fade",
    prompt:
      "Mean reversion fade when price pushes 0.5x opening range beyond OR high/low after the first 30 minutes and closes back inside the range. Target midpoint or 1.5R.",
  },
];

const inputClass =
  "w-full rounded-lg border border-slate-700/90 bg-slate-900/90 px-3 py-2 text-sm text-slate-100 outline-none transition-colors focus:border-amber-400";

export function AIStudioPanel({
  onOpenInBacktester,
}: {
  onOpenInBacktester: (yamlName: string) => void;
}) {
  const [settings, setSettings] = useState<AISettings | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);

  // Editable provider draft
  const [provider, setProvider] = useState("ollama");
  const [model, setModel] = useState("");
  const [baseUrl, setBaseUrl] = useState("");
  const [apiKeyInput, setApiKeyInput] = useState("");
  const [ollamaModels, setOllamaModels] = useState<string[]>([]);
  const [testResult, setTestResult] = useState<{ ok: boolean; message: string } | null>(null);
  const [savingSettings, setSavingSettings] = useState(false);
  const [testingConn, setTestingConn] = useState(false);

  // Strategy builder state
  const [market, setMarket] = useState<"mes" | "nifty">("mes");
  const [prompt, setPrompt] = useState("");
  const [feedback, setFeedback] = useState("");
  const [summary, setSummary] = useState("");
  const [pythonCode, setPythonCode] = useState("");
  const [yamlConfig, setYamlConfig] = useState("");
  const [codeTab, setCodeTab] = useState<"python" | "yaml">("python");
  const [verification, setVerification] = useState<AIVerification | null>(null);
  const [savedStrategies, setSavedStrategies] = useState<SavedCustomStrategy[]>([]);
  const [busyAction, setBusyAction] = useState<string>("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [copied, setCopied] = useState(false);

  const loadAll = useCallback(async () => {
    try {
      const [cfg, list] = await Promise.all([
        getJson<AISettings>("/api/v1/ai/settings"),
        getJson<{ strategies: SavedCustomStrategy[] }>("/api/v1/ai/strategies"),
      ]);
      setSettings(cfg);
      setProvider(cfg.provider);
      setModel(cfg.model);
      setBaseUrl(cfg.base_url);
      setSavedStrategies(list.strategies);
    } catch (err) {
      setError((err as Error).message);
    }
  }, []);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const activeMeta = settings?.providers.find((item) => item.key === provider);

  function selectProvider(nextKey: string) {
    setProvider(nextKey);
    const meta = settings?.providers.find((item) => item.key === nextKey);
    if (meta) {
      setModel(meta.default_model);
      setBaseUrl(meta.default_base_url);
    }
    setApiKeyInput("");
    setTestResult(null);
  }

  async function detectOllamaModels() {
    setTestResult(null);
    try {
      const res = await getJson<{ models: string[] }>(
        `/api/v1/ai/ollama/models?base_url=${encodeURIComponent(baseUrl || "http://localhost:11434")}`,
      );
      setOllamaModels(res.models);
      if (res.models.length && !res.models.includes(model)) {
        setModel(res.models[0]);
      }
      setTestResult({
        ok: res.models.length > 0,
        message: res.models.length
          ? `Detected ${res.models.length} local Ollama model(s).`
          : "Ollama responded, but no models are pulled yet (run e.g. `ollama pull qwen2.5-coder:14b`).",
      });
    } catch (err) {
      setTestResult({ ok: false, message: (err as Error).message });
    }
  }

  async function handleSaveSettings(clearKey = false) {
    setSavingSettings(true);
    setTestResult(null);
    try {
      const updated = await postJson<AISettings>("/api/v1/ai/settings", {
        provider,
        model,
        base_url: baseUrl,
        api_key: apiKeyInput.trim() || undefined,
        clear_api_key: clearKey,
      });
      setSettings(updated);
      setApiKeyInput("");
      setTestResult({ ok: true, message: "AI provider settings saved." });
    } catch (err) {
      setTestResult({ ok: false, message: (err as Error).message });
    } finally {
      setSavingSettings(false);
    }
  }

  async function handleTestConnection() {
    setTestingConn(true);
    setTestResult(null);
    try {
      const res = await postJson<{ ok: boolean; provider: string; model: string; reply: string; available_models?: string[] }>(
        "/api/v1/ai/test",
        {
          provider,
          model,
          base_url: baseUrl,
          api_key: apiKeyInput.trim() || undefined,
        },
      );
      if (res.available_models) setOllamaModels(res.available_models);
      setTestResult({
        ok: true,
        message: `Connected (${res.provider} · ${res.model}) — reply: "${res.reply}"`,
      });
    } catch (err) {
      setTestResult({ ok: false, message: (err as Error).message });
    } finally {
      setTestingConn(false);
    }
  }

  async function handleLoadStarter() {
    setBusyAction("template");
    setError("");
    setNotice("");
    try {
      const res = await postJson<{
        strategy_key: string;
        summary: string;
        python_code: string;
        yaml_config: string;
      }>("/api/v1/ai/template", { market });
      setPythonCode(res.python_code);
      setYamlConfig(res.yaml_config);
      setSummary(res.summary);
      const check = await postJson<AIVerification>("/api/v1/ai/verify", {
        python_code: res.python_code,
        yaml_config: res.yaml_config,
      });
      setVerification(check);
      setNotice("Loaded starter template and verified it against Backtest Lab.");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusyAction("");
    }
  }

  async function handleGenerate(isRefine: boolean) {
    setBusyAction(isRefine ? "refine" : "generate");
    setError("");
    setNotice("");
    try {
      const res = await postJson<AIGenerateResponse>("/api/v1/ai/generate", {
        prompt,
        market,
        existing_python: isRefine ? pythonCode : "",
        existing_yaml: isRefine ? yamlConfig : "",
        feedback: isRefine ? feedback : "",
      });
      setPythonCode(res.python_code);
      setYamlConfig(res.yaml_config);
      setSummary(res.summary);
      setVerification(res.verification);
      if (isRefine) setFeedback("");
      setNotice(`Generated using ${res.provider ?? provider} (${res.model ?? model}).`);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusyAction("");
    }
  }

  async function handleVerify() {
    setBusyAction("verify");
    setError("");
    setNotice("");
    try {
      const check = await postJson<AIVerification>("/api/v1/ai/verify", {
        python_code: pythonCode,
        yaml_config: yamlConfig,
      });
      setVerification(check);
      setNotice(`Passed AST safety check & smoke test (${check.smoke_trades ?? 0} sample trades across NY & IST).`);
    } catch (err) {
      const msg = (err as Error).message;
      setVerification({ valid: false, error: msg });
      setError(msg);
    } finally {
      setBusyAction("");
    }
  }

  async function handleSave(openAfter: boolean) {
    setBusyAction(openAfter ? "open" : "save");
    setError("");
    setNotice("");
    try {
      const saved = await postJson<{
        strategy_key: string;
        yaml_name: string;
        smoke_trades: number;
      }>("/api/v1/ai/strategies", {
        python_code: pythonCode,
        yaml_config: yamlConfig,
        overwrite: true,
      });
      await loadAll();
      setNotice(`Saved ${saved.strategy_key} & preset ${saved.yaml_name}.`);
      if (openAfter) {
        onOpenInBacktester(saved.yaml_name);
      }
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusyAction("");
    }
  }

  async function handleDeleteSaved(key: string) {
    setError("");
    try {
      await fetch(`/api/v1/ai/strategies/${encodeURIComponent(key)}`, { method: "DELETE" });
      await loadAll();
      setNotice(`Removed custom strategy ${key}.`);
    } catch (err) {
      setError((err as Error).message);
    }
  }

  function handleCopyCode() {
    const content = codeTab === "python" ? pythonCode : yamlConfig;
    if (!content) return;
    navigator.clipboard?.writeText(content);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1500);
  }

  const savedProviderMeta = settings?.providers.find((item) => item.key === settings.provider);

  return (
    <div className="space-y-5">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="mb-2 flex items-center gap-2 text-[11px] font-semibold uppercase tracking-[.2em] text-amber-400">
            <span className="h-1.5 w-1.5 rounded-full bg-amber-400" /> AI Strategy Studio
          </div>
          <h1 className="text-2xl font-semibold tracking-tight text-white md:text-3xl">Vibe-Code Strategies</h1>
          <p className="mt-2 text-sm text-slate-400">
            Describe rules in plain English, synthesize causal Python + YAML, smoke-test safely, and launch in Backtest Lab.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-2 rounded-lg border border-slate-800 bg-slate-900/90 px-3 py-2 text-xs">
            <Bot size={14} className="text-amber-300" />
            <span className="text-slate-400">Provider:</span>
            <span className="font-medium text-slate-100">
              {savedProviderMeta?.label ?? settings?.provider ?? "Ollama"} · {settings?.model || "CLI"}
            </span>
          </div>
          <Button variant="secondary" size="sm" onClick={() => setSettingsOpen((open) => !open)}>
            <Settings2 size={14} />
            {settingsOpen ? "Hide connections" : "Connect AI / API / Ollama"}
          </Button>
        </div>
      </header>

      {/* Provider Settings Drawer */}
      {settingsOpen && (
        <Card className="border-amber-400/25 bg-[#0e1622] p-5">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="font-semibold text-white">AI Provider Connection</h2>
              <p className="text-xs text-slate-400">
                Connect your API key (OpenAI, Gemini, Anthropic, DeepSeek/Groq), local Ollama, or local ChatGPT/Claude/Gemini subscription CLI.
              </p>
            </div>
            {activeMeta?.has_saved_key && (
              <span className="rounded-full border border-emerald-400/30 bg-emerald-400/10 px-2.5 py-0.5 text-[11px] text-emerald-300">
                Saved key: {activeMeta.masked_key}
              </span>
            )}
            {!activeMeta?.has_saved_key && activeMeta?.has_env_key && (
              <span className="rounded-full border border-emerald-400/30 bg-emerald-400/10 px-2.5 py-0.5 text-[11px] text-emerald-300">
                Env var {activeMeta.env_var} detected
              </span>
            )}
          </div>

          <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-4">
            <label className="text-xs text-slate-400">
              Provider
              <select className={`${inputClass} mt-1`} value={provider} onChange={(e) => selectProvider(e.target.value)}>
                {(settings?.providers ?? []).map((item) => (
                  <option key={item.key} value={item.key}>
                    {item.label}
                  </option>
                ))}
              </select>
            </label>

            <label className="text-xs text-slate-400">
              Model {activeMeta?.kind === "subscription_cli" ? "(optional override)" : ""}
              {provider === "ollama" && ollamaModels.length > 0 ? (
                <select className={`${inputClass} mt-1`} value={model} onChange={(e) => setModel(e.target.value)}>
                  {ollamaModels.map((m) => (
                    <option key={m} value={m}>
                      {m}
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  className={`${inputClass} mt-1`}
                  value={model}
                  onChange={(e) => setModel(e.target.value)}
                  placeholder={activeMeta?.default_model || "Default model"}
                />
              )}
            </label>

            {activeMeta?.kind !== "subscription_cli" ? (
              <label className="text-xs text-slate-400">
                Base URL
                <input
                  className={`${inputClass} mt-1`}
                  value={baseUrl}
                  onChange={(e) => setBaseUrl(e.target.value)}
                  placeholder={activeMeta?.default_base_url}
                />
              </label>
            ) : (
              <div className="flex flex-col justify-end text-xs">
                <span className="text-slate-400">Local CLI status</span>
                <div className="mt-1 rounded-lg border border-slate-800 bg-slate-900/70 px-3 py-2 text-slate-200">
                  {activeMeta.cli_available ? (
                    <span className="text-emerald-400">Installed on PATH &amp; ready</span>
                  ) : (
                    <span className="text-amber-300">CLI binary not found on PATH</span>
                  )}
                </div>
              </div>
            )}

            {activeMeta?.kind === "api" && (
              <label className="text-xs text-slate-400">
                API Key {activeMeta.has_saved_key ? "(leave blank to keep saved)" : ""}
                <input
                  type="password"
                  className={`${inputClass} mt-1`}
                  value={apiKeyInput}
                  onChange={(e) => setApiKeyInput(e.target.value)}
                  placeholder={activeMeta.has_saved_key ? activeMeta.masked_key : `Paste ${activeMeta.env_var || "API key"}…`}
                />
              </label>
            )}
          </div>

          <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-2">
              <Button size="sm" disabled={savingSettings} onClick={() => handleSaveSettings(false)}>
                <Save size={13} />
                {savingSettings ? "Saving…" : "Save settings"}
              </Button>
              <Button variant="secondary" size="sm" disabled={testingConn} onClick={handleTestConnection}>
                <RefreshCw size={13} className={cn(testingConn && "animate-spin")} />
                {testingConn ? "Testing…" : "Test connection"}
              </Button>
              {provider === "ollama" && (
                <Button variant="secondary" size="sm" onClick={detectOllamaModels}>
                  Detect Ollama models
                </Button>
              )}
              {activeMeta?.has_saved_key && (
                <Button variant="ghost" size="sm" onClick={() => handleSaveSettings(true)}>
                  Clear saved key
                </Button>
              )}
            </div>

            {testResult && (
              <span className={cn("text-xs", testResult.ok ? "text-emerald-400" : "text-rose-400")}>
                {testResult.message}
              </span>
            )}
          </div>
        </Card>
      )}

      {error && (
        <div role="alert" className="rounded-lg border border-rose-800 bg-rose-950/35 p-3 text-sm text-rose-300">
          {error}
        </div>
      )}
      {notice && (
        <div className="rounded-lg border border-emerald-800 bg-emerald-950/35 p-3 text-sm text-emerald-300">
          {notice}
        </div>
      )}

      {/* Main Split Builder */}
      <section className="grid min-w-0 gap-5 xl:grid-cols-[440px_minmax(0,1fr)]">
        {/* Left: Natural Language Prompt & Refinement */}
        <div className="space-y-4">
          <Card className="p-5 space-y-4">
            <div>
              <div className="mb-2 flex items-center justify-between">
                <span className="text-xs font-medium text-slate-300">Target Market Template</span>
                <button
                  type="button"
                  onClick={handleLoadStarter}
                  disabled={Boolean(busyAction)}
                  className="text-[11px] font-medium text-amber-300 hover:underline"
                >
                  Load offline starter
                </button>
              </div>
              <div className="grid grid-cols-2 rounded-lg border border-slate-800 bg-slate-950/60 p-0.5 text-xs">
                <button
                  type="button"
                  onClick={() => setMarket("mes")}
                  className={cn(
                    "rounded-md px-2.5 py-2 font-medium transition-colors",
                    market === "mes" ? "bg-slate-800 text-white" : "text-slate-400 hover:text-slate-200",
                  )}
                >
                  US Futures (MES · ET)
                </button>
                <button
                  type="button"
                  onClick={() => setMarket("nifty")}
                  className={cn(
                    "rounded-md px-2.5 py-2 font-medium transition-colors",
                    market === "nifty" ? "bg-amber-400/20 text-amber-200" : "text-slate-400 hover:text-slate-200",
                  )}
                >
                  NSE Nifty 50 (IST)
                </button>
              </div>
            </div>

            <div>
              <span className="text-xs font-medium text-slate-300">Starter Ideas</span>
              <div className="mt-2 flex flex-wrap gap-1.5">
                {IDEA_PROMPTS.map((idea) => (
                  <button
                    key={idea.title}
                    type="button"
                    onClick={() => setPrompt(idea.prompt)}
                    className="rounded-md border border-slate-800 bg-slate-900/70 px-2.5 py-1 text-[11px] text-slate-300 transition-colors hover:border-amber-400/40 hover:text-white"
                  >
                    {idea.title}
                  </button>
                ))}
              </div>
            </div>

            <label className="block text-xs text-slate-300">
              <span className="font-medium">Describe your strategy in plain English</span>
              <textarea
                rows={5}
                value={prompt}
                onChange={(e) => setPrompt(e.target.value)}
                placeholder="e.g., Buy 15-min opening range breakout only if 20 EMA is sloping up and RSI(14) > 55. Use 10-point stop, 2.5R target, max 2 trades/day, force close at 15:50."
                className={`${inputClass} mt-1.5 resize-y leading-relaxed`}
              />
            </label>

            <Button
              className="w-full font-semibold"
              disabled={Boolean(busyAction) || !prompt.trim()}
              onClick={() => handleGenerate(false)}
            >
              <Sparkles size={14} />
              {busyAction === "generate" ? "Synthesizing Python + YAML…" : "Generate Strategy"}
            </Button>

            {pythonCode && (
              <div className="border-t border-slate-800 pt-4 space-y-2.5">
                <label className="block text-xs text-slate-300">
                  <span className="font-medium">Iterate / tweak with AI</span>
                  <textarea
                    rows={2}
                    value={feedback}
                    onChange={(e) => setFeedback(e.target.value)}
                    placeholder="e.g., tighten stop to 8 points, skip entries after 14:00, or fix the smoke-test error"
                    className={`${inputClass} mt-1.5`}
                  />
                </label>
                <Button
                  variant="secondary"
                  size="sm"
                  className="w-full"
                  disabled={Boolean(busyAction) || !feedback.trim()}
                  onClick={() => handleGenerate(true)}
                >
                  <Wand2 size={13} />
                  {busyAction === "refine" ? "Refining code…" : "Refine Code & YAML"}
                </Button>
              </div>
            )}
          </Card>

          {(summary || verification) && (
            <Card className="p-5 space-y-3">
              {verification && (
                <div
                  className={cn(
                    "flex items-start gap-2 rounded-lg border px-3 py-2.5 text-xs",
                    verification.valid
                      ? "border-emerald-400/30 bg-emerald-400/10 text-emerald-300"
                      : "border-rose-500/40 bg-rose-950/40 text-rose-300",
                  )}
                >
                  {verification.valid ? <CheckCircle2 size={15} className="mt-0.5 shrink-0" /> : <XCircle size={15} className="mt-0.5 shrink-0" />}
                  <div>
                    {verification.valid ? (
                      <>
                        <div className="font-semibold">AST &amp; Smoke Backtest Passed</div>
                        <div className="mt-0.5 opacity-85">
                          {verification.strategy_class} ({verification.strategy_key}) · {verification.smoke_trades ?? 0} test trades
                        </div>
                      </>
                    ) : (
                      <>
                        <div className="font-semibold">Verification Error</div>
                        <div className="mt-0.5 opacity-90">{verification.error}</div>
                      </>
                    )}
                  </div>
                </div>
              )}

              {summary && (
                <div>
                  <div className="text-[11px] font-semibold uppercase tracking-[0.16em] text-slate-400">
                    Plain-English Summary
                  </div>
                  <p className="mt-2 whitespace-pre-line text-xs leading-relaxed text-slate-300">{summary}</p>
                </div>
              )}
            </Card>
          )}
        </div>

        {/* Right: Code Workbench & Saved Custom Strategies */}
        <div className="space-y-5 min-w-0">
          <Card className="overflow-hidden">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 px-4 py-3">
              <div className="flex rounded-lg border border-slate-800 bg-slate-900/80 p-0.5 text-xs">
                <button
                  type="button"
                  onClick={() => setCodeTab("python")}
                  className={cn(
                    "inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 font-medium transition-colors",
                    codeTab === "python" ? "bg-slate-800 text-white" : "text-slate-400 hover:text-slate-200",
                  )}
                >
                  <Code2 size={13} className="text-amber-300" />
                  <span>Python Strategy (.py)</span>
                </button>
                <button
                  type="button"
                  onClick={() => setCodeTab("yaml")}
                  className={cn(
                    "inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 font-medium transition-colors",
                    codeTab === "yaml" ? "bg-slate-800 text-white" : "text-slate-400 hover:text-slate-200",
                  )}
                >
                  <FileCode2 size={13} className="text-sky-300" />
                  <span>Config YAML (.yaml)</span>
                </button>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <Button variant="ghost" size="sm" disabled={!pythonCode && !yamlConfig} onClick={handleCopyCode}>
                  {copied ? <Check size={13} className="text-emerald-400" /> : <Copy size={13} />}
                  {copied ? "Copied" : "Copy"}
                </Button>
                <Button variant="secondary" size="sm" disabled={!pythonCode || !yamlConfig || Boolean(busyAction)} onClick={handleVerify}>
                  {busyAction === "verify" ? "Testing…" : "Validate & Smoke Test"}
                </Button>
                <Button variant="secondary" size="sm" disabled={!pythonCode || !yamlConfig || Boolean(busyAction)} onClick={() => handleSave(false)}>
                  <Save size={13} />
                  {busyAction === "save" ? "Saving…" : "Save"}
                </Button>
                <Button size="sm" disabled={!pythonCode || !yamlConfig || Boolean(busyAction)} onClick={() => handleSave(true)}>
                  <Play size={13} />
                  {busyAction === "open" ? "Opening…" : "Save & Run in Backtester"}
                </Button>
              </div>
            </div>

            <textarea
              spellCheck={false}
              value={codeTab === "python" ? pythonCode : yamlConfig}
              onChange={(e) => (codeTab === "python" ? setPythonCode(e.target.value) : setYamlConfig(e.target.value))}
              placeholder={
                codeTab === "python"
                  ? "Describe a strategy on the left (or click Load offline starter) to generate causal Python strategy code here…"
                  : "Generated Backtest Lab YAML configuration will appear here…"
              }
              className="h-[460px] w-full resize-y bg-[#090e16] p-4 font-mono text-xs leading-relaxed text-slate-200 outline-none placeholder:text-slate-600"
            />
          </Card>

          <Card className="p-5">
            <div className="mb-3 flex items-center justify-between">
              <div>
                <h3 className="text-sm font-semibold text-white">Saved AI Custom Strategies</h3>
                <p className="text-xs text-slate-500">Stored in custom_strategies/ and automatically available in New backtest</p>
              </div>
              <span className="rounded-full border border-slate-800 bg-slate-900 px-2.5 py-0.5 text-xs tabular-nums text-slate-400">
                {savedStrategies.length}
              </span>
            </div>

            {savedStrategies.length === 0 ? (
              <p className="text-xs text-slate-500">No custom AI strategies saved yet.</p>
            ) : (
              <div className="grid gap-2.5 md:grid-cols-2">
                {savedStrategies.map((item) => (
                  <div
                    key={item.strategy_key}
                    className="flex items-start justify-between gap-3 rounded-lg border border-slate-800/90 bg-slate-900/50 p-3"
                  >
                    <div className="min-w-0">
                      <div className="truncate text-sm font-medium text-white">{item.label}</div>
                      <div className="truncate text-[11px] font-mono text-amber-300/80">{item.strategy_key}</div>
                      <p className="mt-1 line-clamp-2 text-xs text-slate-400">{item.description}</p>
                    </div>
                    <div className="flex shrink-0 items-center gap-1">
                      <Button
                        variant="secondary"
                        size="sm"
                        onClick={() => {
                          setPythonCode(item.python_code);
                          setYamlConfig(item.yaml_config);
                          setSummary(item.description);
                          setVerification(null);
                        }}
                      >
                        Edit
                      </Button>
                      {item.yaml_name && (
                        <Button size="sm" onClick={() => onOpenInBacktester(item.yaml_name!)}>
                          Run
                        </Button>
                      )}
                      <Button
                        variant="ghost"
                        size="icon"
                        title="Delete custom strategy"
                        onClick={() => handleDeleteSaved(item.strategy_key)}
                      >
                        <Trash2 size={13} className="text-rose-400" />
                      </Button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </Card>
        </div>
      </section>
    </div>
  );
}
