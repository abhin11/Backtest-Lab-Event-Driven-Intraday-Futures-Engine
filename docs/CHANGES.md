# Architecture refactor

## Project cleanup (2026-12-18)

- Grouped nine optional report and data-preparation scripts under `research/`
  and updated their imports and the manual daily-log launcher.
- Moved 59 generated monthly MES files and their manifest into
  `input/mes_monthly/`, verified every SHA-256 hash, and kept old saved paths
  resolvable through the common data loader.
- Kept all six registered strategy files, execution modules, regression tests,
  original quarterly data, experiment history, and comparison workbooks.
- Retired the optional Streamlit UI and its UI-only tests after the user's
  explicit follow-up; the React/FastAPI launcher remains the single app.

## VWAP Sweep & Pullback integration (2026-12-16)

- Registered the user-provided one-minute strategy in the shared catalog and
  dashboard, with independent setup and exit switches and a dedicated MES YAML.
- Added a complete strategy guide and an adding-a-strategy procedure.
- Exposed its completed five-minute EMA as a display-only chart layer.
- Fixed a pandas timestamp dtype warning without changing entry or exit rules.
- Corrected a session bug in the new strategy so Globex highs/lows include
  18:00–23:59 ET bars; the first real-data result changed after this fix.
- Verified a read-only 77,251-bar run and added API/catalog regression coverage.
- Added `configs/vwap_sweep_continuous_mes.yaml` so the app can select the
  stitched 20-contract MES history. The full continuous run covers 59 months
  and saves its own trades, monthly results, metrics, and exact YAML under
  `output/vwap_sweep_continuous_mes/`.
- Created `MES_eleven_case_plus_vwap_sweep_continuous.xlsx` beside the existing
  combined comparison workbooks. Its new tab documents the different costs
  and continuous-account scope; the original 11-case tabs remain unchanged.

## React research interface and local API (2026-12-16)

- `Open Backtest Lab.bat` now launches one local React interface through FastAPI.
  The existing Streamlit app remains runnable manually.
- Added strategy selection, independent parameter and filter editing, data
  source and upload controls, risk/execution settings, YAML save, and experiment
  comparison without editing strategy source files.
- Added exact saved candle, equity, and available indicator snapshots for new
  API runs. The chart loads bounded windows with trade markers, initial stop
  and target levels, and optional VWAP/EMA/range overlays.
- Added daily/monthly P&L, month-end returns, trade distribution, regime logs,
  and trade performance grouped by a saved 10:00 ET analyzer. Pre-analysis
  trades are excluded from regime joins.
- Added a bounded, file-change-aware cache for repeated local-data runs and
  kept uploads and Yahoo downloads uncached. Python remains the sole source of
  trading metrics and fills.


## NinjaTrader ORB optional controls (2026-12-13)

- Installed the updated `BacktestLabOrbVwap.cs` in NinjaTrader 8 and retained the previous source as `ninjatrader/BacktestLabOrbVwap.original.bak`.
- Added completed 1/5-minute breakout and retest signals, optional breakeven, speed-based partial exits, and 5-minute ATR trailing with selectable target/runner mode. All new exit switches default OFF.
- Compiled the source against the installed NinjaTrader assemblies and verified the installed file hash matches the project copy. Strategy Analyzer parity still requires a run inside NinjaTrader with matching inputs and fill settings. See `ninjatrader/README.md`.

## Added

