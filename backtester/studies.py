"""Read-only cost-sensitivity and walk-forward parameter studies.

Every scenario and fold calls the untouched ``run_backtest`` engine on the
experiment's exact saved ``market_data.parquet`` snapshot.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import copy
from datetime import datetime, timezone
import json
import math
from pathlib import Path
from threading import Lock
from typing import Any, Callable
import uuid

import numpy as np
import pandas as pd
import yaml

from .configuration import normalize_config
from .metrics import calculate_metrics
from .runner import run_backtest


ProgressCallback = Callable[[int, int, str], None]


def _clean_number(value: Any) -> float | int | None:
    if value is None:
        return None
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating, float, int)):
        fval = float(value)
        return fval if math.isfinite(fval) else None
    return None


def _clean_metrics(metrics: dict[str, Any]) -> dict[str, float | int | None]:
    return {str(k): _clean_number(v) for k, v in metrics.items()}


def _load_saved_experiment(experiment_dir: Path) -> tuple[dict[str, Any], pd.DataFrame]:
    config_path = experiment_dir / "config.yaml"
    data_path = experiment_dir / "market_data.parquet"
    if not config_path.is_file():
        raise FileNotFoundError("Experiment configuration is missing")
    if not data_path.is_file():
        raise ValueError("Saved market_data.parquet is required to run studies on exact bars")
    raw_config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    resolved = experiment_dir.resolve()
    project_dir = resolved.parent.parent if resolved.parent.name == "experiments" else resolved.parent
    config = normalize_config(raw_config, project_dir=project_dir)
    data = pd.read_parquet(data_path)
    if data.empty:
        raise ValueError("Saved market_data.parquet is empty")
    return config, data


def run_cost_sensitivity(
    experiment_dir: Path,
    *,
    project_dir: Path,
    commission_values: list[float],
    slippage_values: list[float],
    progress: ProgressCallback | None = None,
) -> dict[str, Any]:
    """Re-run a saved experiment across a commission x slippage grid."""
    if not commission_values or not slippage_values:
        raise ValueError("Provide at least one commission and one slippage value")
    if any(float(c) < 0 for c in commission_values) or any(float(s) < 0 for s in slippage_values):
        raise ValueError("Commission and slippage values cannot be negative")
    commissions = sorted({float(c) for c in commission_values})
    slippages = sorted({float(s) for s in slippage_values})
    total = len(commissions) * len(slippages)
    if total > 20:
        raise ValueError("Cost sensitivity grid is capped at 20 scenarios")

    base_config, data = _load_saved_experiment(experiment_dir)
    rows: list[dict[str, Any]] = []
    completed = 0

    for comm in commissions:
        for slip in slippages:
            if progress:
                progress(completed, total, f"Comm ${comm:.2f} / Slip {slip:.2f}")
            cfg = copy.deepcopy(base_config)
            cfg["execution"]["commission_per_contract"] = comm
            cfg["execution"]["slippage"] = slip
            cfg["output"]["save_chart"] = False
            run = run_backtest(
                cfg,
                project_dir=project_dir,
                data=data,
                source_label="saved-snapshot",
            )
            cleaned = _clean_metrics(run.result.metrics)
            rows.append({
                "commission_per_contract": comm,
                "slippage": slip,
                **cleaned,
            })
            completed += 1

    if progress:
        progress(total, total, "Complete")

    brackets: list[dict[str, Any]] = []
    for comm in commissions:
        subset = sorted(
            (r for r in rows if r["commission_per_contract"] == comm),
            key=lambda r: r["slippage"],
        )
        for left, right in zip(subset, subset[1:]):
            lp, rp = left.get("net_profit"), right.get("net_profit")
            if lp is not None and rp is not None and lp * rp <= 0 and lp != rp:
                brackets.append({
                    "axis": "slippage",
                    "fixed_commission_per_contract": comm,
                    "interval": [left["slippage"], right["slippage"]],
                    "net_profit_pair": [lp, rp],
                })
    for slip in slippages:
        subset = sorted(
            (r for r in rows if r["slippage"] == slip),
            key=lambda r: r["commission_per_contract"],
        )
        for left, right in zip(subset, subset[1:]):
            lp, rp = left.get("net_profit"), right.get("net_profit")
            if lp is not None and rp is not None and lp * rp <= 0 and lp != rp:
                brackets.append({
                    "axis": "commission_per_contract",
                    "fixed_slippage": slip,
                    "interval": [left["commission_per_contract"], right["commission_per_contract"]],
                    "net_profit_pair": [lp, rp],
                })

    return {
        "kind": "cost_sensitivity",
        "baseline": {
            "commission_per_contract": float(base_config["execution"]["commission_per_contract"]),
            "slippage": float(base_config["execution"]["slippage"]),
        },
        "commissions": commissions,
        "slippages": slippages,
        "rows": rows,
        "break_even_brackets": brackets,
    }


def _score_metric(metrics: dict[str, Any], objective: str) -> tuple[bool, float]:
    val = metrics.get(objective)
    if val is not None and isinstance(val, (int, float, np.number)) and math.isfinite(float(val)):
        return True, float(val)
    fallback = metrics.get("net_profit", 0.0)
    fval = float(fallback) if fallback is not None and math.isfinite(float(fallback)) else float("-inf")
    return False, fval


def run_walk_forward(
    experiment_dir: Path,
    *,
    project_dir: Path,
    candidates: list[dict[str, Any]],
    train_sessions: int = 40,
    test_sessions: int = 20,
    holdout_sessions: int = 0,
    max_folds: int = 6,
    training_mode: str = "rolling",
    objective: str = "net_profit",
    progress: ProgressCallback | None = None,
) -> dict[str, Any]:
    """Train-select-freeze-test walk-forward parameter study on saved bars."""
    if not 1 <= len(candidates) <= 12:
        raise ValueError("Provide between 1 and 12 parameter candidates")
    if train_sessions < 5 or test_sessions < 5:
        raise ValueError("train_sessions and test_sessions must each be at least 5")
    if holdout_sessions < 0 or (0 < holdout_sessions < 5):
        raise ValueError("holdout_sessions must be 0 or at least 5")
    if not 1 <= max_folds <= 8:
        raise ValueError("max_folds must be between 1 and 8")
    if training_mode not in {"rolling", "expanding"}:
        raise ValueError("training_mode must be rolling or expanding")
    if objective not in {"net_profit", "sharpe", "profit_factor", "expectancy"}:
        raise ValueError("objective must be net_profit, sharpe, profit_factor, or expectancy")

    base_config, data = _load_saved_experiment(experiment_dir)
    target_tz = base_config["data"].get("target_timezone") or "America/New_York"
    ts = pd.to_datetime(data["timestamp"])
    local_ts = ts.dt.tz_convert(target_tz) if ts.dt.tz is not None else ts
    session_dates = local_ts.dt.date
    unique_dates = sorted(session_dates.unique())

    limit = len(unique_dates) - holdout_sessions
    if limit < train_sessions + test_sessions:
        raise ValueError(
            f"Saved data has {len(unique_dates)} sessions; need at least "
            f"{train_sessions + test_sessions + holdout_sessions} for train + test + holdout"
        )

    boundaries = list(range(train_sessions, limit - test_sessions + 1, test_sessions))[:max_folds]
    total_steps = len(boundaries) * (len(candidates) + 1) + (len(candidates) + 1 if holdout_sessions else 0)
    completed = 0

    def slice_dates(start_idx: int, end_idx: int) -> pd.DataFrame:
        window_dates = set(unique_dates[start_idx:end_idx])
        return data.loc[session_dates.isin(window_dates)].reset_index(drop=True)

    def eval_candidate(cand_params: dict[str, Any], frame: pd.DataFrame) -> Any:
        cfg = copy.deepcopy(base_config)
        cfg["strategy"]["parameters"] = {**cfg["strategy"]["parameters"], **cand_params}
        cfg["output"]["save_chart"] = False
        return run_backtest(cfg, project_dir=project_dir, data=frame, source_label="walk-forward-slice")

    # Validate candidate parameters upfront before running folds
    for candidate in candidates:
        name = str(candidate.get("name") or "").strip()
        params = candidate.get("parameters")
        if not name or not isinstance(params, dict):
            raise ValueError("Each candidate requires a non-empty name and parameters object")
        test_cfg = copy.deepcopy(base_config)
        test_cfg["strategy"]["parameters"] = {**test_cfg["strategy"]["parameters"], **params}
        resolved_exp = experiment_dir.resolve()
        proj_dir = resolved_exp.parent.parent if resolved_exp.parent.name == "experiments" else resolved_exp.parent
        normalize_config(test_cfg, project_dir=proj_dir)

    folds: list[dict[str, Any]] = []
    oos_trade_frames: list[pd.DataFrame] = []
    oos_equity_parts: list[pd.Series] = []
    running_balance = float(base_config["risk"]["initial_balance"])

    def run_fold(fold_label: str, train_start: int, boundary: int, test_end: int, *, is_holdout: bool) -> dict[str, Any]:
        nonlocal completed, running_balance
        train_df = slice_dates(train_start, boundary)
        test_df = slice_dates(boundary, test_end)

        train_scores: list[dict[str, Any]] = []
        for candidate in candidates:
            if progress:
                progress(completed, total_steps, f"{fold_label}: train {candidate['name']}")
            run = eval_candidate(candidate["parameters"], train_df)
            has_obj, score = _score_metric(run.result.metrics, objective)
            train_scores.append({
                "name": candidate["name"],
                "parameters": candidate["parameters"],
                "has_objective": has_obj,
                "score": score,
                "metrics": _clean_metrics(run.result.metrics),
            })
            completed += 1

        # Deterministic selection strictly on training metrics
        chosen = max(train_scores, key=lambda item: (item["has_objective"], item["score"]))
        if progress:
            progress(completed, total_steps, f"{fold_label}: OOS {chosen['name']}")
        oos_run = eval_candidate(chosen["parameters"], test_df)
        completed += 1

        oos_metrics = _clean_metrics(oos_run.result.metrics)
        if not is_holdout:
            if not oos_run.result.trades.empty:
                oos_trade_frames.append(oos_run.result.trades)
            eq_series = oos_run.result.equity_curve
            if not eq_series.empty:
                delta = eq_series - float(base_config["risk"]["initial_balance"])
                compounded = running_balance + delta
                running_balance = float(compounded.iloc[-1])
                oos_equity_parts.append(compounded)

        return {
            "fold": fold_label,
            "is_holdout": is_holdout,
            "train_start": unique_dates[train_start].isoformat(),
            "train_end": unique_dates[boundary - 1].isoformat(),
            "test_start": unique_dates[boundary].isoformat(),
            "test_end": unique_dates[test_end - 1].isoformat(),
            "train_sessions": int(boundary - train_start),
            "test_sessions": int(test_end - boundary),
            "selected_candidate": chosen["name"],
            "selected_parameters": chosen["parameters"],
            "train_metrics": chosen["metrics"],
            "oos_metrics": oos_metrics,
        }

    for idx, boundary in enumerate(boundaries, 1):
        train_start = 0 if training_mode == "expanding" else boundary - train_sessions
        folds.append(run_fold(f"Fold {idx}", train_start, boundary, boundary + test_sessions, is_holdout=False))

    holdout_fold = None
    if holdout_sessions > 0:
        train_start = 0 if training_mode == "expanding" else limit - train_sessions
        holdout_fold = run_fold("Holdout", train_start, limit, len(unique_dates), is_holdout=True)

    if progress:
        progress(total_steps, total_steps, "Complete")

    all_oos_trades = pd.concat(oos_trade_frames, ignore_index=True) if oos_trade_frames else pd.DataFrame()
    all_oos_equity = pd.concat(oos_equity_parts) if oos_equity_parts else pd.Series(
        [float(base_config["risk"]["initial_balance"])],
        index=pd.Index([pd.Timestamp(data["timestamp"].iloc[0])], name="timestamp"),
    )
    aggregate_oos = _clean_metrics(calculate_metrics(all_oos_trades, all_oos_equity))

    return {
        "kind": "walk_forward",
        "training_mode": training_mode,
        "objective": objective,
        "total_sessions": len(unique_dates),
        "train_sessions": train_sessions,
        "test_sessions": test_sessions,
        "holdout_sessions": holdout_sessions,
        "folds": folds,
        "holdout": holdout_fold,
        "aggregate_oos": aggregate_oos,
    }


class StudyJobManager:
    """Bounded background worker pool + disk persistence for read-only studies."""

    def __init__(self, project_dir: Path, max_workers: int = 2):
        self.project_dir = project_dir
        self.pool = ThreadPoolExecutor(max_workers=max_workers)
        self.lock = Lock()
        self.jobs: dict[str, dict[str, Any]] = {}

    def submit(
        self,
        run_id: str,
        experiment_dir: Path,
        kind: str,
        fn: Callable[[ProgressCallback], dict[str, Any]],
    ) -> dict[str, Any]:
        job_id = f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-{kind}-{uuid.uuid4().hex[:6]}"
        record: dict[str, Any] = {
            "job_id": job_id,
            "run_id": run_id,
            "kind": kind,
            "status": "queued",
            "completed": 0,
            "total": 1,
            "label": "Queued",
            "created_utc": datetime.now(timezone.utc).isoformat(),
            "error": None,
            "result": None,
        }
        with self.lock:
            self.jobs[job_id] = record

        def update_progress(completed: int, total: int, label: str) -> None:
            with self.lock:
                job = self.jobs[job_id]
                job["completed"] = int(completed)
                job["total"] = max(1, int(total))
                job["label"] = label

        def worker() -> None:
            with self.lock:
                self.jobs[job_id]["status"] = "running"
            try:
                result = fn(update_progress)
            except Exception as exc:  # noqa: BLE001
                with self.lock:
                    self.jobs[job_id]["status"] = "failed"
                    self.jobs[job_id]["error"] = str(exc)
                    self.jobs[job_id]["label"] = "Failed"
                return

            with self.lock:
                job = self.jobs[job_id]
                job["status"] = "completed"
                job["result"] = result
                job["label"] = "Complete"
                snapshot = copy.deepcopy(job)

            studies_dir = experiment_dir / "studies"
            studies_dir.mkdir(parents=True, exist_ok=True)
            (studies_dir / f"{job_id}.json").write_text(
                json.dumps(snapshot, indent=2, default=str), encoding="utf-8"
            )

        self.pool.submit(worker)
        return copy.deepcopy(record)

    def get(self, job_id: str) -> dict[str, Any] | None:
        with self.lock:
            job = self.jobs.get(job_id)
            if job is not None:
                return copy.deepcopy(job)
        experiments_dir = self.project_dir / "experiments"
        if experiments_dir.is_dir():
            for match in experiments_dir.glob(f"*/studies/{job_id}.json"):
                try:
                    return json.loads(match.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    return None
        return None

    def list_for_experiment(self, experiment_dir: Path) -> list[dict[str, Any]]:
        items: dict[str, dict[str, Any]] = {}
        studies_dir = experiment_dir / "studies"
        if studies_dir.is_dir():
            for path in sorted(studies_dir.glob("*.json"), reverse=True):
                try:
                    payload = json.loads(path.read_text(encoding="utf-8"))
                    items[payload["job_id"]] = payload
                except (OSError, json.JSONDecodeError, KeyError):
                    continue
        with self.lock:
            for job_id, job in self.jobs.items():
                if job["run_id"] == experiment_dir.name:
                    items[job_id] = copy.deepcopy(job)
        return sorted(items.values(), key=lambda item: item["created_utc"], reverse=True)
