"""Compare fixed-stop ORB VWAP or mean-reversion scenarios by MES month."""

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


PROFILES = {
    "orb_vwap": {
        "config": "continuous_mes.yaml",
        "cases": {
            "stop5_rr2_qty3": (5.0, 2.0, 3),
            "stop10_rr2_qty2": (10.0, 2.0, 2),
        },
    },
    "mean_reversion": {
        "config": "mean_reversion.yaml",
        "cases": {
            "stop7_rr2p5_qty3": (7.0, 2.5, 3),
            "stop5_rr2_qty3": (5.0, 2.0, 3),
            "stop10_rr2_qty2": (10.0, 2.0, 2),
        },
    },
}


def _run_month(job: tuple[str, list[str], str, str]) -> list[dict]:
    month, paths, output_dir, profile_name = job
    profile = PROFILES[profile_name]
    frames = [load_semicolon_ohlcv(
        path, source_timezone="UTC", timezone="America/New_York",
        interval=None, timestamps_are_bar_end=True, source_bar_interval="1min"
    ) for path in paths]
    data = pd.concat(frames, ignore_index=True)
    if not data["timestamp"].is_monotonic_increasing or data["timestamp"].duplicated().any():
        raise ValueError(f"Monthly timestamps overlap or are unsorted for {month}")
    current = data["timestamp"].dt.strftime("%Y-%m").eq(month)
    rth_days = _session_count(data, current)
    warmup_sessions = _session_count(data, ~current)
    rows = []
    for name, (stop, rr, contracts) in profile["cases"].items():
        cfg = load_config(ROOT / "configs" / profile["config"])
        cfg["experiment"]["name"] = f"MES {month} {profile_name} {name}"
        cfg["execution"].update(commission_per_order=0, commission_per_contract=0,
                                slippage=0, spread=0)
        cfg["risk"].update(initial_balance=25_000, sizing_mode="fixed",
                           fixed_quantity=contracts, max_risk_per_trade=250,
                           max_daily_loss=250, max_trades_per_day=2,
                           max_consecutive_losses_per_day=1, max_drawdown=None)
        cfg["strategy"]["name"] = profile_name
        params = cfg["strategy"].setdefault("parameters", {})
        params.update(fixed_stop_points=stop, max_entries_per_day=2)
        if profile_name == "mean_reversion":
            params["fixed_stop_r_multiple"] = rr
            cfg["strategy"].setdefault("filters", {})["use_fixed_point_target"] = True
        else:
            params["risk_reward_multiple"] = rr
        cfg["strategy"].setdefault("filters", {})["use_fixed_point_stop"] = True
        trades = run_backtest(cfg, project_dir=ROOT, data=data).result.trades.copy()
        if not trades.empty:
            trades["entry_time"] = pd.to_datetime(trades["entry_time"])
            trades = trades.loc[trades["entry_time"].dt.strftime("%Y-%m").eq(month)].copy()
            trades["month"] = month
            if not trades["quantity"].eq(contracts).all():
                raise ValueError(f"Unexpected quantity in {month} {name}")
            if not (trades["entry_price"] - trades["stop_loss"]).abs().round(8).eq(stop).all():
                raise ValueError(f"Unexpected stop distance in {month} {name}")
            if not (trades["entry_price"] - trades["take_profit"]).abs().ge(stop * rr).all():
                raise ValueError(f"Target below stop × R in {month} {name}")
        case_dir = Path(output_dir) / name
        case_dir.mkdir(parents=True, exist_ok=True)
        if trades.empty:
            trades = pd.DataFrame(columns=["entry_time", "exit_time", "direction",
                                           "entry_price", "exit_price", "quantity",
                                           "stop_loss", "take_profit", "gross_pnl",
                                           "fees", "net_pnl", "r_multiple",
                                           "holding_time", "exit_reason", "month"])
        trades.to_csv(case_dir / f"MES_{month}_trades.csv", index=False)
        rows.append({"case": name, **_metrics(trades, month, rth_days, warmup_sessions)})
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=PROFILES, default="orb_vwap")
    parser.add_argument("--month", help="Optional YYYY-MM month for a single-month check")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--output-dir", type=Path)
    args = parser.parse_args()
    if args.output_dir is None:
        args.output_dir = ROOT / "output" / f"monthly_{args.profile}"
    files = sorted((ROOT / "input" / "mes_monthly").glob("MES_*.txt"), key=_month_key)
    if len(files) != 59:
        raise ValueError(f"Expected 59 monthly files; found {len(files)}")
    jobs = [(str(_month_key(path)), [str(p) for p in files[max(0, i - 2):i + 1]],
             str(args.output_dir), args.profile) for i, path in enumerate(files)]
    if args.month:
        jobs = [job for job in jobs if job[0] == args.month]
        if not jobs:
            raise ValueError(f"No monthly file for {args.month}")
    if args.workers > 1:
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            rows = [row for month_rows in pool.map(_run_month, jobs) for row in month_rows]
    else:
        rows = [row for job in jobs for row in _run_month(job)]
    results = pd.DataFrame(rows)
    for name, (stop, rr, contracts) in PROFILES[args.profile]["cases"].items():
        case_dir = args.output_dir / name
        results.loc[results["case"].eq(name)].drop(columns="case").to_csv(
            case_dir / "monthly_results.csv", index=False)
        (case_dir / "settings.json").write_text(json.dumps({
            "strategy": args.profile, "stop_points": stop, "risk_reward": rr,
            "contracts": contracts,
            "target": (f"max(VWAP distance, {stop:g} * {rr:g})"
                       if args.profile == "mean_reversion" else
                       f"max({stop:g}, algorithmic stop distance) * {rr:g}"),
            "fixed_point_target_enabled": args.profile == "mean_reversion",
            "commission": 0, "slippage": 0, "initial_balance": 25_000,
            "max_daily_loss": 250, "max_trades_per_day": 2,
            "stop_after_first_loss": True,
            "warmup": "Up to two prior monthly files; score target-month trades only",
            "prices": "Unadjusted recorded monthly MES lines",
        }, indent=2), encoding="utf-8")
    print(results.groupby("case").agg(months=("month", "size"), trades=("trades", "sum"),
                                       wins=("wins", "sum"), net_profit=("net_profit", "sum")))


if __name__ == "__main__":
    main()
