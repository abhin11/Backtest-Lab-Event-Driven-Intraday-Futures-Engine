from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd

from .configuration import load_config, normalize_config
from .data_sources import load_market_data
from .engine import BacktestConfig, Backtester
from .risk import RiskConfig
from .strategy_catalog import get_strategy_spec
from .chart_layers import build_chart_layers


@dataclass
class BacktestRun:
    config: dict[str, Any]
    data: pd.DataFrame
    source: str
    result: Any


def build_engine_config(config: dict[str, Any]) -> BacktestConfig:
    e, r = config["execution"], config["risk"]
    percent = float(r["risk_per_trade_pct"]) / 100 if r["sizing_mode"] == "percent" else None
    fixed = r.get("fixed_quantity") if r["sizing_mode"] == "fixed" else None
    return BacktestConfig(
        initial_balance=float(r["initial_balance"]), risk_per_trade=percent, fixed_quantity=fixed,
        commission=float(e["commission_per_order"]), commission_per_contract=float(e["commission_per_contract"]),
        spread=float(e["spread"]), slippage=float(e["slippage"]),
        contract_multiplier=float(e["point_multiplier"]), integer_quantity=bool(e["whole_contracts"]),
        conservative_intrabar=e["intrabar_priority"] == "stop", tick_size=float(e["tick_size"]),
        close_open_position_at_end=bool(e["close_open_position_at_end"]),
        risk=RiskConfig(max_daily_loss=r.get("max_daily_loss"), max_drawdown=r.get("max_drawdown"),
                        max_risk_per_trade=r.get("max_risk_per_trade"), max_trades_per_day=r.get("max_trades_per_day"),
                        max_consecutive_losses_per_day=r.get("max_consecutive_losses_per_day")),
    )


def run_backtest(raw_config: dict[str, Any], *, project_dir: str | Path = ".",
                 upload: bytes | None = None, upload_name: str | None = None,
                 data: pd.DataFrame | None = None,
                 source_label: str | None = None,
                 capture_chart_layers: bool = False) -> BacktestRun:
    config = normalize_config(raw_config, project_dir=project_dir)
    if data is None:
        data, source = load_market_data(config["data"], project_dir=project_dir,
                                        upload=upload, upload_name=upload_name)
    else:
        source = source_label or "provided-dataframe"
    spec = get_strategy_spec(config["strategy"]["name"], project_dir=project_dir)
    if spec.required_data_interval:
        rule = spec.required_data_interval
        data = (data.set_index("timestamp").resample(rule, label="left", closed="left")
                .agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"})
                .dropna().reset_index())
    strategy = spec.build_strategy(params=config["strategy"]["parameters"],
                                   filters=config["strategy"]["filters"])
    result = Backtester(config=build_engine_config(config)).run(strategy, data)
    if capture_chart_layers:
        result.chart_layers = build_chart_layers(data, strategy, config)
    return BacktestRun(config, data, source, result)


def _run_path(path: str) -> BacktestRun:
    return run_backtest(load_config(path), project_dir=Path(path).resolve().parent.parent)


def run_config_files(paths: list[str], workers: int = 1) -> list[BacktestRun]:
    if workers <= 1:
        return [_run_path(path) for path in paths]
    with ProcessPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(_run_path, paths))
