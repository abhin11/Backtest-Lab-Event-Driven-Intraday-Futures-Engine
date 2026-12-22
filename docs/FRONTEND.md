# Backtest Lab interface

The React interface reads the local FastAPI adapter. All signals, fills,
metrics, and trade P&L are produced by the existing Python engine.

## Open with one click

Double-click `Open Backtest Lab.bat`. It starts the local API and serves the
built React interface on a free local port, usually `http://127.0.0.1:8000/`.
Keep its console open while
using the app and press `Ctrl+C` to stop it. This launcher runs only when you
click it; it does not schedule background tasks.

The built interface is in `frontend/dist/`. Setup builds it if it is missing
and Node.js is installed. A shared ZIP can include the built `frontend/dist/`
folder so friends only need Python setup.

## Development mode

Open **two terminals** in the Backtest Lab project directory. Start the API
in the first:

```powershell
.\.venv\Scripts\python.exe -m uvicorn backtester.api:app --host 127.0.0.1 --port 8000 --workers 1
```

Start the frontend in the second:

```powershell
cd frontend
npm install
npm run dev
```

Open `http://127.0.0.1:5173/`. Nothing starts automatically in the
background. Stop either process with `Ctrl+C` in its terminal.

## What you can do

- Search and select saved experiments; inspect engine metrics and the trade
  ledger. Additional trades load in pages of 500.
- Start from a saved YAML setup, switch strategies, edit each filter and
  parameter independently, and adjust data, execution, and risk settings.
  The server validates the setup before a run; you can also save a new YAML
  variant without overwriting an existing file.
- Use **Use selected setup** to start a new experiment from any saved run's
  exact configuration, including older runs whose original chart is missing.
- Use a saved file, a continuous contract folder, a CSV/Parquet/NinjaTrader TXT
  upload, or Yahoo Finance as the data source. The run request stays open
  until the Python backtest completes.
- View recent exact candles, or click a trade to load a bounded window around
  its entry and exit. Entry/exit markers and selected entry, stop, and target
  levels come from saved engine trade records. Toggle available VWAP, EMA,
  opening-range, VWAP-band, and range-boundary chart layers. The core chart
  and trade ledger work for every registered strategy; available layers vary
  by strategy.
- Inspect recent saved equity and drawdown, daily and monthly net P&L,
  month-end percentage returns, trade P&L distribution, and saved regime
  analyzer days. Python calculates all performance values.
- Compare 2–8 saved runs side by side, including changed parameters, filter
  switches, execution settings, and risk settings.
- Select a saved regime-analyzer run to group this strategy's trades by its
  daily 10:00 ET regime. Trades entered before the analyzer's timestamp are
  excluded; check the source-settings indicator before interpreting the table.
- Show times in `America/New_York`. The chart does not resample or recalculate
  market data or trading performance. Candles retain bar-open timestamps;
  an indicator shown on a candle is available only after that candle closes.

API-created runs save exact candles, indicator snapshots when available, and
equity samples. Older experiments lacking these snapshots remain available
for metrics and trades; missing charts or overlays display an availability
message. Saved YAML setups with `source: upload` require selecting a new file
for each run. Monthly returns are available for newly saved API runs; older
runs retain their saved metrics and daily/monthly P&L.

Large backtests still run within a single HTTP request. Keep the app window
open until the run finishes. The research interface uses bounded candle and
equity windows; headline metrics always refer to the full Python backtest.

## Build check

From `frontend/`, run `npm run build`. It checks TypeScript and creates a
production bundle in `frontend/dist/`.
