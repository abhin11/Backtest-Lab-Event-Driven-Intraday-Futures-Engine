# Backtest Lab local API

FastAPI is an adapter around the existing Python engine and experiment store.
It does not calculate signals, fills, risk, or performance. The React app and
CLI use the same YAML files and strategies.

## Start

From the project directory, after installing `requirements.txt`:

```powershell
.\.venv\Scripts\python.exe -m uvicorn backtester.api:app --host 127.0.0.1 --port 8000 --workers 1
```

Open `http://127.0.0.1:8000/docs` to inspect and call the API. It is intended
for a local desktop browser; do not bind it to a public network interface. A
backtest currently completes before its POST request returns. Long runs may
take time; a job queue is a later migration increment.

## Version 1 endpoints

| Endpoint | Purpose |
| --- | --- |
| `GET /api/v1/health` | Version and availability |
| `GET /api/v1/strategies` | Existing strategy parameters and independent filter defaults |
| `GET /api/v1/configs`, `GET /api/v1/configs/{name}` | Existing YAML configurations |
| `POST /api/v1/configs/validate` | Normalize and validate an edited setup without running it |
| `POST /api/v1/configs` | Save a new named YAML setup; existing names are protected |
| `POST /api/v1/runs` | Run and save a JSON `{ "config": <existing YAML mapping> }` request |
| `POST /api/v1/runs/upload` | Run with CSV, Parquet, or NinjaTrader TXT upload (`config_json` and `file` multipart fields) |
| `GET /api/v1/experiments?offset=0&limit=50` | Saved experiment index |
| `GET /api/v1/experiments/{run_id}` | Saved configuration, metrics, and artifact availability |
| `GET /api/v1/experiments/{run_id}/trades?offset=0&limit=100` | Exact engine trade records, paginated |
| `GET /api/v1/experiments/{run_id}/chart?limit=2000` | Exact OHLCV bars and overlapping engine trades |
| `GET /api/v1/experiments/{run_id}/equity?limit=2000` | Engine equity and drawdown samples |
| `GET /api/v1/experiments/{run_id}/monthly-pnl` | Monthly P&L grouped in Python from the saved daily engine artifact |
| `GET /api/v1/experiments/{run_id}/analytics` | Saved monthly equity returns, daily P&L, trade distribution, and regime log |
| `GET /api/v1/regime-analyzers` | Saved market-regime analyzer experiments |
| `GET /api/v1/experiments/{run_id}/regime-performance?analyzer_id=...` | Trade results grouped by a saved analyzer's 10:00 ET regime, using only entries after analysis |
| `POST /api/v1/compare` | Compare 2–8 saved experiment metrics and configurations |

Chart and equity windows accept ISO 8601 `start` (inclusive) and `end`
(exclusive) with a UTC offset. With `start`, the API returns the oldest bars
in the window; otherwise it returns the most recent. `limit` is capped at
10,000. Responses include `truncated` and original `bar_index` values so the
frontend can request adjacent windows without mistaking displayed samples for
new market data. A narrow time window loads only matching Parquet row groups.
Raw data timestamps retain the timezone and bar-open convention from the
existing loader.

Every API-created run adds `market_data.parquet` and `equity.parquet` to its
experiment and the replaceable `output/` directory. This is additive: older
experiments and their YAML, metrics, and trades remain readable. An old run
without saved candles returns HTTP 409 for `/chart`; the API never silently
reloads a possibly changed source file. Missing equity snapshots behave the
same way. Nonfinite metric values become JSON `null`; the underlying saved
metric calculations are unchanged.

New API runs also save `chart_layers.parquet` when the selected strategy has
chartable indicator values, and `monthly_returns.csv` from saved month-end
equity. Chart responses include `layers` aligned with original bar indices.
The layer exporter reads existing strategy indicator series and derives
display-only opening-range levels from the exact saved bars. These values
never enter the strategy or execution path. Older runs without a layer
snapshot return an empty `layers` array.

The regime-performance endpoint joins completed strategy trades to a separate
saved analyzer run by exchange-local session date. Trades entered before that
day's saved analysis timestamp are excluded to avoid look-ahead. The response
reports excluded and unmatched trades and whether source settings match.
Matching settings do not prove uploaded files or downloaded Yahoo snapshots
contain identical prices; verify the dataset when interpreting the comparison.

Local file and folder sources use a two-entry, bounded in-memory cache during
API backtests. The cache key includes data settings, file sizes, and modification
times; changed files are reloaded. Uploads and Yahoo downloads are not cached.

## Validation

```powershell
.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider
```

The API tests compare a new API run with a direct `run_backtest` result, check
legacy experiments, upload handling, bar indices across Parquet row groups,
and repeated saves. The frontend should display these API facts and never
recompute trading P&L.
