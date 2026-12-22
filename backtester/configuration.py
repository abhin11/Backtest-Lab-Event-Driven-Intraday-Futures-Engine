from __future__ import annotations

import copy
import hashlib
from pathlib import Path
from typing import Any

import yaml

from .strategy_catalog import get_strategy_spec

DEFAULTS: dict[str, Any] = {
    "version": 1, "experiment": {"name": "Backtest", "tags": []},
    "strategy": {"name": "orb_vwap", "parameters": {}, "filters": {}},
    "data": {"source": "file", "path": "input/MES 12-26.Last.txt", "folder": "input",
             "pattern": "MES *.Last.txt", "back_adjust": True,
             "exclude_incomplete_rth_sessions": True, "expected_rth_bars": 390, "format": "auto",
             "timestamp_column": "timestamp", "source_timezone": "UTC",
             "target_timezone": "America/New_York", "interval": "1min",
             "yfinance": {"ticker": "MES=F", "period": "60d", "interval": "5m", "prepost": False}},
    "execution": {"fill_model": "next_bar_open", "intrabar_priority": "stop",
                  "commission_per_order": 0.0, "commission_per_contract": 0.62,
                  "spread": 0.0, "slippage": 0.25, "tick_size": 0.25,
                  "point_multiplier": 5.0, "whole_contracts": True,
                  "close_open_position_at_end": False},
    "risk": {"initial_balance": 100_000.0, "sizing_mode": "percent", "risk_per_trade_pct": .25,
             "fixed_quantity": None, "max_risk_per_trade": 250.0, "max_daily_loss": 500.0,
             "max_drawdown": 5_000.0, "max_trades_per_day": 1,
             "max_consecutive_losses_per_day": 1},
    "output": {"latest_dir": "output", "experiments_dir": "experiments",
               "save_market_data": False, "save_chart": True},
}


def _merge(base: dict, override: dict) -> dict:
    result = copy.deepcopy(base)
    for key, value in override.items():
        result[key] = _merge(result[key], value) if isinstance(value, dict) and isinstance(result.get(key), dict) else copy.deepcopy(value)
    return result


def normalize_config(raw: dict[str, Any] | None, *, project_dir: str | Path | None = None) -> dict[str, Any]:
    config = _merge(DEFAULTS, raw or {})
    spec = get_strategy_spec(config["strategy"]["name"], project_dir=project_dir)
    unknown = set(config["strategy"]["filters"]) - set(spec.filter_defaults)
    if unknown:
        raise ValueError(f"Unknown filters for {spec.key}: {', '.join(sorted(unknown))}")
    config["strategy"]["parameters"] = _merge(spec.parameter_defaults, config["strategy"]["parameters"])
    config["strategy"]["filters"] = _merge(spec.filter_defaults, config["strategy"]["filters"])
    if config["data"]["source"] not in {"file", "folder", "upload", "yfinance"}:
        raise ValueError("data.source must be file, folder, upload, or yfinance")
    if config["execution"]["fill_model"] != "next_bar_open":
        raise ValueError("Only causal next_bar_open execution is supported")
    if config["execution"]["intrabar_priority"] not in {"stop", "target"}:
        raise ValueError("intrabar_priority must be stop or target")
    if config["risk"]["sizing_mode"] not in {"percent", "fixed"}:
        raise ValueError("risk.sizing_mode must be percent or fixed")
    if float(config["risk"]["initial_balance"]) <= 0:
        raise ValueError("initial_balance must be positive")
    return config


def load_config(path: str | Path) -> dict[str, Any]:
    resolved = Path(path).resolve()
    project_dir = resolved.parent.parent if resolved.parent.name == "configs" else None
    with resolved.open("r", encoding="utf-8") as handle:
        return normalize_config(yaml.safe_load(handle) or {}, project_dir=project_dir)


def loads_config(text: str) -> dict[str, Any]:
    return normalize_config(yaml.safe_load(text) or {})


def dump_config(config: dict[str, Any], *, project_dir: str | Path | None = None) -> str:
    return yaml.safe_dump(normalize_config(config, project_dir=project_dir), sort_keys=False, allow_unicode=True)


def config_hash(config: dict[str, Any], *, project_dir: str | Path | None = None) -> str:
    return hashlib.sha256(dump_config(config, project_dir=project_dir).encode()).hexdigest()[:12]
