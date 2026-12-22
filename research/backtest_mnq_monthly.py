"""Run the original ORB VWAP setup on the combined MNQ file, with MNQ sizing."""

from __future__ import annotations

import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd

from backtester.metrics import calculate_metrics
from backtester.runner import run_backtest
from research.backtest_orb_variant_monthly import build_config


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "input/MNQ_2020_2026/Combined/MNQ_2020_2026_combined.csv"
OUTPUT = ROOT / "output/mnq_orb30_stop10_rr2_qty2_1min"
PRICE_COLS = ["timestamp", "open", "high", "low", "close", "volume"]


def stage_months(folder: Path) -> list[str]:
    raw = pd.read_csv(SOURCE, usecols=PRICE_COLS)
    if raw[PRICE_COLS].isna().any().any():
        raise ValueError("MNQ input has missing OHLCV values")
    # NinjaTrader export: UTC bar-close timestamp. Engine uses exchange-local bar-open.
    raw["timestamp"] = (pd.to_datetime(raw["timestamp"], utc=True)
                        .dt.tz_convert("America/New_York") - pd.Timedelta(minutes=1))
    if not raw.timestamp.is_monotonic_increasing or raw.timestamp.duplicated().any():
        raise ValueError("MNQ input has unsorted or duplicate timestamps")
    if ((raw.high < raw[["open", "close", "low"]].max(axis=1)) |
            (raw.low > raw[["open", "close", "high"]].min(axis=1)) |
            raw.volume.lt(0)).any():
        raise ValueError("MNQ input has invalid OHLCV bars")
    month = raw.timestamp.dt.strftime("%Y-%m")
    months = sorted(month.unique())
    for key, frame in raw.groupby(month, sort=True):
        frame.to_parquet(folder / f"{key}.parquet", index=False)
    return months


def session_count(stamps: pd.Series) -> int:
    in_or = (stamps.dt.dayofweek.lt(5) &
             stamps.dt.time.ge(pd.Timestamp("09:30").time()) &
             stamps.dt.time.lt(pd.Timestamp("10:00").time()))
    return int(stamps.loc[in_or].dt.date.value_counts().ge(30).sum())


def run_month(job: tuple[str, list[str], str, str]) -> dict:
    month, paths, output_path, cache_path = job
    data = pd.concat([pd.read_parquet(p) for p in paths], ignore_index=True)
    cfg = build_config(30, 2, 10, 4)
    cfg["strategy"]["parameters"]["signal_timeframe_minutes"] = 1
    cfg["strategy"]["filters"].update(use_breakeven=False, use_speed_exit=False,
                                      use_trailing_stop=False)
    cfg["execution"]["point_multiplier"] = 2.0
    cfg["experiment"]["name"] = f"MNQ {month} ORB30 10pt 2R 2 contracts"
    result = run_backtest(cfg, project_dir=ROOT, data=data).result
    trades = result.trades.copy()
    if not trades.empty:
        trades["entry_time"] = pd.to_datetime(trades.entry_time)
        current = trades.entry_time.dt.strftime("%Y-%m").eq(month)
        warmup_pnl = float(trades.loc[~current, "net_pnl"].sum())
        trades = trades.loc[current].copy()
        if not trades.empty:
            if not trades.quantity.eq(2).all() or not (trades.entry_price - trades.stop_loss).abs().round(8).eq(10).all():
                raise ValueError(f"Unexpected stop or quantity in {month}")
            if trades.entry_time.dt.date.value_counts().gt(1).any():
                raise ValueError(f"More than one entry in a day in {month}")
    else:
        warmup_pnl = 0.0
    trades["month"] = month
    out = Path(output_path)
    trades.to_csv(out / f"MNQ_{month}_trades.csv", index=False)
    current_bars = data.timestamp.dt.strftime("%Y-%m").eq(month)
    equity = result.equity_curve.loc[current_bars.to_numpy()].copy() - warmup_pnl
    equity.rename("equity").to_frame().to_parquet(Path(cache_path) / f"{month}_equity.parquet")
    metrics = calculate_metrics(trades, equity)
    return {"month": month, "partial_month": month == "2026-12",
            "rth_days": session_count(data.loc[current_bars, "timestamp"]),
            "warmup_sessions": session_count(data.loc[~current_bars, "timestamp"]),
            "trading_days": int(trades.entry_time.dt.date.nunique()) if not trades.empty else 0,
            "wins": int(trades.net_pnl.gt(0).sum()) if not trades.empty else 0,
            "losses": int(trades.net_pnl.lt(0).sum()) if not trades.empty else 0,
            **metrics}