- YAML strategy selection and normalized defaults.
- Independent default-on strategy filter switches.
- Shared CSV, Parquet, text, upload, and Yahoo Finance loading.
- Central execution and risk configuration.
- Streamlit controls, chart, tables, downloads, and caching.
- Immutable experiment folders and comparison index.
- Parallel YAML batch execution.
- Configuration and execution regression tests.
- Per-trade maximum planned risk now constrains fixed and strategy-requested sizes, including estimated commissions and stop-fill slippage.
- ORB VWAP now supports an optional fixed-point stop. Its target uses the larger of the fixed-stop distance and original strategy-stop distance, multiplied by R.
- Mean reversion now supports an optional fixed-point stop and an independent target floor that selects the larger of VWAP distance or fixed-stop distance multiplied by R.
- Added a causal, analysis-only 10:00 ET market-regime analyzer. It reports volatility expansion, directional efficiency, relative opening volume, normalized VWAP slope, close location, VWAP crossings, condition flags and an interpretation. It never places orders or invokes a trading strategy.
- Regime classifications and all raw factor values are available in Streamlit and saved as `regime_log.csv`.
- ORB VWAP defaults now match the validated NinjaTrader run: bar-close timestamp conversion, 15:30 entry cutoff, two session attempts, and EMA-slope, breakout-expiry and midpoint-invalidation filters disabled.
- Removed the obsolete root constants file and duplicate, unregistered ORB-VWAP implementation.
- Standardized active strategy filenames and added project-structure, maintenance-template, and complete parameter/filter documentation.
- Added a regression test that fails when a registered strategy, parameter, or filter is missing from the guides.

## Preserved

Next-bar execution, fixed-point stops, target calculation and conservative same-bar assumptions remain unchanged. The Ninja-parity MES validation produces 26 trades and $2,403.75 net profit with three contracts, zero costs and a 7-point fixed stop.

## Fixed

Explicit target-first intrabar execution now exits at the target when a bar touches both stop and target. Stop-first remains the default.

## Multi-year ORB-VWAP research baseline

- Pinned the continuous MES baseline to three contracts, a seven-point fixed stop, and the existing `max(fixed stop, algorithmic stop) * 2.5` target rule.
- Set the research daily-loss limit to $250 and allowed at most two trades per session.
- Disabled the account-level max-drawdown halt in the research configuration so later years are measured instead of silently censored; drawdown remains a reported metric.
- Replaced the regime analyzer's repeated full-frame date masks with one chronological group-by operation. Calculations and classifications are unchanged, while the 1.7-million-row regime calculation now completes in seconds rather than scaling quadratically.
- Added a saved deep-analysis report to the full-period baseline experiment.
- Restored the initial research execution assumptions to zero commission and zero slippage for direct comparison with the saved individual-contract runs.
- Restored the saved individual-run daily policy: up to two trades after a win, but stop the session after the first losing trade.
- Added `analyze_datasets.py` to run the active ORB-VWAP configuration independently on every `MES *.Last.txt` input file, using parallel workers.
- Added per-dataset outputs for strategy metrics, session coverage, daily P&L, volatility, all 10:00 ET regime factors, regime-conditioned trade performance and raw trades.
- Added one Excel workbook per dataset and a master comparison workbook with rankings, regime performance, cross-dataset driver associations and a market-regime spotting guide.
- Excel reports preserve exchange-local ET timestamps and are packaged together under `output/dataset_analysis`.
- Added `create_monthly_mes.py` to copy recorded quarterly MES bars into exchange-local monthly TXT files, preserving original raw lines and leaving quarterly sources untouched. The manifest records coverage, source contract counts, gaps, and file hashes.
# Optional ORB VWAP entry and exit controls (2026-12-13)

- Added completed 1- or 5-minute breakout and retest signal candles via `signal_timeframe_minutes`; fills remain on the next 1-minute open.
- Added independently disabled-by-default `use_breakeven`, `use_speed_exit`, and `use_trailing_stop` controls. Their thresholds and modes are YAML and dashboard parameters.
- Added trade-level partial exit accounting so split fills count as one trade and R stays based on initial risk. `trades.csv` now includes exit legs and activation fields when a management control is enabled.
- Added gap handling for managed stops, conservative bar ordering, and tests for breakeven, partial P&L, and configuration independence. See `STRATEGY_GUIDES_ORB_VWAP.md` for examples and the execution assumptions.

