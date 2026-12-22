from __future__ import annotations

import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from backtester.configuration import load_config, normalize_config
from backtester.data_sources import load_market_data
from backtester.runner import run_backtest
from backtester.strategy_catalog import get_strategy_spec


PROJECT_DIR = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class DatasetJob:
    path: str
    config_path: str
    output_dir: str


def _json_value(value: Any) -> Any:
    if value is None or value is pd.NA:
        return None
    if isinstance(value, (pd.Timestamp, np.datetime64)):
        return pd.Timestamp(value).isoformat()
    if isinstance(value, (pd.Timedelta, np.timedelta64)):
        return str(pd.Timedelta(value))
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating, float)):
        return None if pd.isna(value) or np.isinf(value) else float(value)
    if isinstance(value, (np.bool_,)):
        return bool(value)
    if isinstance(value, Path):
        return str(value)
    return value


def _records(frame: pd.DataFrame) -> list[dict[str, Any]]:
    if frame.empty:
        return []
    converted = frame.copy()
    for column in converted.columns:
        if pd.api.types.is_datetime64_any_dtype(converted[column]):
            converted[column] = converted[column].map(
                lambda value: value.isoformat() if pd.notna(value) else None
            )
    return [
        {str(key): _json_value(value) for key, value in row.items()}
        for row in converted.to_dict(orient="records")
    ]


def _trade_metrics(trades: pd.DataFrame, initial_balance: float) -> dict[str, Any]:
    if trades.empty:
        return {
            "trades": 0,
            "net_profit": 0.0,
            "total_return": 0.0,
            "win_rate": 0.0,
            "profit_factor": None,
            "expectancy": 0.0,
            "average_win": None,
            "average_loss": None,
            "largest_win": None,
            "largest_loss": None,
            "max_drawdown": 0.0,
            "max_losing_streak": 0,
        }
    pnl = trades["net_pnl"].astype(float)
    wins = pnl[pnl > 0]
    losses = pnl[pnl < 0]
    gross_profit = float(wins.sum())
    gross_loss = float(-losses.sum())
    equity = initial_balance + pnl.cumsum()
    drawdown = equity.cummax() - equity
    streak = 0
    longest = 0
    for value in pnl:
        streak = streak + 1 if value < 0 else 0
        longest = max(longest, streak)
    net = float(pnl.sum())
    return {
        "trades": int(len(trades)),
        "net_profit": net,
        "total_return": net / initial_balance,
        "win_rate": float((pnl > 0).mean()),
        "profit_factor": gross_profit / gross_loss if gross_loss else None,
        "expectancy": float(pnl.mean()),
        "average_win": float(wins.mean()) if not wins.empty else None,
        "average_loss": float(losses.mean()) if not losses.empty else None,
        "largest_win": float(wins.max()) if not wins.empty else None,
        "largest_loss": float(losses.min()) if not losses.empty else None,
        "max_drawdown": float(drawdown.max()),
        "max_losing_streak": int(longest),
    }


def _regime_performance(trades: pd.DataFrame) -> pd.DataFrame:
    columns = [
        "regime", "trades", "trading_days", "net_profit", "win_rate",
        "profit_factor", "expectancy", "average_win", "average_loss",
    ]
    if trades.empty or "regime" not in trades:
        return pd.DataFrame(columns=columns)
    rows: list[dict[str, Any]] = []
    for regime, group in trades.groupby("regime", dropna=False):
        metrics = _trade_metrics(group, 25_000.0)
        rows.append({
            "regime": regime if pd.notna(regime) else "unclassified",
            "trades": metrics["trades"],
            "trading_days": int(group["entry_date"].nunique()),
            "net_profit": metrics["net_profit"],
            "win_rate": metrics["win_rate"],
            "profit_factor": metrics["profit_factor"],
            "expectancy": metrics["expectancy"],
            "average_win": metrics["average_win"],
            "average_loss": metrics["average_loss"],
        })
    return pd.DataFrame(rows, columns=columns).sort_values("net_profit", ascending=False)


