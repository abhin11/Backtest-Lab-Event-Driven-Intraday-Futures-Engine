"""Monthly configurable fixed-stop ORB variant: no VWAP/adaptive OR/EMA slope, one entry, two MES."""

from __future__ import annotations

import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pandas as pd

from research.backtest_monthly_mes import ROOT, _metrics, _month_key, _session_count
from backtester.configuration import load_config
from backtester.data import load_semicolon_ohlcv
from backtester.runner import run_backtest


CASE = "stop7_rr2p5_qty2_no_vwap_no_adaptive_one_entry"
OUTPUT = ROOT / "output" / "monthly_orb_vwap" / CASE


def build_config(opening_range_minutes: int = 30, risk_reward: float = 2.5,
                 stop_points: float = 7, retest_tolerance_ticks: int = 1,
                 strategy_name: str = "orb_vwap", consolidation_bars: int = 3) -> dict:
    config_file = ("orb_failed_breakout.yaml" if strategy_name == "orb_failed_breakout"
                   else "continuous_mes.yaml")
    cfg = load_config(ROOT / "configs" / config_file)
    cfg["strategy"]["parameters"].update(
        opening_range_minutes=opening_range_minutes, fixed_stop_points=stop_points,
        risk_reward_multiple=risk_reward, max_entries_per_day=1,
        retest_tolerance_ticks=retest_tolerance_ticks)
    if strategy_name == "orb_failed_breakout":
        cfg["strategy"]["parameters"]["consolidation_bars"] = consolidation_bars
    cfg["strategy"]["filters"].update(
        use_fixed_point_stop=True, use_vwap_filter=False,
        use_adaptive_or_filter=False, use_ema_slope_filter=False)
    cfg["execution"].update(commission_per_order=0, commission_per_contract=0,
                            slippage=0, spread=0)
    cfg["risk"].update(initial_balance=25_000, sizing_mode="fixed", fixed_quantity=2,
                       max_risk_per_trade=250, max_daily_loss=250,
                       max_trades_per_day=1, max_consecutive_losses_per_day=1,
                       max_drawdown=None)
    return cfg


