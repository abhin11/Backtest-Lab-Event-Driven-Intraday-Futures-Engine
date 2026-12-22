# Backtest Lab: simple user guide

## Open the app

On a new Windows computer, double-click **Setup Backtest Lab.bat** once.
It installs Python packages and opens the app. A shared ZIP should include
`frontend/dist`; if it does not, setup also needs Node.js to build the screen.

After setup, double-click **Open Backtest Lab.bat**. One terminal window starts
the local app and your browser opens on a free local port, usually 8000. Keep
that terminal open while using the app. Press `Ctrl+C` there to stop it. The
app does not run on a schedule or in the background when closed.

## Run a backtest

The normal run screen does not require choosing a YAML file. It starts with
`default.yaml` internally, then lets you choose a strategy and data source.

1. Click **New backtest** and choose a strategy.
2. Choose a file already in `input/`, the complete MES quarterly history,
   an upload from your computer, or Yahoo Finance. Existing files are listed
   by name, so you do not need to type a path. Monthly MES files are grouped
   separately from quarterly source files.
3. Give the run a name. Adjust strategy filters, parameters, risk, and costs
   if needed, then click **Run backtest**.

The **Advanced: saved setups and data settings** section contains the YAML
picker and timestamp/file-path controls. Use it when reproducing a specific
saved configuration or importing data with different timestamp conventions.
**Use selected setup** copies a past experiment's exact configuration.

### Saved YAML setups (advanced)

These are presets, not separate apps or strategies. A preset combines the
strategy, data source, parameters, execution costs, and risk settings.

| Preset | Use it for |
| --- | --- |
| `default.yaml` | Basic ORB VWAP run on the bundled MES December 2026 file. |
| `orb_vwap_fixed_stop.yaml` | ORB VWAP with a seven-point fixed stop on that same file. |
| `orb_vwap_25_12_fixed_stop.yaml` | Same fixed-stop variant on the separately named `MES 12-26_25_12.Last.txt` file; supply that file if absent. |
| `continuous_mes.yaml` | ORB VWAP across the matching MES files in `input/`, with continuous-series adjustments. |
| `mean_reversion.yaml` | Mean reversion on the bundled MES file. |
| `mean_reversion_yfinance.yaml` | Mean reversion using Yahoo Finance data. |
| `vwap_sweep.yaml` | New VWAP liquidity sweep and EMA pullback strategy on one-minute MES data. |
| `vwap_sweep_continuous_mes.yaml` | The same strategy across the 20 stitched quarterly MES files in `input/`; choose this for the full historical MES dataset. |
| `orb_failed_breakout.yaml` | Failed-breakout/consolidation ORB variant across matching MES files. |
| `regime_analyzer.yaml` | Market analysis on the bundled MES file; no trades. |
| `continuous_mes_regime.yaml` | Market analysis across matching MES files; no trades. |

`daily_research.yaml` only sets the NinjaTrader export format for the separate
manual Daily Research Log. It is hidden from the backtest setup picker.
Several presets use the same underlying strategy with different data or settings;
choosing a preset does not run other presets as well. Check the **Market data**,
**Risk and sizing**, and **Execution and costs** sections before comparing runs.


Switching strategy loads that strategy's default parameters and switches.
Uploads accept CSV, Parquet, and NinjaTrader TXT files. For data outside
`input/`, use the upload control. Open **Review exact configuration** if you
want to inspect every setting. Large files can take several minutes; keep
the window open until the result appears.

The engine saves the exact configuration, metrics, trades, daily P&L, candles,
and available indicator/equity snapshots under a new `experiments/<run-id>/`
folder. It also replaces the latest files under `output/`. The source market
data and strategy Python files are not changed.

To keep a setup for later, enter a new name ending in `.yaml` and click **Save**.
An existing YAML file is never overwritten. An upload-based saved setup still
needs you to choose the uploaded file again on its next run.

## Inspect and compare

Select a run in the left list. The chart shows recent candles. Click a trade
in the ledger to zoom to its entry and exit, with stop and target levels.
Available VWAP, EMA, opening-range, and mean-reversion bands appear as switches
above the chart. The engine's entry and exit records determine the markers.

The panels below show recent equity and drawdown, daily/monthly P&L, monthly
percentage returns, and trade P&L distribution. A market regime analyzer run
also shows its saved daily regime scores. Click **Compare experiments** to view
2–8 saved runs and the settings that differ.
Use **Use selected setup** to copy a saved experiment's settings into a new
run; this is useful for changing one filter at a time.

To see trade results by regime, run the **market regime analyzer** on the same
instrument and dates, then select that saved analyzer in **Performance by
regime**. The app excludes trades placed before the daily 10:00 ET analysis.
If the source settings differ, verify the datasets before using the comparison.

Older experiments may lack saved candles or equity snapshots. Their metrics
and trade records remain available; the app tells you when a chart is missing.
The app never substitutes newer market data for an old run.

## Important settings

- **Source timezone** and **timestamps are bar end** must match the export.
  The chart displays New York time.
- **Tick size** is the smallest price step; **point multiplier** is the dollar
  value of one full price point per contract.
- **Fixed quantity** requests a number of contracts. Maximum risk per trade
  may reduce or reject that quantity when the planned stop risk is too large.
- **Commission** and **slippage** change the engine's net results; set them
  deliberately when comparing variants.

Backtest profit does not guarantee future profit. Check promising settings on
unseen dates before relying on them.

## Add your own strategy

See [Adding a strategy](ADDING_A_STRATEGY.md) for the registration and testing
steps. Copying a Python file into `backtester/strategies/` alone will not make
it appear in the app.