def _daily_market_stats(data: pd.DataFrame) -> pd.DataFrame:
    frame = data.set_index("timestamp").copy()
    in_rth = (frame.index.time >= pd.Timestamp("09:30").time()) & (
        frame.index.time < pd.Timestamp("16:00").time()
    )
    rth = frame[in_rth].copy()
    if rth.empty:
        return pd.DataFrame(columns=[
            "date", "rth_bars", "daily_open", "daily_high", "daily_low",
            "daily_close", "daily_range", "daily_volume", "close_change_points",
            "close_change_pct", "complete_390_bar_session",
        ])
    grouped = rth.groupby(rth.index.date)
    daily = grouped.agg(
        rth_bars=("close", "size"),
        daily_open=("open", "first"),
        daily_high=("high", "max"),
        daily_low=("low", "min"),
        daily_close=("close", "last"),
        daily_volume=("volume", "sum"),
    ).reset_index(names="date")
    daily["daily_range"] = daily["daily_high"] - daily["daily_low"]
    daily["close_change_points"] = daily["daily_close"].diff()
    daily["close_change_pct"] = daily["daily_close"].pct_change()
    daily["complete_390_bar_session"] = daily["rth_bars"] >= 390
    daily["date"] = daily["date"].astype(str)
    return daily


def _build_regimes(data: pd.DataFrame) -> pd.DataFrame:
    spec = get_strategy_spec("regime_analyzer")
    analyzer = spec.build_strategy()
    analyzer.on_start(data)
    regimes = pd.DataFrame(analyzer.regime_log)
    if not regimes.empty:
        regimes["date"] = regimes["date"].astype(str)
    return regimes


def _prepare_config(config_path: Path, data_path: Path) -> dict[str, Any]:
    config = normalize_config(load_config(config_path))
    config["experiment"]["name"] = f"ORB VWAP dataset analysis - {data_path.stem}"
    config["data"].update({
        "source": "file",
        "path": str(data_path.resolve()),
        "format": "auto",
        "source_timezone": "UTC",
        "target_timezone": "America/New_York",
        "timestamps_are_bar_end": True,
        "source_bar_interval": "1min",
        "interval": "1min",
    })
    config["execution"]["commission_per_order"] = 0.0
    config["execution"]["commission_per_contract"] = 0.0
    config["execution"]["slippage"] = 0.0
    config["risk"].update({
        "initial_balance": 25_000.0,
        "sizing_mode": "fixed",
        "fixed_quantity": 3,
        "max_risk_per_trade": 250.0,
        "max_daily_loss": 250.0,
        "max_trades_per_day": 2,
        "max_consecutive_losses_per_day": 1,
        "max_drawdown": None,
    })
    return config


