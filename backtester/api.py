"""Local HTTP adapter over the existing Backtest Lab engine and experiment store."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from collections import OrderedDict
import json
import math
from pathlib import Path
import re
from threading import Lock
from typing import Any, Callable
import uuid

from fastapi import FastAPI, File, Form, HTTPException, Query, Response, UploadFile
from fastapi.staticfiles import StaticFiles
import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from pydantic import BaseModel
import yaml

from .ai_studio import (
    build_starter_template,
    delete_saved_custom_strategy,
    generate_strategy_draft,
    list_saved_custom_strategies,
    save_custom_strategy,
    verify_strategy_draft,
)
from .configuration import dump_config, load_config, normalize_config
from .data_sources import load_market_data, resolve_local_data_path
from .experiments import ExperimentStore
from .intel import get_intel, list_intel_history
from .llm import get_public_ai_settings, list_ollama_models, save_ai_settings, test_connection
from .runner import build_engine_config, run_backtest
from .strategy_catalog import STRATEGIES, get_strategy_spec, list_strategy_specs
from .studies import StudyJobManager, run_cost_sensitivity, run_walk_forward
from .validation import (
    bootstrap_sharpe_ci,
    compute_drawdown_episodes,
    compute_monthly_heatmap,
    monte_carlo_permutation,
)


API_VERSION = 1
RUN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,150}\Z")
CONFIG_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\.ya?ml\Z")
MAX_UPLOAD_BYTES = 256 * 1024 * 1024
MARKET_COLUMNS = ["timestamp", "open", "high", "low", "close", "volume"]


class RunRequest(BaseModel):
    config: dict[str, Any]


class SaveConfigRequest(RunRequest):
    name: str


class CompareRequest(BaseModel):
    run_ids: list[str]


class CostSensitivityRequest(BaseModel):
    commission_values: list[float]
    slippage_values: list[float]


class WalkForwardCandidate(BaseModel):
    name: str
    parameters: dict[str, Any]


class WalkForwardRequest(BaseModel):
    candidates: list[WalkForwardCandidate]
    train_sessions: int = 40
    test_sessions: int = 20
    holdout_sessions: int = 0
    max_folds: int = 6
    training_mode: str = "rolling"
    objective: str = "net_profit"


class AISettingsRequest(BaseModel):
    provider: str
    model: str | None = None
    base_url: str | None = None
    api_key: str | None = None
    clear_api_key: bool = False
    temperature: float | None = None


class AITestRequest(BaseModel):
    provider: str | None = None
    model: str | None = None
    base_url: str | None = None
    api_key: str | None = None


class AIGenerateRequest(BaseModel):
    prompt: str = ""
    market: str = "mes"
    existing_python: str = ""
    existing_yaml: str = ""
    feedback: str = ""


class AIStrategyCodeRequest(BaseModel):
    python_code: str
    yaml_config: str
    overwrite: bool = True


class AITemplateRequest(BaseModel):
    market: str = "mes"
    strategy_key: str = "custom_ema_rsi_orb"


class MarketDataCache:
    """Two-entry read-through cache for unchanged local market data."""

    def __init__(self, root: Path, max_bytes: int = 512 * 1024 * 1024):
        self.root = root
        self.max_bytes = max_bytes
        self.entries: OrderedDict[str, tuple[pd.DataFrame, str, int]] = OrderedDict()
        self.lock = Lock()

    def _key(self, cfg: dict[str, Any]) -> str | None:
        source = cfg["source"]
        if source not in {"file", "folder"}:
            return None
        target = (resolve_local_data_path(cfg["path"], self.root) if source == "file"
                  else Path(cfg.get("folder", "input")))
        if not target.is_absolute():
            target = self.root / target
        if source == "file":
            files = [target]
        else:
            files = sorted(target.glob(cfg.get("pattern", "MES *.Last.txt")))
        if not files or any(not item.is_file() for item in files):
            return None
        stamps = [(str(item.resolve()), item.stat().st_size, item.stat().st_mtime_ns)
                  for item in files]
        return json.dumps([cfg, stamps], sort_keys=True, default=str)

    def load(self, cfg: dict[str, Any]) -> tuple[pd.DataFrame, str]:
        key = self._key(cfg)
        if key is None:
            return load_market_data(cfg, project_dir=self.root)
        with self.lock:
            if key in self.entries:
                self.entries.move_to_end(key)
                frame, source, _ = self.entries[key]
                return frame, source
            frame, source = load_market_data(cfg, project_dir=self.root)
            size = int(frame.memory_usage(index=True, deep=False).sum())
            if size <= self.max_bytes:
                self.entries[key] = (frame, source, size)
                while len(self.entries) > 2 or sum(item[2] for item in self.entries.values()) > self.max_bytes:
                    self.entries.popitem(last=False)
            return frame, source


def _clean(value: Any) -> Any:
    """Convert pandas/numpy values to strict JSON without rounding results."""
    if isinstance(value, dict):
        return {str(key): _clean(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_clean(item) for item in value]
    if isinstance(value, (pd.Timestamp, datetime, date)):
        return value.isoformat()
    if isinstance(value, np.generic):
        return _clean(value.item())
    if value is None or value is pd.NA:
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def _rows(frame: pd.DataFrame) -> list[dict[str, Any]]:
    return _clean(frame.to_dict(orient="records"))


def _read_csv(path: Path) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame()
    try:
        return pd.read_csv(path)
    except pd.errors.EmptyDataError:
        return pd.DataFrame()


def _sample_equity(path: Path, target_tz: str = "America/New_York", max_points: int = 400) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    frame = pd.read_parquet(path, columns=["timestamp", "equity"])
    if frame.empty:
        return []
    stamps = pd.to_datetime(frame["timestamp"], utc=True, errors="coerce")
    eq = pd.to_numeric(frame["equity"], errors="coerce")
    valid = stamps.notna() & eq.notna() & np.isfinite(eq)
    if not valid.any():
        return []
    cleaned = pd.DataFrame({
        "timestamp": stamps.loc[valid],
        "equity": eq.loc[valid].astype(float),
    })
    local_dates = cleaned["timestamp"].dt.tz_convert(target_tz).dt.date
    if local_dates.nunique() >= 5:
        cleaned = cleaned.groupby(local_dates, sort=True, as_index=False).last()
    if len(cleaned) > max_points:
        idx = np.unique(np.linspace(0, len(cleaned) - 1, max_points).astype(int))
        cleaned = cleaned.iloc[idx]
    return [
        {"timestamp": row.timestamp.isoformat(), "equity": float(row.equity)}
        for row in cleaned.itertuples(index=False)
    ]


def _folder(project_dir: Path, run_id: str) -> Path:
    if not RUN_ID.fullmatch(run_id):
        raise HTTPException(400, "Invalid experiment ID")
    base = (project_dir / "experiments").resolve()
    folder = (base / run_id).resolve()
    if folder.parent != base or not (folder / "metrics.json").is_file():
        raise HTTPException(404, "Experiment not found")
    return folder


def _parse_bound(value: str | None) -> pd.Timestamp | None:
    if value is None:
        return None
    try:
        stamp = pd.Timestamp(value)
    except (ValueError, TypeError) as error:
        raise HTTPException(422, f"Invalid timestamp: {value}") from error
    if stamp.tzinfo is None:
        raise HTTPException(422, "Chart timestamps require a UTC offset")
    return stamp


def _window(path: Path, *, columns: list[str], limit: int,
            start: pd.Timestamp | None = None,
            end: pd.Timestamp | None = None) -> tuple[pd.DataFrame, bool, int]:
    """Read only enough Parquet row groups for a bounded exact-bar window.

    ``start`` is inclusive and ``end`` is exclusive. With no start, the newest
    matching rows are returned; with a start, the oldest matching rows are returned.
    """
    if start is not None and end is not None and start >= end:
        raise HTTPException(422, "start must be earlier than end")
    reader = pq.ParquetFile(path)
    total = reader.metadata.num_rows
    newest_first = start is None
    indices = range(reader.num_row_groups - 1, -1, -1) if newest_first else range(reader.num_row_groups)
    offsets = [0]
    for i in range(reader.num_row_groups):
        offsets.append(offsets[-1] + reader.metadata.row_group(i).num_rows)
    timestamp_column = reader.schema.names.index("timestamp")
    timestamp_zone = reader.schema_arrow.field("timestamp").type.tz

    parts: list[pd.DataFrame] = []
    found = 0
    for index in indices:
        # New API runs write ordered 8,192-row groups. Skip groups outside the
        # requested interval before touching their OHLCV columns.
        if start is not None or end is not None:
            stats = reader.metadata.row_group(index).column(timestamp_column).statistics
            if stats is not None and stats.has_min_max:
                low, high = pd.Timestamp(stats.min), pd.Timestamp(stats.max)
                if timestamp_zone and low.tzinfo is None:
                    low, high = low.tz_localize("UTC"), high.tz_localize("UTC")
                if low.tzinfo is not None and (
                    (start is not None and high < start) or
                    (end is not None and low >= end)
                ):
                    continue
        group = reader.read_row_group(index, columns=columns).to_pandas()
        group.insert(0, "bar_index", np.arange(offsets[index], offsets[index + 1]))
        times = group["timestamp"]
        if start is not None:
            group = group.loc[times >= start]
        if end is not None:
            group = group.loc[group["timestamp"] < end]
        if group.empty:
            continue
        parts.append(group)
        found += len(group)
        if found > limit:
            break
    if not parts:
        return pd.DataFrame(columns=["bar_index", *columns]), False, total
    if newest_first:
        parts.reverse()
    frame = pd.concat(parts, ignore_index=True)
    return (frame.tail(limit) if newest_first else frame.head(limit)), found > limit, total


def _trades_in_window(folder: Path, first: pd.Timestamp,
                      last: pd.Timestamp) -> list[dict[str, Any]]:
    trades = _read_csv(folder / "trades.csv")
    if trades.empty:
        return []
    entries = pd.to_datetime(trades["entry_time"], utc=True)
    exits = pd.to_datetime(trades["exit_time"], utc=True)
    selected = trades.loc[(entries <= last.tz_convert("UTC")) &
                          (exits >= first.tz_convert("UTC"))].copy()
    selected.insert(0, "trade_number", selected.index + 1)
    return _rows(selected)


def create_app(project_dir: str | Path | None = None) -> FastAPI:
    root = Path(project_dir or Path(__file__).resolve().parents[1]).resolve()
    app = FastAPI(title="Backtest Lab API", version="1.0.0")
    store = ExperimentStore(root)
    save_lock = Lock()
    market_cache = MarketDataCache(root)
    study_jobs = StudyJobManager(root)
    run_pool = ThreadPoolExecutor(max_workers=1)
    run_jobs_lock = Lock()
    run_jobs: dict[str, dict[str, Any]] = {}

    @app.get("/api/v1/health")
    def health():
        return {"schema_version": API_VERSION, "status": "ok"}

    @app.get("/api/v1/strategies")
    def strategies():
        catalog = list_strategy_specs(root)
        return {"schema_version": API_VERSION, "strategies": [
            _clean({"key": key, "label": spec.label,
                    "description": spec.description,
                    "parameters": spec.parameter_defaults,
                    "filters": spec.filter_defaults,
                    "required_data_interval": spec.required_data_interval,
                    "is_custom": key not in STRATEGIES})
            for key, spec in catalog.items()
        ]}

    @app.get("/api/v1/data-files")
    def data_files():
        """List supported local inputs for the run screen without reading market data."""
        input_dir = root / "input"
        files = []
        if input_dir.is_dir():
            for path in input_dir.rglob("*"):
                if not path.is_file() or path.suffix.lower() not in {".csv", ".txt", ".parquet", ".pq"}:
                    continue
                relative = path.relative_to(root).as_posix()
                category = ("Monthly MES" if "mes_monthly" in path.parts
                            else "Quarterly MES" if path.name.startswith("MES ")
                            else "Other files")
                files.append({"path": relative, "label": path.name,
                              "category": category})
        files.sort(key=lambda item: (item["category"], item["label"]))
        return {"schema_version": API_VERSION, "files": files,
                "has_continuous_mes": any(item["category"] == "Quarterly MES" for item in files)}

    @app.get("/api/v1/configs")
    def configs():
        directory = root / "configs"
        names = []
        if directory.exists():
            for path in directory.glob("*.yaml"):
                try:
                    candidate = yaml.safe_load(path.read_text(encoding="utf-8"))
                except (OSError, yaml.YAMLError):
                    continue
                if isinstance(candidate, dict) and isinstance(candidate.get("strategy"), dict) and isinstance(candidate.get("data"), dict):
                    names.append(path.name)
        return {"schema_version": API_VERSION,
                "names": sorted(names)}

    def checked_config(raw: dict[str, Any]) -> dict[str, Any]:
        try:
            normalized = normalize_config(raw, project_dir=root)
            spec = get_strategy_spec(normalized["strategy"]["name"], project_dir=root)
            spec.build_strategy(params=normalized["strategy"]["parameters"],
                                filters=normalized["strategy"]["filters"])
            build_engine_config(normalized)
            return normalized
        except (ValueError, KeyError, TypeError) as error:
            raise HTTPException(422, str(error)) from error

    @app.post("/api/v1/configs/validate")
    def validate_config(request: RunRequest):
        normalized = checked_config(request.config)
        return {"schema_version": API_VERSION, "config": _clean(normalized),
                "yaml": dump_config(normalized, project_dir=root)}

    @app.post("/api/v1/configs", status_code=201)
    def save_config(request: SaveConfigRequest):
        if not CONFIG_NAME.fullmatch(request.name):
            raise HTTPException(400, "Invalid configuration name")
        normalized = checked_config(request.config)
        destination = root / "configs" / request.name
        destination.parent.mkdir(parents=True, exist_ok=True)
        try:
            with destination.open("x", encoding="utf-8") as handle:
                handle.write(dump_config(normalized, project_dir=root))
        except FileExistsError as error:
            raise HTTPException(409, "Configuration already exists") from error
        return {"schema_version": API_VERSION, "name": request.name}

    @app.get("/api/v1/configs/{name}")
    def config(name: str):
        if not CONFIG_NAME.fullmatch(name):
            raise HTTPException(400, "Invalid configuration name")
        path = (root / "configs" / name).resolve()
        if path.parent != (root / "configs").resolve() or not path.is_file():
            raise HTTPException(404, "Configuration not found")
        return {"schema_version": API_VERSION, "name": name,
                "config": _clean(load_config(path))}

    def _run_pipeline(
        raw_config: dict[str, Any],
        upload: bytes | None = None,
        upload_name: str | None = None,
        on_phase: Callable[[str], None] | None = None,
    ) -> dict[str, Any]:
        if on_phase:
            on_phase("Validating configuration")
        normalized = normalize_config(raw_config, project_dir=root)
        if upload is None and normalized["data"]["source"] in {"file", "folder"}:
            if on_phase:
                on_phase("Loading market data")
            data, source = market_cache.load(normalized["data"])
            if on_phase:
                on_phase("Running Python backtest")
            run = run_backtest(normalized, project_dir=root, data=data,
                               source_label=source, capture_chart_layers=True)
        else:
            if on_phase:
                on_phase("Loading data & running Python backtest")
            run = run_backtest(normalized, project_dir=root,
                               upload=upload, upload_name=upload_name,
                               capture_chart_layers=True)
        if on_phase:
            on_phase("Saving experiment snapshots")
        with save_lock:
            destination = store.save(run, snapshot_data=True)
        return {"schema_version": API_VERSION, "run_id": destination.name,
                "source": run.source, "metrics": _clean(run.result.metrics),
                "trade_count": len(run.result.trades)}

    def execute(raw_config: dict[str, Any], upload: bytes | None = None,
                upload_name: str | None = None):
        try:
            return _run_pipeline(raw_config, upload=upload, upload_name=upload_name)
        except FileNotFoundError as error:
            raise HTTPException(404, str(error)) from error
        except (ValueError, KeyError, TypeError) as error:
            raise HTTPException(422, str(error)) from error

    def _submit_async_run(
        raw_config: dict[str, Any],
        upload: bytes | None = None,
        upload_name: str | None = None,
    ) -> dict[str, Any]:
        # Validate config eagerly so bad requests fail immediately with 422.
        checked_config(raw_config)
        job_id = f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-run-{uuid.uuid4().hex[:6]}"
        record: dict[str, Any] = {
            "job_id": job_id,
            "status": "queued",
            "phase": "Queued",
            "created_utc": datetime.now(timezone.utc).isoformat(),
            "run_id": None,
            "source": None,
            "metrics": None,
            "trade_count": None,
            "error": None,
        }
        with run_jobs_lock:
            run_jobs[job_id] = record

        def set_phase(label: str) -> None:
            with run_jobs_lock:
                run_jobs[job_id]["phase"] = label

        def worker() -> None:
            with run_jobs_lock:
                run_jobs[job_id]["status"] = "running"
            try:
                outcome = _run_pipeline(raw_config, upload=upload, upload_name=upload_name, on_phase=set_phase)
            except Exception as exc:  # noqa: BLE001
                with run_jobs_lock:
                    run_jobs[job_id]["status"] = "failed"
                    run_jobs[job_id]["phase"] = "Failed"
                    run_jobs[job_id]["error"] = str(exc)
                return
            with run_jobs_lock:
                run_jobs[job_id].update({
                    "status": "completed",
                    "phase": "Complete",
                    "run_id": outcome["run_id"],
                    "source": outcome["source"],
                    "metrics": outcome["metrics"],
                    "trade_count": outcome["trade_count"],
                })

        run_pool.submit(worker)
        return {"schema_version": API_VERSION, "job": dict(record)}

    @app.post("/api/v1/runs", status_code=201)
    def create_run(request: RunRequest):
        return execute(request.config)

    @app.post("/api/v1/runs/async", status_code=202)
    def create_run_async(request: RunRequest):
        return _submit_async_run(request.config)

    @app.post("/api/v1/runs/upload", status_code=201)
    def create_upload_run(config_json: str = Form(...), file: UploadFile = File(...)):
        filename = Path(file.filename or "").name
        if Path(filename).suffix.lower() not in {".csv", ".parquet", ".pq", ".txt"}:
            raise HTTPException(422, "Upload must be CSV, Parquet, or NinjaTrader TXT")
        data = file.file.read(MAX_UPLOAD_BYTES + 1)
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, "Upload exceeds 256 MiB")
        try:
            config = json.loads(config_json)
        except json.JSONDecodeError as error:
            raise HTTPException(422, "config_json must contain a JSON object") from error
        if not isinstance(config, dict):
            raise HTTPException(422, "config_json must contain a JSON object")
        config.setdefault("data", {})["source"] = "upload"
        return execute(config, upload=data, upload_name=filename)

    @app.post("/api/v1/runs/upload/async", status_code=202)
    def create_upload_run_async(config_json: str = Form(...), file: UploadFile = File(...)):
        filename = Path(file.filename or "").name
        if Path(filename).suffix.lower() not in {".csv", ".parquet", ".pq", ".txt"}:
            raise HTTPException(422, "Upload must be CSV, Parquet, or NinjaTrader TXT")
        data = file.file.read(MAX_UPLOAD_BYTES + 1)
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, "Upload exceeds 256 MiB")
        try:
            config = json.loads(config_json)
        except json.JSONDecodeError as error:
            raise HTTPException(422, "config_json must contain a JSON object") from error
        if not isinstance(config, dict):
            raise HTTPException(422, "config_json must contain a JSON object")
        config.setdefault("data", {})["source"] = "upload"
        return _submit_async_run(config, upload=data, upload_name=filename)

    @app.get("/api/v1/run-jobs/{job_id}")
    def get_run_job(job_id: str):
        if not RUN_ID.fullmatch(job_id):
            raise HTTPException(400, "Invalid run job ID")
        with run_jobs_lock:
            job = run_jobs.get(job_id)
            if job is None:
                raise HTTPException(404, "Run job not found")
            return {"schema_version": API_VERSION, "job": dict(job)}

    @app.get("/api/v1/experiments")
    def experiments(offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200),
                    sort: str = Query("asc", pattern="^(asc|desc)$")):
        index = store.list()
        if sort == "desc":
            index = index.iloc[::-1]
        return {"schema_version": API_VERSION, "total": len(index),
                "offset": offset, "limit": limit,
                "rows": _rows(index.iloc[offset:offset + limit])}

    @app.get("/api/v1/regime-analyzers")
    def regime_analyzers():
        index = store.list()
        if "strategy" not in index:
            return {"schema_version": API_VERSION, "rows": []}
        selected = index.loc[index["strategy"].eq("regime_analyzer")].iloc[::-1]
        return {"schema_version": API_VERSION, "rows": _rows(selected)}

    @app.get("/api/v1/experiments/{run_id}")
    def experiment(run_id: str):
        folder = _folder(root, run_id)
        metrics = json.loads((folder / "metrics.json").read_text(encoding="utf-8"))
        config_data = yaml.safe_load((folder / "config.yaml").read_text(encoding="utf-8"))
        return {"schema_version": API_VERSION, "run_id": run_id,
                "metrics": _clean(metrics), "config": _clean(config_data),
                "has_market_data": (folder / "market_data.parquet").exists(),
                "has_equity": (folder / "equity.parquet").exists(),
                "has_chart_layers": (folder / "chart_layers.parquet").exists()}

    @app.get("/api/v1/experiments/{run_id}/trades")
    def trades(run_id: str, offset: int = Query(0, ge=0),
               limit: int = Query(100, ge=1, le=500)):
        frame = _read_csv(_folder(root, run_id) / "trades.csv")
        page = frame.iloc[offset:offset + limit].copy()
        page.insert(0, "trade_number", page.index + 1)
        return {"schema_version": API_VERSION, "total": len(frame),
                "offset": offset, "limit": limit, "rows": _rows(page)}

    @app.get("/api/v1/experiments/{run_id}/chart")
    def chart(run_id: str, start: str | None = None, end: str | None = None,
              limit: int = Query(2000, ge=1, le=10000)):
        folder = _folder(root, run_id)
        path = folder / "market_data.parquet"
        if not path.exists():
            raise HTTPException(409, "Original market data was not saved for this experiment")
        frame, truncated, total = _window(path, columns=MARKET_COLUMNS,
                                          limit=limit, start=_parse_bound(start),
                                          end=_parse_bound(end))
        layers = []
        layer_path = folder / "chart_layers.parquet"
        if not frame.empty and layer_path.exists():
            layer_columns = pq.ParquetFile(layer_path).schema.names
            layer_frame, _, _ = _window(
                layer_path, columns=layer_columns, limit=len(frame),
                start=frame.iloc[0]["timestamp"],
                end=frame.iloc[-1]["timestamp"] + pd.Timedelta(nanoseconds=1))
            layers = _rows(layer_frame)
        return {"schema_version": API_VERSION, "run_id": run_id,
                "total_bars": total, "truncated": truncated,
                "bars": _rows(frame), "layers": layers,
                "trades": _trades_in_window(folder, frame.iloc[0]["timestamp"],
                                            frame.iloc[-1]["timestamp"]) if not frame.empty else []}

    @app.get("/api/v1/experiments/{run_id}/equity")
    def equity(run_id: str, start: str | None = None, end: str | None = None,
               limit: int = Query(2000, ge=1, le=10000),
               view: str = Query("recent", pattern="^(recent|full)$")):
        folder = _folder(root, run_id)
        path = folder / "equity.parquet"
        if not path.exists():
            raise HTTPException(409, "Equity samples were not saved for this experiment")
        if view == "full" and start is None and end is None:
            frame = pd.read_parquet(path, columns=["timestamp", "equity", "drawdown"])
            total = len(frame)
            if total > limit:
                indices = set(np.linspace(0, total - 1, max(2, limit - 2)).astype(int).tolist())
                dd = pd.to_numeric(frame["drawdown"], errors="coerce").fillna(0.0)
                if float(dd.max()) > 0:
                    trough_idx = int(dd.to_numpy().argmax())
                    indices.add(trough_idx)
                    if trough_idx > 0:
                        eq_before = pd.to_numeric(frame["equity"].iloc[:trough_idx + 1], errors="coerce").to_numpy()
                        indices.add(int(np.nanargmax(eq_before)))
                sampled = frame.iloc[sorted(indices)[:limit]]
                return {"schema_version": API_VERSION, "run_id": run_id,
                        "total_points": total, "truncated": True, "view": "full",
                        "points": _rows(sampled)}
            return {"schema_version": API_VERSION, "run_id": run_id,
                    "total_points": total, "truncated": False, "view": "full",
                    "points": _rows(frame)}
        frame, truncated, total = _window(
            path, columns=["timestamp", "equity", "drawdown"], limit=limit,
            start=_parse_bound(start), end=_parse_bound(end))
        return {"schema_version": API_VERSION, "run_id": run_id,
                "total_points": total, "truncated": truncated, "view": "recent",
                "points": _rows(frame)}

    @app.get("/api/v1/experiments/{run_id}/monthly-pnl")
    def monthly_pnl(run_id: str):
        """Aggregate the saved engine daily P&L in Python for all strategies."""
        daily = _read_csv(_folder(root, run_id) / "daily_pnl.csv")
        if daily.empty:
            return {"schema_version": API_VERSION, "run_id": run_id, "months": []}
        if "date" not in daily or "net_pnl" not in daily:
            raise HTTPException(409, "Saved daily P&L has an unsupported format")
        dates = pd.to_datetime(daily["date"], errors="coerce")
        pnl = pd.to_numeric(daily["net_pnl"], errors="coerce")
        if dates.isna().any() or pnl.isna().any():
            raise HTTPException(409, "Saved daily P&L contains invalid values")
        monthly = (pd.DataFrame({"month": dates.dt.to_period("M").astype(str), "net_pnl": pnl})
                   .groupby("month", as_index=False, sort=True)["net_pnl"].sum())
        return {"schema_version": API_VERSION, "run_id": run_id, "months": _rows(monthly)}

    @app.get("/api/v1/experiments/{run_id}/analytics")
    def analytics(run_id: str):
        folder = _folder(root, run_id)
        trades = _read_csv(folder / "trades.csv")
        daily = _read_csv(folder / "daily_pnl.csv")
        regime = _read_csv(folder / "regime_log.csv")
        returns = _read_csv(folder / "monthly_returns.csv")
        distribution = []
        if "net_pnl" in trades and not trades.empty:
            pnl = pd.to_numeric(trades["net_pnl"], errors="coerce").dropna()
            if not pnl.empty:
                counts, edges = np.histogram(pnl, bins=min(20, max(5, int(np.sqrt(len(pnl))))))
                distribution = [{"low": float(edges[i]), "high": float(edges[i + 1]),
                                 "count": int(counts[i])} for i in range(len(counts))]
        equity_path = folder / "equity.parquet"
        drawdown_episodes = (
            compute_drawdown_episodes(pd.read_parquet(equity_path, columns=["timestamp", "equity"]))
            if equity_path.is_file() else {"available": False, "total": 0, "items": [], "current": None}
        )
        monthly_heatmap = compute_monthly_heatmap(daily, returns)
        return {"schema_version": API_VERSION, "run_id": run_id,
                "monthly_returns": _rows(returns),
                "monthly_heatmap": _clean(monthly_heatmap),
                "drawdown_episodes": _clean(drawdown_episodes),
                "trade_distribution": distribution,
                "daily_total": len(daily), "daily_rows": _rows(daily.tail(120)),
                "regime_total": len(regime), "regime_rows": _rows(regime.tail(100)),
                "regime_counts": _clean(regime["regime"].value_counts().to_dict())
                if "regime" in regime else {}}

    @app.get("/api/v1/experiments/{run_id}/validation")
    def validation(
        run_id: str,
        n_simulations: int = Query(500, ge=10, le=5000),
        n_bootstrap: int = Query(500, ge=10, le=5000),
    ):
        folder = _folder(root, run_id)
        cfg = yaml.safe_load((folder / "config.yaml").read_text(encoding="utf-8"))
        trades = _read_csv(folder / "trades.csv")
        initial_balance = float(cfg.get("risk", {}).get("initial_balance") or 100_000.0)
        max_dd_limit = cfg.get("risk", {}).get("max_drawdown")
        mc = monte_carlo_permutation(
            trades, initial_balance, n_simulations=n_simulations, max_drawdown_limit=max_dd_limit
        )
        equity_path = folder / "equity.parquet"
        if equity_path.is_file():
            eq_frame = pd.read_parquet(equity_path, columns=["timestamp", "equity"])
            tz = cfg.get("data", {}).get("target_timezone") or "America/New_York"
            sharpe_ci = bootstrap_sharpe_ci(eq_frame, timezone=tz, n_bootstrap=n_bootstrap)
        else:
            sharpe_ci = {"available": False, "reason": "Equity snapshot was not saved for this run"}
        return {
            "schema_version": API_VERSION,
            "run_id": run_id,
            "monte_carlo": _clean(mc),
            "bootstrap_sharpe": _clean(sharpe_ci),
        }

    @app.get("/api/v1/experiments/{run_id}/studies")
    def list_studies(run_id: str):
        folder = _folder(root, run_id)
        return {"schema_version": API_VERSION, "run_id": run_id,
                "jobs": _clean(study_jobs.list_for_experiment(folder))}

    @app.post("/api/v1/experiments/{run_id}/studies/cost-sensitivity", status_code=202)
    def start_cost_sensitivity(run_id: str, request: CostSensitivityRequest):
        folder = _folder(root, run_id)
        if not (folder / "market_data.parquet").is_file():
            raise HTTPException(409, "Original market data was not saved for this experiment")
        if not request.commission_values or not request.slippage_values:
            raise HTTPException(422, "Provide at least one commission and one slippage value")
        if len(request.commission_values) * len(request.slippage_values) > 20:
            raise HTTPException(422, "Cost sensitivity grid is capped at 20 scenarios")
        job = study_jobs.submit(
            run_id, folder, "cost_sensitivity",
            lambda progress: run_cost_sensitivity(
                folder, project_dir=root,
                commission_values=request.commission_values,
                slippage_values=request.slippage_values,
                progress=progress,
            ),
        )
        return {"schema_version": API_VERSION, "job": _clean(job)}

    @app.post("/api/v1/experiments/{run_id}/studies/walk-forward", status_code=202)
    def start_walk_forward(run_id: str, request: WalkForwardRequest):
        folder = _folder(root, run_id)
        if not (folder / "market_data.parquet").is_file():
            raise HTTPException(409, "Original market data was not saved for this experiment")
        if not 1 <= len(request.candidates) <= 12:
            raise HTTPException(422, "Provide between 1 and 12 parameter candidates")
        candidates = [{"name": c.name, "parameters": c.parameters} for c in request.candidates]
        job = study_jobs.submit(
            run_id, folder, "walk_forward",
            lambda progress: run_walk_forward(
                folder, project_dir=root,
                candidates=candidates,
                train_sessions=request.train_sessions,
                test_sessions=request.test_sessions,
                holdout_sessions=request.holdout_sessions,
                max_folds=request.max_folds,
                training_mode=request.training_mode,
                objective=request.objective,
                progress=progress,
            ),
        )
        return {"schema_version": API_VERSION, "job": _clean(job)}

    @app.get("/api/v1/studies/{job_id}")
    def study_job(job_id: str):
        if not RUN_ID.fullmatch(job_id):
            raise HTTPException(400, "Invalid study job ID")
        job = study_jobs.get(job_id)
        if job is None:
            raise HTTPException(404, "Study job not found")
        return {"schema_version": API_VERSION, "job": _clean(job)}

    @app.get("/api/v1/experiments/{run_id}/regime-performance")
    def regime_performance(run_id: str, analyzer_id: str):
        folder = _folder(root, run_id)
        analyzer = _folder(root, analyzer_id)
        analyzer_config = yaml.safe_load((analyzer / "config.yaml").read_text(encoding="utf-8"))
        run_config = yaml.safe_load((folder / "config.yaml").read_text(encoding="utf-8"))
        if analyzer_config["strategy"]["name"] != "regime_analyzer":
            raise HTTPException(422, "Choose a market regime analyzer experiment")
        regime = _read_csv(analyzer / "regime_log.csv")
        if not {"date", "analysis_time", "regime"}.issubset(regime.columns):
            raise HTTPException(409, "Analyzer has no saved daily regime data")
        trades = _read_csv(folder / "trades.csv")
        run_data = run_config.get("data") or {}
        ana_data = analyzer_config.get("data") or {}
        src = run_data.get("source")
        keys = ["source", "source_timezone", "target_timezone"]
        if src == "file":
            keys.append("path")
        elif src == "folder":
            keys.extend(["folder", "pattern"])
        source_match = all(run_data.get(key) == ana_data.get(key) for key in keys)
        if src == "yfinance":
            source_match = source_match and run_data.get("yfinance") == ana_data.get("yfinance")
        if src == "upload":
            source_match = False  # Upload contents cannot be identified by config alone.
        regime_dates = pd.to_datetime(regime["date"], errors="coerce").dropna().dt.strftime("%Y-%m-%d")
        analyzer_start = str(regime_dates.min()) if not regime_dates.empty else None
        analyzer_end = str(regime_dates.max()) if not regime_dates.empty else None
        if trades.empty:
            return {"schema_version": API_VERSION, "run_id": run_id,
                    "analyzer_id": analyzer_id, "source_match": source_match,
                    "analyzer_start": analyzer_start, "analyzer_end": analyzer_end,
                    "included_trades": 0, "excluded_pre_analysis": 0,
                    "unmatched_trades": 0, "groups": []}
        timezone = run_config["data"].get("target_timezone") or "America/New_York"
        entries = pd.to_datetime(trades["entry_time"], utc=True, errors="coerce")
        analysis = pd.to_datetime(regime["analysis_time"], utc=True, errors="coerce")
        if entries.isna().any() or analysis.isna().any():
            raise HTTPException(409, "Saved trade or regime timestamps are invalid")
        labels = pd.DataFrame({
            "session_date": pd.to_datetime(regime["date"]).dt.strftime("%Y-%m-%d"),
            "analysis_time_utc": analysis,
            "regime": regime["regime"],
        }).drop_duplicates("session_date", keep="last")
        annotated = trades.copy()
        annotated["entry_utc"] = entries
        annotated["session_date"] = entries.dt.tz_convert(timezone).dt.strftime("%Y-%m-%d")
        annotated = annotated.merge(labels, on="session_date", how="left")
        matched = annotated["analysis_time_utc"].notna()
        eligible = matched & (annotated["entry_utc"] >= annotated["analysis_time_utc"])
        selected = annotated.loc[eligible].copy()
        selected["net_pnl"] = pd.to_numeric(selected["net_pnl"], errors="coerce")
        grouped = selected.groupby("regime", sort=True)["net_pnl"].agg(
            trades="size", net_pnl="sum", expectancy="mean")
        grouped["win_rate"] = selected["net_pnl"].gt(0).groupby(selected["regime"]).mean()
        grouped = grouped.reset_index()
        return {"schema_version": API_VERSION, "run_id": run_id,
                "analyzer_id": analyzer_id, "source_match": source_match,
                "analyzer_start": analyzer_start, "analyzer_end": analyzer_end,
                "included_trades": int(eligible.sum()),
                "excluded_pre_analysis": int((matched & ~eligible).sum()),
                "unmatched_trades": int((~matched).sum()), "groups": _rows(grouped)}

    @app.get("/api/v1/experiments/{run_id}/export/trades")
    def export_trades(run_id: str):
        folder = _folder(root, run_id)
        path = folder / "trades.csv"
        content = path.read_text(encoding="utf-8") if path.is_file() else ""
        return Response(
            content=content,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{run_id}-trades.csv"'},
        )

    @app.get("/api/v1/experiments/{run_id}/export/metrics")
    def export_metrics(run_id: str):
        folder = _folder(root, run_id)
        content = (folder / "metrics.json").read_text(encoding="utf-8")
        return Response(
            content=content,
            media_type="application/json; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{run_id}-metrics.json"'},
        )

    @app.get("/api/v1/experiments/{run_id}/export/config")
    def export_config(run_id: str):
        folder = _folder(root, run_id)
        path = folder / "config.yaml"
        if not path.is_file():
            raise HTTPException(404, "Configuration not found")
        return Response(
            content=path.read_text(encoding="utf-8"),
            media_type="application/x-yaml; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{run_id}-config.yaml"'},
        )

    @app.post("/api/v1/compare")
    def compare(request: CompareRequest):
        if not 2 <= len(request.run_ids) <= 8 or len(set(request.run_ids)) != len(request.run_ids):
            raise HTTPException(422, "Choose 2 to 8 distinct experiments")
        rows = []
        for run_id in request.run_ids:
            folder = _folder(root, run_id)
            config_data = yaml.safe_load((folder / "config.yaml").read_text(encoding="utf-8"))
            tz = (config_data.get("data") or {}).get("target_timezone") or "America/New_York"
            rows.append({
                "run_id": run_id,
                "name": (config_data.get("experiment") or {}).get("name") or run_id,
                "metrics": _clean(json.loads((folder / "metrics.json").read_text(encoding="utf-8"))),
                "config": _clean(config_data),
                "equity": _sample_equity(folder / "equity.parquet", target_tz=tz),
            })
        return {"schema_version": API_VERSION, "runs": rows}

    @app.get("/api/v1/intel")
    def intel(refresh: bool = False):
        return get_intel(root, force_refresh=refresh)

    @app.post("/api/v1/intel/refresh")
    def intel_refresh():
        return get_intel(root, force_refresh=True)

    @app.get("/api/v1/intel/history")
    def intel_history(limit: int = Query(30, ge=1, le=200)):
        return {"schema_version": API_VERSION, "rows": list_intel_history(root, limit=limit)}

    @app.get("/api/v1/ai/settings")
    def ai_settings():
        return get_public_ai_settings(root)

    @app.post("/api/v1/ai/settings")
    def update_ai_settings(request: AISettingsRequest):
        try:
            return save_ai_settings(
                root,
                provider=request.provider,
                model=request.model,
                base_url=request.base_url,
                api_key=request.api_key,
                clear_api_key=request.clear_api_key,
                temperature=request.temperature,
            )
        except ValueError as error:
            raise HTTPException(422, str(error)) from error

    @app.post("/api/v1/ai/test")
    def ai_test(request: AITestRequest):
        try:
            override = request.model_dump(exclude_none=True)
            return test_connection(root, override=override or None)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        except Exception as error:
            raise HTTPException(502, str(error)) from error

    @app.get("/api/v1/ai/ollama/models")
    def ai_ollama_models(base_url: str = "http://localhost:11434"):
        try:
            return {"models": list_ollama_models(base_url)}
        except Exception as error:
            raise HTTPException(502, f"Could not query Ollama at {base_url}: {error}") from error

    @app.post("/api/v1/ai/template")
    def ai_template(request: AITemplateRequest):
        return build_starter_template(market=request.market, strategy_key=request.strategy_key)

    @app.post("/api/v1/ai/generate")
    def ai_generate(request: AIGenerateRequest):
        try:
            return generate_strategy_draft(
                root,
                prompt=request.prompt,
                market=request.market,
                existing_python=request.existing_python,
                existing_yaml=request.existing_yaml,
                feedback=request.feedback,
            )
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        except Exception as error:
            raise HTTPException(502, str(error)) from error

    @app.post("/api/v1/ai/verify")
    def ai_verify(request: AIStrategyCodeRequest):
        try:
            return verify_strategy_draft(request.python_code, request.yaml_config, root=root)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        except Exception as error:
            raise HTTPException(422, f"Smoke test failed: {error}") from error

    @app.get("/api/v1/ai/strategies")
    def ai_list_strategies():
        return {"schema_version": API_VERSION, "strategies": list_saved_custom_strategies(root)}

    @app.post("/api/v1/ai/strategies", status_code=201)
    def ai_save_strategy(request: AIStrategyCodeRequest):
        try:
            return save_custom_strategy(
                root,
                python_code=request.python_code,
                yaml_config=request.yaml_config,
                overwrite=request.overwrite,
            )
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        except Exception as error:
            raise HTTPException(422, f"Could not save strategy: {error}") from error

    @app.delete("/api/v1/ai/strategies/{strategy_key}")
    def ai_delete_strategy(strategy_key: str):
        try:
            return delete_saved_custom_strategy(root, strategy_key)
        except FileNotFoundError as error:
            raise HTTPException(404, str(error)) from error
        except ValueError as error:
            raise HTTPException(400, str(error)) from error

    # A built frontend can be served locally without a Node development server.
    # Register it last so versioned API paths always take precedence.
    frontend = root / "frontend" / "dist"
    if (frontend / "index.html").is_file():
        app.mount("/", StaticFiles(directory=frontend, html=True), name="research-studio")
    return app


app = create_app()