def _run_month(job: tuple[str, list[str], str, int, float, float, int, str, int]) -> dict:
    (month, paths, output_dir, opening_range_minutes, risk_reward, stop_points,
     retest_tolerance_ticks, strategy_name, consolidation_bars,
     signal_timeframe_minutes, breakeven) = job
    data = pd.concat([load_semicolon_ohlcv(
        path, source_timezone="UTC", timezone="America/New_York", interval=None,
        timestamps_are_bar_end=True, source_bar_interval="1min")
        for path in paths], ignore_index=True)
    if not data["timestamp"].is_monotonic_increasing or data["timestamp"].duplicated().any():
        raise ValueError(f"Unsorted or duplicate timestamps for {month}")
    cfg = build_config(opening_range_minutes, risk_reward, stop_points,
                       retest_tolerance_ticks, strategy_name, consolidation_bars)
    cfg["strategy"]["parameters"]["signal_timeframe_minutes"] = signal_timeframe_minutes
    cfg["strategy"]["filters"]["use_breakeven"] = breakeven
    cfg["experiment"]["name"] = (
        f"MES {month} ORB {opening_range_minutes}m stop{stop_points:g} R{risk_reward:g} "
        "no VWAP/adaptive, one entry, two contracts")
    trades = run_backtest(cfg, project_dir=ROOT, data=data).result.trades.copy()
    if not trades.empty:
        trades["entry_time"] = pd.to_datetime(trades["entry_time"])
        trades = trades.loc[trades["entry_time"].dt.strftime("%Y-%m").eq(month)].copy()
        if not trades["quantity"].eq(2).all():
            raise ValueError(f"Unexpected quantity for {month}")
        if not (trades["entry_price"] - trades["stop_loss"]).abs().round(8).eq(stop_points).all():
            raise ValueError(f"Unexpected stop for {month}")
        if not (trades["entry_price"] - trades["take_profit"]).abs().ge(stop_points * risk_reward - 1e-8).all():
            raise ValueError(f"Unexpected target for {month}")
        if trades["entry_time"].dt.date.value_counts().gt(1).any():
            raise ValueError(f"More than one entry on a day in {month}")
        trades["month"] = month
    else:
        trades = pd.DataFrame(columns=["entry_time", "exit_time", "direction", "entry_price",
                                       "exit_price", "quantity", "stop_loss", "take_profit",
                                       "gross_pnl", "fees", "net_pnl", "r_multiple",
                                       "holding_time", "exit_reason", "month"])
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    trades.to_csv(output / f"MES_{month}_trades.csv", index=False)
    current = data["timestamp"].dt.strftime("%Y-%m").eq(month)
    return _metrics(trades, month, _session_count(data, current),
                    _session_count(data, ~current))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--month", help="Optional YYYY-MM month for a single-month check")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--opening-range-minutes", type=int, default=30)
    parser.add_argument("--risk-reward", type=float, default=2.5)
    parser.add_argument("--stop-points", type=float, default=7)
    parser.add_argument("--retest-tolerance-ticks", type=int, default=1)
    parser.add_argument("--strategy", choices=["orb_vwap", "orb_failed_breakout"], default="orb_vwap")
    parser.add_argument("--consolidation-bars", type=int, default=3)
    parser.add_argument("--signal-timeframe-minutes", type=int, choices=[1, 5], default=1)
    parser.add_argument("--breakeven", action="store_true", help="Move stop to entry at half the actual target distance")
    parser.add_argument("--case", default=CASE, help="Separate output folder name")
    args = parser.parse_args()
    if args.opening_range_minutes <= 0 or args.risk_reward <= 0 or args.stop_points <= 0:
        raise ValueError("Opening range, stop points and risk/reward must be positive")
    if args.retest_tolerance_ticks < 0:
        raise ValueError("Retest tolerance ticks must be non-negative")
    if args.consolidation_bars < 2:
        raise ValueError("Consolidation bars must be at least two")
    output = ROOT / "output" / "monthly_orb_vwap" / args.case
    files = sorted((ROOT / "input" / "mes_monthly").glob("MES_*.txt"), key=_month_key)
    if len(files) != 59:
        raise ValueError(f"Expected 59 monthly files; found {len(files)}")
    jobs = [(str(_month_key(path)), [str(p) for p in files[max(0, i - 2):i + 1]],
             str(output), args.opening_range_minutes, args.risk_reward, args.stop_points,
             args.retest_tolerance_ticks, args.strategy, args.consolidation_bars,
             args.signal_timeframe_minutes, args.breakeven)
            for i, path in enumerate(files)]
    if args.month:
        jobs = [job for job in jobs if job[0] == args.month]
        if not jobs:
            raise ValueError(f"No file for {args.month}")
    if args.workers > 1:
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            rows = list(pool.map(_run_month, jobs))
    else:
        rows = [_run_month(job) for job in jobs]
    output.mkdir(parents=True, exist_ok=True)
    results = pd.DataFrame(rows).sort_values("month")
    results.to_csv(output / "monthly_results.csv", index=False)
    (output / "settings.json").write_text(json.dumps({
        "case": args.case, "strategy": args.strategy,
        "signal_timeframe_minutes": args.signal_timeframe_minutes,
        "use_breakeven": args.breakeven,
        "breakeven_trigger_mode": "target_fraction", "breakeven_trigger_value": 0.5,
        "use_speed_exit": False, "use_trailing_stop": False,
        "opening_range_minutes": args.opening_range_minutes, "stop_points": args.stop_points,
        "retest_tolerance_ticks": args.retest_tolerance_ticks,
        "consolidation_bars": args.consolidation_bars if args.strategy == "orb_failed_breakout" else None,
        "risk_reward": args.risk_reward, "contracts": 2, "max_entries_per_day": 1,
        "use_vwap_filter": False, "use_adaptive_or_filter": False,
        "use_ema_slope_filter": False, "use_ema_filter": True,
        "use_retest_filter": True, "commission": 0, "slippage": 0,
        "initial_balance": 25000, "max_risk_per_trade": 250,
        "max_daily_loss": 250, "max_trades_per_day": 1,
        "target": (f"max({args.stop_points:g}, algorithmic stop distance) "
                   f"* {args.risk_reward:g}"),
        "warmup": "Up to two prior months; score target-month entries only",
    }, indent=2), encoding="utf-8")
    print(results[["month", "trades", "win_rate", "net_profit"]].to_string(index=False))
    print(f"Saved: {output}")


if __name__ == "__main__":
    main()