def analyze_dataset(job: DatasetJob) -> str:
    data_path = Path(job.path)
    config_path = Path(job.config_path)
    output_dir = Path(job.output_dir)
    config = _prepare_config(config_path, data_path)
    data, source = load_market_data(config["data"], project_dir=PROJECT_DIR)
    run = run_backtest(config, project_dir=PROJECT_DIR, data=data)

    trades = run.result.trades.copy()
    if not trades.empty:
        trades["entry_time"] = pd.to_datetime(trades["entry_time"])
        trades["exit_time"] = pd.to_datetime(trades["exit_time"])
        trades["entry_date"] = trades["entry_time"].dt.date.astype(str)
    else:
        trades["entry_date"] = pd.Series(dtype=str)

    regimes = _build_regimes(data)
    daily_market = _daily_market_stats(data)
    regime_columns = [
        "date", "regime", "directional_score", "or_expansion", "efficiency",
        "opening_rvol", "vwap_slope_score", "close_location", "vwap_crossings",
        "or_size", "atr_5m_14", "opening_volume", "volatile_chop_flag",
        "mean_reversion_flag",
    ]
    available_regime_columns = [column for column in regime_columns if column in regimes]
    if not trades.empty:
        trades = trades.merge(
            regimes[available_regime_columns],
            left_on="entry_date",
            right_on="date",
            how="left",
        ).drop(columns=["date"], errors="ignore")

    trade_daily = (
        trades.groupby("entry_date")
        .agg(
            trade_count=("net_pnl", "size"),
            winning_trades=("net_pnl", lambda values: int((values > 0).sum())),
            daily_pnl=("net_pnl", "sum"),
        )
        .reset_index()
        .rename(columns={"entry_date": "date"})
        if not trades.empty
        else pd.DataFrame(columns=["date", "trade_count", "winning_trades", "daily_pnl"])
    )
    daily = daily_market.merge(regimes, on="date", how="left").merge(
        trade_daily, on="date", how="left"
    )
    for column in ["trade_count", "winning_trades", "daily_pnl"]:
        daily[column] = daily[column].fillna(0)
    daily["traded"] = daily["trade_count"] > 0
    daily["profitable_day"] = daily["daily_pnl"] > 0

    initial_balance = float(config["risk"]["initial_balance"])
    metrics = _trade_metrics(trades, initial_balance)
    session_count = int(len(daily_market))
    trading_days = int(trades["entry_date"].nunique()) if not trades.empty else 0
    first_date = pd.to_datetime(daily_market["date"]).min() if session_count else pd.NaT
    last_date = pd.to_datetime(daily_market["date"]).max() if session_count else pd.NaT
    calendar_days = int((last_date - first_date).days + 1) if session_count else 0
    ready_regimes = regimes[regimes["regime"] != "history_warmup"] if not regimes.empty else regimes
    regime_counts = (
        ready_regimes["regime"].value_counts().rename_axis("regime").reset_index(name="sessions")
        if not ready_regimes.empty
        else pd.DataFrame(columns=["regime", "sessions"])
    )
    if not regime_counts.empty:
        regime_counts["share"] = regime_counts["sessions"] / regime_counts["sessions"].sum()

    summary = {
        "dataset": data_path.stem,
        "source_file": data_path.name,
        "source": source,
        "first_date": first_date.date().isoformat() if pd.notna(first_date) else None,
        "last_date": last_date.date().isoformat() if pd.notna(last_date) else None,
        "calendar_span_days": calendar_days,
        "available_rth_sessions": session_count,
        "complete_rth_sessions": int(daily_market["complete_390_bar_session"].sum()),
        "incomplete_rth_sessions": int((~daily_market["complete_390_bar_session"]).sum()),
        "regime_ready_sessions": int(len(ready_regimes)),
        "history_warmup_sessions": int((regimes["regime"] == "history_warmup").sum()) if not regimes.empty else 0,
        "trading_days": trading_days,
        "non_trading_sessions": session_count - trading_days,
        "profitable_trading_days": int((trade_daily["daily_pnl"] > 0).sum()) if not trade_daily.empty else 0,
        "losing_trading_days": int((trade_daily["daily_pnl"] < 0).sum()) if not trade_daily.empty else 0,
        **metrics,
        "median_or_size": float(ready_regimes["or_size"].median()) if not ready_regimes.empty else None,
        "mean_or_expansion": float(ready_regimes["or_expansion"].mean()) if not ready_regimes.empty else None,
        "mean_efficiency": float(ready_regimes["efficiency"].mean()) if not ready_regimes.empty else None,
        "mean_opening_rvol": float(ready_regimes["opening_rvol"].mean()) if not ready_regimes.empty else None,
        "mean_vwap_slope_score": float(ready_regimes["vwap_slope_score"].mean()) if not ready_regimes.empty else None,
        "mean_close_location": float(ready_regimes["close_location"].mean()) if not ready_regimes.empty else None,
        "mean_vwap_crossings": float(ready_regimes["vwap_crossings"].mean()) if not ready_regimes.empty else None,
        "mean_directional_score": float(ready_regimes["directional_score"].mean()) if not ready_regimes.empty else None,
        "median_atr_5m_14": float(ready_regimes["atr_5m_14"].median()) if not ready_regimes.empty else None,
        "median_daily_range": float(daily_market["daily_range"].median()) if not daily_market.empty else None,
        "mean_daily_range": float(daily_market["daily_range"].mean()) if not daily_market.empty else None,
        "close_return_volatility_pct": float(daily_market["close_change_pct"].std()) if len(daily_market) > 1 else None,
        "median_daily_volume": float(daily_market["daily_volume"].median()) if not daily_market.empty else None,
    }
    for regime in ["directional_expansion", "high_volatility_chop", "mixed", "quiet_rotation", "low_volatility_directional"]:
        match = regime_counts.loc[regime_counts["regime"] == regime, "share"]
        summary[f"share_{regime}"] = float(match.iloc[0]) if not match.empty else 0.0

    performance = _regime_performance(trades)
    eligible = performance[performance["trades"] >= 3]
    if eligible.empty:
        summary["best_trade_regime"] = None
        summary["best_trade_regime_expectancy"] = None
    else:
        best = eligible.sort_values("expectancy", ascending=False).iloc[0]
        summary["best_trade_regime"] = best["regime"]
        summary["best_trade_regime_expectancy"] = float(best["expectancy"])

    payload = {
        "summary": {key: _json_value(value) for key, value in summary.items()},
        "regime_distribution": _records(regime_counts),
        "regime_performance": _records(performance),
        "trades": _records(trades),
        "daily": _records(daily),
        "regimes": _records(regimes),
        "assumptions": {
            "strategy": "ORB VWAP",
            "contracts": 3,
            "fixed_stop_points": 7.0,
            "target_rule": "max(7 points, original algorithmic stop distance) x 2.5",
            "commission": 0.0,
            "slippage_points": 0.0,
            "max_trades_per_day": 2,
            "stop_after_first_daily_loss": True,
            "timestamps": "UTC bar-close timestamps converted to America/New_York bar-open timestamps",
            "regime_analysis_time": "10:00 ET using completed 09:30-10:00 interval",
        },
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"{data_path.stem}.json"
    output_path.write_text(json.dumps(payload, indent=2, allow_nan=False), encoding="utf-8")
    return str(output_path)


def _correlation_rows(summaries: pd.DataFrame) -> list[dict[str, Any]]:
    features = {
        "Directional expansion share": "share_directional_expansion",
        "High-volatility chop share": "share_high_volatility_chop",
        "Mixed-regime share": "share_mixed",
        "Quiet-rotation share": "share_quiet_rotation",
        "Mean directional score": "mean_directional_score",
        "Mean OR expansion": "mean_or_expansion",
        "Mean efficiency": "mean_efficiency",
        "Mean opening RVOL": "mean_opening_rvol",
        "Mean VWAP slope score": "mean_vwap_slope_score",
        "Mean VWAP crossings": "mean_vwap_crossings",
        "Median OR size": "median_or_size",
        "Median 5-minute ATR(14)": "median_atr_5m_14",
        "Median daily range": "median_daily_range",
        "Daily close-return volatility": "close_return_volatility_pct",
    }
    rows = []
    for label, column in features.items():
        valid = summaries[[column, "expectancy", "net_profit"]].dropna()
        rows.append({
            "feature": label,
            "datasets": int(len(valid)),
            "correlation_with_expectancy": float(valid[column].corr(valid["expectancy"])) if len(valid) >= 3 else None,
            "correlation_with_net_profit": float(valid[column].corr(valid["net_profit"])) if len(valid) >= 3 else None,
            "interpretation": "Association only; overlapping contracts and small samples prevent causal conclusions.",
        })
    return rows


def build_master(intermediate_dir: Path) -> Path:
    payloads = [json.loads(path.read_text(encoding="utf-8")) for path in sorted(intermediate_dir.glob("MES *.json"))]
    summaries = pd.DataFrame([payload["summary"] for payload in payloads])
    if not summaries.empty:
        summaries = summaries.sort_values(["first_date", "dataset"]).reset_index(drop=True)
        summaries["net_profit_rank"] = summaries["net_profit"].rank(method="min", ascending=False).astype(int)
        summaries["expectancy_rank"] = summaries["expectancy"].rank(method="min", ascending=False).astype(int)
    regime_performance = []
    for payload in payloads:
        for row in payload["regime_performance"]:
            regime_performance.append({"dataset": payload["summary"]["dataset"], **row})
    master = {
        "datasets": _records(summaries),
        "regime_performance": regime_performance,
        "drivers": _correlation_rows(summaries) if not summaries.empty else [],
        "thresholds": [
            {"metric": "OR expansion", "directional": ">= 1.10", "choppy_or_quiet": "< 1.10", "meaning": "Opening range relative to the prior 20-session median."},
            {"metric": "Directional efficiency", "directional": ">= 0.55", "choppy_or_quiet": "<= 0.30", "meaning": "Net opening displacement divided by total one-minute path travelled."},
            {"metric": "Opening RVOL", "directional": ">= 1.10", "choppy_or_quiet": "<= 0.80 suggests quiet", "meaning": "Opening volume relative to the prior 20-session median."},
            {"metric": "VWAP slope score", "directional": ">= 0.25", "choppy_or_quiet": "<= 0.10", "meaning": "Absolute 09:45-10:00 VWAP change divided by 5-minute ATR(14)."},
            {"metric": "Close location", "directional": ">= 0.80 or <= 0.20", "choppy_or_quiet": "0.35-0.65", "meaning": "10:00 close location inside the opening range."},
            {"metric": "VWAP crossings", "directional": "0-1", "choppy_or_quiet": ">= 3", "meaning": "One-minute close crossings of VWAP during 09:30-10:00."},
            {"metric": "Directional score", "directional": ">= 4 of 6", "choppy_or_quiet": "<= 2", "meaning": "Count of enabled directional conditions met."},
            {"metric": "High-volatility chop override", "directional": "n.a.", "choppy_or_quiet": "OR expansion >= 1.20 and efficiency <= 0.30", "meaning": "Large opening movement without directional progress."},
        ],
        "method": {
            "comparison_rule": "Compare datasets independently. Do not sum contract profits because adjacent quarterly contracts can overlap dates.",
            "warmup_rule": "Each dataset starts its own 20-session OR and regime-history warm-up to reproduce standalone tests.",
            "cost_rule": "Commission and slippage are zero for this initial strategy-isolation analysis.",
            "regime_rule": "Regime values are descriptive only and never enable or disable an ORB trade in these reports.",
        },
    }
    output_path = intermediate_dir / "master.json"
    output_path.write_text(json.dumps(master, indent=2, allow_nan=False), encoding="utf-8")
    return output_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Analyze ORB VWAP independently on every MES input dataset")
    parser.add_argument("--config", default="configs/continuous_mes.yaml")
    parser.add_argument("--input-dir", default="input")
    parser.add_argument("--intermediate-dir", default="output/dataset_analysis/_intermediate")
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()

    input_dir = (PROJECT_DIR / args.input_dir).resolve()
    intermediate_dir = (PROJECT_DIR / args.intermediate_dir).resolve()
    config_path = (PROJECT_DIR / args.config).resolve()
    files = sorted(input_dir.glob("MES *.Last.txt"))
    if not files:
        raise FileNotFoundError(f"No MES input files found in {input_dir}")
    jobs = [DatasetJob(str(path), str(config_path), str(intermediate_dir)) for path in files]
    workers = max(1, min(args.workers, len(jobs)))
    if workers == 1:
        outputs = [analyze_dataset(job) for job in jobs]
    else:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            outputs = list(pool.map(analyze_dataset, jobs))
    master = build_master(intermediate_dir)
    print(f"Analyzed {len(outputs)} datasets")
    print(f"Master intermediate: {master}")


if __name__ == "__main__":
    main()
