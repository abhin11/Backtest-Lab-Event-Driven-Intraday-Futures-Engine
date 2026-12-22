# Backtest Lab platform migration

## Architecture boundary

`backtester/` remains the source of truth for configuration, market data loading,
strategy calculations, execution, risk, metrics, and experiment persistence.
The FastAPI/React application calls those modules. The retired Streamlit
interface did as well. Neither interface calculated P&L or applied trading rules.

The [OpenBacktesting Studio development guide](https://github.com/lucidcog/openbacktesting/blob/main/studio/docs/development.md)
uses a separate React/TypeScript interface that depends on its Python core. Its
[chart model](https://github.com/lucidcog/openbacktesting/blob/main/studio/web/src/chart/model.ts)
keeps bar identities and fills distinct. These are useful design ideas for this
project; its core and protocol are not dependencies of Backtest Lab.

## First increment: Plotly audit and optimization

The previous `BacktestResult.plot_interactive` built one path and up to two price
level traces per trade. It also sent every candle a second time in an invisible
OHLC hover trace. A 30-trade chart could therefore require about 95 traces before
other overlays. Rendering all years of one-minute candles amplified the cost.

The chart now uses the candlestick's native OHLC hover, at most two grouped trade
path traces, and up to three entry/exit marker traces. Stop and target lines are
shapes for the selected trade. This keeps the trace count at six or fewer,
regardless of trade count. Marker text is available on hover instead of covering
candles. The standard Plotly view renders at most 8,000 recent bars;
`plot_interactive(max_bars=None)` still permits a full chart when
explicitly requested. Saved `chart.html` uses the bounded recent view.

These are presentation changes. No strategy, order, cost, risk, metric, YAML, or
experiment schema changed. Existing experiment files remain readable. The
chart's bounded default changes which candles are shown initially, not the
stored backtest results.

Current experiment storage saves metrics and trades, while `market_data.parquet`
is optional and off by default. The API phase must decide how an old run obtains
its exact candles before promising reproducible archived charts. Reloading a
changed source file would show different prices beside unchanged trades. New
runs can preserve an immutable market-data artifact, and older runs should
identify when their original candles are unavailable.

## Second increment: local FastAPI adapter

`backtester/api.py` exposes versioned JSON endpoints for strategy metadata,
existing YAML configurations, new runs, saved experiments, trades, exact chart
windows, and equity/drawdown samples. It calls `run_backtest` and
`ExperimentStore` directly. API-created runs add market and equity Parquet
snapshots; older artifacts remain readable and report when exact candles are
unavailable. The [API contract](API.md) describes time bounds and pagination.

## Third increment: React research interface

`frontend/` contains the Vite, React, TypeScript, Tailwind, and shadcn-style
component shell. The dashboard lists saved experiments, launches an existing
YAML configuration through the API, shows engine metrics and paginated trade
records, and focuses a selected trade in TradingView Lightweight Charts. The
chart loads only an exact saved candle window, displays entry and exit markers,
and draws price lines for the selected trade's entry, stop, and target. Times
are displayed in New York time; timestamps and performance facts still come
from Python. Older experiments without saved candles show a clear message.

The built frontend is served by FastAPI from one local process. Vite remains
available for development with an `/api` proxy. See the [frontend guide](FRONTEND.md).

## Completed interface migration

The main launcher opens the React interface. It can edit and validate YAML
setups, toggle all registered strategy filters, use every existing data source,
run and save experiments, inspect exact trades and chart windows, compare
configurations, and display generic performance analytics. Chart layers are
saved only for new API runs and never participate in signal or fill decisions.
The Python engine remains the sole source of trading results. The legacy
Streamlit interface was removed after the React migration.

The test suite checks API/direct-engine result parity, filter independence,
saved artifact windows, uploads, comparison, and chart layer extraction for
both ORB and mean reversion. A production TypeScript build checks the frontend.
Older experiments without candle/equity snapshots retain metrics and trades;
the interface does not reconstruct missing history from possibly changed files.

The external Studio's [protocol guide](https://github.com/lucidcog/openbacktesting/blob/main/studio/docs/protocol.md)
shows why explicit schema versions, timezones, and saved run identity matter.
Backtest Lab will define its own smaller contract based on its existing artifacts.
