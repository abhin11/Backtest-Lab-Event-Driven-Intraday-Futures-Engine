# Daily MES research log

This records the 10:00 ET market regime and the **independent** ORB7 and MR7 backtest outcomes for each date. It does not place orders or choose a strategy to trade. `better_after_close` is a hindsight comparison and must not be used as a live signal.

## Setup

1. Run `Setup Backtest Lab.bat` if the Python environment is not installed.
2. Check `configs/daily_research.yaml`. Its default matches the project's existing MES files: one-minute, UTC, bar-close timestamps. Change timezone or bar-open/bar-close setting if your new NinjaTrader export differs.
3. Export MES one-minute **Last** bars from NinjaTrader into `input/daily_exports`. See the format example in that folder. Preserve raw exports; adding a new file or updating an existing file is fine.
4. Run `Run Daily Research Log.bat` whenever you have added a NinjaTrader export and want to update the log. It runs only when you open it.

The CSV is `output/daily_research/daily_research_log.csv` and opens in Excel. Each ET date has one row. The script upserts changed dates, so repeated runs do not append duplicates. Source file state is stored in `output/daily_research/input_state.json`.
No Windows schedule is installed for this log. Existing historical run messages in `output/daily_research/schedule.log` are only an archive of earlier checks.

To rebuild the historical baseline from the existing `input/mes_monthly/` files
and saved monthly trade logs, run `.venv\Scripts\python.exe -m research.daily_research_log --backfill --workers 4`.
This leaves existing files untouched and retains newer NinjaTrader-export rows.
The manual launcher uses `--refresh`.

## What a row means

At 10:00 ET, `regime`, `directional_score`, and the six factor values use only completed 09:30–09:59 ET candles and earlier sessions. The factors include opening-range expansion, directional efficiency, relative volume, VWAP slope, close location, and VWAP crossings. The analyzer's existing thresholds and calculation code are reused.

`orb7_*` and `mr7_*` are independent shadow backtests using the existing strategy code: seven-point fixed stop enabled, 2.5R setting, three MES contracts, $25,000 initial balance, $250 maximum per-trade and daily risk settings, two trades maximum per day, stop after one loss, and zero commission/slippage/spread. Each strategy has its own normal filters and signal rules. Results are written only after the full 390-minute regular session is available. For example, on 2026-11-03 the verified recorded session gives ORB7 +$262.50 and MR7 -$105; at 10:00 both outcome cells remain blank.

`data_status` is `opening_incomplete`, `opening_ready`, `session_complete`, or `historical_incomplete`. A blank P&L means insufficient bars, not zero profit. Zero P&L on a complete day means no trade. Early-close holidays and source gaps remain incomplete; the program does not invent candles. Accordingly, adding the complete-day rows may differ from an older monthly report that included trades on incomplete sessions.

## Limits

The scheduler reads files already present in `input/daily_exports`; configure NinjaTrader's export separately. This is a research log and does not validate whether future ORB7 or MR7 returns will be profitable. The regime score is available at 10:00 ET, while outcome columns and `better_after_close` are known only after the full session.