def run(workers: int = 4) -> None:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="mnq_months_", dir=OUTPUT) as tmp:
        staged = Path(tmp)
        months = stage_months(staged)
        print(f"Staged {len(months)} months from {SOURCE.name}", flush=True)
        jobs = [(month, [str(staged / f"{prior}.parquet") for prior in months[max(0, i - 2):i + 1]],
                 str(OUTPUT), str(staged)) for i, month in enumerate(months)]
        if workers == 1:
            rows = [run_month(job) for job in jobs]
        else:
            with ProcessPoolExecutor(max_workers=workers) as pool:
                rows = list(pool.map(run_month, jobs))
        monthly = pd.DataFrame(rows).sort_values("month").reset_index(drop=True)
        trades = pd.concat([pd.read_csv(OUTPUT / f"MNQ_{month}_trades.csv") for month in months],
                           ignore_index=True)
        trades["entry_time"] = pd.to_datetime(trades.entry_time, utc=True)
        trades["exit_time"] = pd.to_datetime(trades.exit_time, utc=True)
        trades = trades.sort_values("entry_time").reset_index(drop=True)
        trades.to_csv(OUTPUT / "all_trades.csv", index=False)
        curves = []
        prior_net = 0.0
        for month in months:
            curve = pd.read_parquet(staged / f"{month}_equity.parquet")["equity"] + prior_net
            curves.append(curve)
            prior_net += float(monthly.loc[monthly.month.eq(month), "net_profit"].iloc[0])
        equity = pd.concat(curves).sort_index()
        equity = equity[~equity.index.duplicated(keep="last")]
        overall = calculate_metrics(trades, equity)
        overall["trading_days"] = int(monthly.trading_days.sum())
        overall["rth_days"] = int(monthly.rth_days.sum())
        overall["months"] = len(months)
        overall["full_months"] = int((~monthly.partial_month).sum())
        overall["partial_months"] = int(monthly.partial_month.sum())
        monthly.to_csv(OUTPUT / "monthly_results.csv", index=False)
        pd.Series(overall, name="value").to_csv(OUTPUT / "overall_results.csv")
        (OUTPUT / "overall_results.json").write_text(json.dumps(overall, indent=2, default=str), encoding="utf-8")
        settings = {"source": str(SOURCE), "source_timezone": "UTC", "timestamps_are_bar_end": True,
                    "strategy": "orb_vwap", "signal_timeframe_minutes": 1,
                    "opening_range_minutes": 30, "fixed_stop_points": 10, "risk_reward_multiple": 2,
                    "contracts": 2, "point_multiplier": 2, "retest_tolerance_ticks": 4,
                    "use_ema_filter": True, "use_retest_filter": True,
                    "use_vwap_filter": False, "use_adaptive_or_filter": False,
                    "use_ema_slope_filter": False, "use_breakeven": False,
                    "use_speed_exit": False, "use_trailing_stop": False,
                    "commission": 0, "slippage": 0, "spread": 0,
                    "initial_balance_per_month": 25000, "max_risk_per_trade": 250,
                    "max_daily_loss": 250, "max_trades_per_day": 1,
                    "max_consecutive_losses_per_day": 1,
                    "warmup": "Up to two prior months; score target-month entries only",
                    "final_month_partial": "2026-12 through 2026-12-11"}
        (OUTPUT / "settings.json").write_text(json.dumps(settings, indent=2), encoding="utf-8")
        print(f"DONE {len(months)} months, {len(trades)} trades, net {overall['net_profit']:.2f}", flush=True)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=4)
    run(parser.parse_args().workers)
