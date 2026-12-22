# Backtest Lab — Intraday Quant Backtesting & Trading Kit

A deterministic, configuration-driven intraday trading research platform combining a **strictly causal Python backtesting engine** with an interactive **FastAPI + React Studio**, **statistical validation**, **Market Intel**, and an **AI Strategy Studio**.

Built to enforce execution realism first: every signal is evaluated on completed bars (`<= i`) and filled at the next bar's open (`i + 1`), with conservative intrabar stop/target ordering, tick/slippage/commission modeling, and prop-style risk constraints.

---

## Core Capabilities

### 1. Deterministic Backtesting Engine (`backtester/`)
- **Causal execution ([engine.py](backtester/engine.py)):** Next-bar-open fills (`fill_model: next_bar_open`), conservative same-bar stop-first ambiguity handling (or explicit target-first), tick rounding, spread, slippage, and per-order/per-contract commissions.
- **Independent Risk Manager ([risk.py](backtester/risk.py)):** Percent-of-equity or fixed sizing, `max_risk_per_trade` stop-risk caps, daily loss lockouts, max drawdown limits, max trades/day, and consecutive-loss daily circuit breakers.
- **Built-in Strategies ([strategy_catalog.py](backtester/strategy_catalog.py)):**
  - `orb_vwap` — Adaptive Opening Range Breakout with RTH VWAP & completed 15m EMA filters
  - `orb_failed_breakout` — Failed ORB recovery & consolidation breakout
  - `orb_retest` — Opening Range Breakout + confirmation & retest
  - `mean_reversion` — 5-minute choppy-market range sweep & VWAP deviation reversion
  - `vwap_sweep` — 15-minute opening liquidity sweep & VWAP/EMA pullback
  - `regime_analyzer` — Causal `09:30–10:00` ET opening market regime classifier (reports metrics & daily regime snapshots without placing trades)
- **Universal Data Ingestion ([data_sources.py](backtester/data_sources.py)):** Seamless loading for continuous quarterly futures folders (rollover gap back-adjustment & incomplete RTH session filtering), NinjaTrader `.txt`, `.csv` (auto-detecting `timestamp`/`date`/`datetime` headers and `DD-MM-YYYY` or ISO formats), `.parquet`, and `yfinance` across timezones (`America/New_York`, `Asia/Kolkata`, `UTC`).

### 2. Quantitative Validation & Research Lab ([validation.py](backtester/validation.py), [studies.py](backtester/studies.py))
- **Monte Carlo Trade Permutation:** Shuffled trade-sequence equity fan (`p5`–`p95`), simulated drawdown distribution, and permutation p-value.
- **Bootstrap Sharpe Confidence Interval:** Resampled trade Sharpe uncertainty bounds.
- **Drawdown Episode Attribution & Seasonality:** Full-run vs recent equity/drawdown view, ranked peak-to-trough-to-recovery episodes, and Year × Month return/P&L heatmap.
- **Regime Performance Attribution:** Joins saved strategy trades against causal `regime_analyzer` classifications (only trades entered after the regime analysis timestamp).
- **Study Runner:** Commission × slippage **Cost Sensitivity** sweeps and rolling/anchored **Walk-Forward Optimization** in **Research Lab**.

### 3. Interactive Trading Workbench (`frontend/`)
- **TradingView Lightweight Charts replay:** Multi-pane candlestick + volume chart with progressive pan-left history loading, trade entry/exit markers, stop/target price lines, crosshair OHLCV HUD, and strategy indicator overlays.
- **Experiment Comparison:** Side-by-side multi-run equity curve overlays and directional metric diffs.
- **Expandable Trade Ledger:** Full-screen trade inspector with direction/outcome filters, search, R-multiples, CSV/JSON/YAML exports, and auto-scroll chart focus.

### 4. Market Intel & Sentiment ([intel.py](backtester/intel.py))
- **Cross-Asset Macro Pulse:** Live/daily quotes and volatility regimes across `ES=F`, `NQ=F`, `^VIX`, `^TNX`, `DX-Y.NYB`, `SPY`, `QQQ`, `GC=F`, and `CL=F`.
- **Headlines & Deterministic Sentiment:** Aggregated Yahoo Finance symbol/macro search + public RSS feeds (Federal Reserve, MarketWatch, CNBC) scored and categorized cleanly.
- **Crowd & Prediction Odds:** Keyless Polymarket macro contract probabilities (Fed/CPI/Recession/Tariffs) and optional StockTwits retail Bull/Bear streams, with local SQLite snapshot history (`output/intel/intel.db`).

### 5. AI Strategy Studio ([ai_studio.py](backtester/ai_studio.py), [llm.py](backtester/llm.py))
- Describe strategies in plain English to generate or refine causal Python `Strategy` modules and YAML configs.
- Supports **local Ollama** (auto-detecting models), **API providers** (OpenAI, Gemini, Anthropic, DeepSeek/Groq/OpenAI-compatible), and local **subscription CLIs** (`codex`, `claude`, `gemini`).
- Enforces strict **AST safety validation** (restricted imports & builtins) and executes an **in-memory smoke backtest** before saving to `custom_strategies/`.

---

## Quick Start

### Windows One-Click Setup
Double-click **`Setup Backtest Lab.bat`** once to create `.venv`, install Python dependencies, build `frontend/dist/`, and launch the app. Afterward, double-click **`Open Backtest Lab.bat`**.

### Manual / Cross-Platform Setup

```powershell
# 1. Create and activate virtual environment (Python 3.11+)
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Install backend dependencies
pip install -r requirements.txt

# 3. Build React frontend (Node.js 18+ required)
cd frontend
npm install
npm run build
cd ..

# 4. Launch Backtest Lab UI + API server
python -m backtester.launch
```

### CLI & Batch Backtests

```powershell
# Single config run
python main.py --config configs/default.yaml

# Parallel batch comparison
python main.py --batch configs/default.yaml configs/mean_reversion.yaml --workers 2
```

Runs write latest artifacts to `output/` and immutable snapshots to `experiments/<run-id>/` (indexed in `experiments/index.csv`). Notice `input/`, `output/`, `experiments/`, `.venv/`, and API credentials are gitignored so market data and local secrets stay private.

---

## Tests

```powershell
python -m pytest -q
```

Test coverage spans causal next-bar-open execution, conservative vs target-first intrabar stops, ORB/VWAP/mean-reversion strategy rules, zero-volume spot handling, CSV/Parquet timezone consistency, FastAPI endpoints, Monte Carlo/Bootstrap validation, Walk-Forward studies, Market Intel parsers/cache, and AI Studio AST sandboxing.

---

## Project Layout

- `backtester/` — Core engine, risk manager, strategies, statistical validation, studies, FastAPI adapter, Market Intel, and AI Studio.
- `frontend/` — React + TypeScript + Tailwind + Lightweight Charts UI.
- `configs/` — Ready-to-run YAML presets (MES, MNQ, Nifty 50 IST, Regime Analyzer, etc.).
- `research/` — Standalone quantitative research & daily `10:00` ET research log scripts.
- `ninjatrader/` — Companion NinjaTrader export helpers (`Run Daily Research Log.bat`).
- `docs/` — Guides: [User Guide](docs/USER_GUIDE.md), [Strategy Guides](docs/STRATEGY_GUIDES.md), [Project Structure](docs/PROJECT_STRUCTURE.md), [API](docs/API.md), [Frontend](docs/FRONTEND.md), [Platform Migration](docs/PLATFORM_MIGRATION.md), and [Daily Research Log](docs/DAILY_RESEARCH_LOG.md).
