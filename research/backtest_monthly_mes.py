"""Run ORB VWAP on recorded MES months with prior-session indicator warm-up."""

from __future__ import annotations

import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
from pathlib import Path

import pandas as pd

from backtester.configuration import load_config
from backtester.data import load_semicolon_ohlcv
from backtester.runner import run_backtest


ROOT = Path(__file__).resolve().parents[1]


def _month_key(path: Path) -> pd.Period:
    return pd.Period(datetime.strptime(path.stem[4:], "%b_%y"), freq="M")


def _metrics(trades: pd.DataFrame, month: str, rth_days: int, warmup_sessions: int) -> dict:
    if trades.empty:
        return dict(month=month, rth_days=rth_days, warmup_sessions=warmup_sessions,
                    trading_days=0, trades=0, wins=0, losses=0, win_rate=0.0,
                    net_profit=0.0, profit_factor=None, expectancy=0.0,
                    average_win=None, average_loss=None, max_closed_trade_drawdown=0.0)
    pnl = trades["net_pnl"].astype(float)
    wins, losses = pnl[pnl > 0], pnl[pnl < 0]
    equity = 25_000 + pnl.cumsum()
    return dict(month=month, rth_days=rth_days, warmup_sessions=warmup_sessions,
                trading_days=trades["entry_time"].dt.date.nunique(), trades=len(trades),
                wins=len(wins), losses=len(losses), win_rate=len(wins) / len(trades),
                net_profit=float(pnl.sum()),
                profit_factor=float(wins.sum() / -losses.sum()) if len(losses) else None,
                expectancy=float(pnl.mean()),
                average_win=float(wins.mean()) if len(wins) else None,
                average_loss=float(losses.mean()) if len(losses) else None,
                max_closed_trade_drawdown=float((equity.cummax().clip(lower=25_000) - equity).max()))


def _session_count(data: pd.DataFrame, mask: pd.Series) -> int:
    """Count weekdays with a complete 09:30–09:44 ET opening range."""
    stamps = data.loc[mask & data["timestamp"].dt.day_of_week.lt(5), "timestamp"]
    opening = stamps.dt.time.between(
        datetime.strptime("09:30", "%H:%M").time(),
        datetime.strptime("09:44", "%H:%M").time(),
    )
    return int(stamps.loc[opening].dt.date.value_counts().ge(15).sum())


def _run_one(job: tuple[str, list[str], str, str]) -> dict:
    month, paths, config_path, output_dir = job
    frames = [load_semicolon_ohlcv(
        path, source_timezone="UTC", timezone="America/New_York",
        interval=None, timestamps_are_bar_end=True, source_bar_interval="1min"
    ) for path in paths]
    data = pd.concat(frames, ignore_index=True)
    if not data["timestamp"].is_monotonic_increasing or data["timestamp"].duplicated().any():
        raise ValueError(f"Monthly timestamps overlap or are unsorted for {month}")
    cfg = load_config(config_path)
    cfg["experiment"]["name"] = f"MES {month} ORB VWAP monthly"
    # The same fixed-size, zero-cost setup used in the previous research run.
    cfg["execution"].update(commission_per_order=0, commission_per_contract=0,
                            slippage=0, spread=0)
    cfg["risk"].update(initial_balance=25_000, sizing_mode="fixed", fixed_quantity=3,
                       max_risk_per_trade=250, max_daily_loss=250, max_trades_per_day=2,
                       max_consecutive_losses_per_day=1, max_drawdown=None)
    cfg["strategy"]["name"] = "orb_vwap"
    cfg["strategy"].setdefault("parameters", {}).update(
        fixed_stop_points=7, risk_reward_multiple=2.5, max_entries_per_day=2)
    cfg["strategy"].setdefault("filters", {})["use_fixed_point_stop"] = True
    result = run_backtest(cfg, project_dir=ROOT, data=data).result
    period = data["timestamp"].dt.strftime("%Y-%m")
    current = period.eq(month)
    rth_days = _session_count(data, current)
    warmup_sessions = _session_count(data, ~current)
    trades = result.trades.copy()
    if not trades.empty:
        trades["entry_time"] = pd.to_datetime(trades["entry_time"])
        trades = trades.loc[trades["entry_time"].dt.strftime("%Y-%m").eq(month)].copy()
        trades["month"] = month
        if not trades["quantity"].eq(3).all():
            raise ValueError(f"Unexpected quantity in {month}")
        if not (trades["entry_price"] - trades["stop_loss"]).abs().eq(7).all():
            raise ValueError(f"Unexpected stop distance in {month}")
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    if trades.empty:
        trades = pd.DataFrame(columns=["entry_time", "exit_time", "direction", "entry_price",
                                       "exit_price", "quantity", "stop_loss", "take_profit",
                                       "gross_pnl", "fees", "net_pnl", "r_multiple",
                                       "holding_time", "exit_reason", "month"])
    trades.to_csv(out / f"MES_{month}_trades.csv", index=False)
    return _metrics(trades, month, rth_days, warmup_sessions)


def main() -> None:
    parser = argparse.ArgumentParser(description="Monthly MES ORB VWAP backtests")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "output" / "monthly_orb_vwap")
    parser.add_argument("--rebuild-summary", action="store_true",
                        help="Recalculate summary from existing trade logs without rerunning trades")
    args = parser.parse_args()
    files = sorted((ROOT / "input" / "mes_monthly").glob("MES_*.txt"), key=_month_key)
    if not files:
        raise FileNotFoundError("No MES monthly files; run create_monthly_mes.py")
    config = str(ROOT / "configs" / "continuous_mes.yaml")
    jobs = [(str(_month_key(path)), [str(p) for p in files[max(0, i - 2):i + 1]],
             config, str(args.output_dir)) for i, path in enumerate(files)]
    if args.rebuild_summary:
        rows = []
        for month, paths, _, output_dir in jobs:
            stamps = []
            for path in paths:
                raw = pd.read_csv(path, sep=";", header=None, usecols=[0], names=["timestamp"])
                parsed = pd.to_datetime(raw["timestamp"], format="%Y%m%d %H%M%S", utc=True)
                stamps.append(parsed.dt.tz_convert("America/New_York") - pd.Timedelta(minutes=1))
            data = pd.DataFrame({"timestamp": pd.concat(stamps, ignore_index=True)})
            current = data["timestamp"].dt.strftime("%Y-%m").eq(month)
            trade_path = Path(output_dir) / f"MES_{month}_trades.csv"
            try:
                trades = pd.read_csv(trade_path)
            except pd.errors.EmptyDataError:
                trades = pd.DataFrame()
            if not trades.empty:
                trades["entry_time"] = pd.to_datetime(trades["entry_time"], utc=True).dt.tz_convert("America/New_York")
            rows.append(_metrics(trades, month, _session_count(data, current),
                                 _session_count(data, ~current)))
    elif args.workers > 1:
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            rows = list(pool.map(_run_one, jobs))
    else:
        rows = [_run_one(job) for job in jobs]
    summary = pd.DataFrame(rows).sort_values("month")
    args.output_dir.mkdir(parents=True, exist_ok=True)
    summary.to_csv(args.output_dir / "monthly_results.csv", index=False)
    (args.output_dir / "settings.json").write_text(json.dumps({
        "quantity": 3, "stop_points": 7,
        "target": "max(7, algorithmic stop distance) * 2.5",
        "commission": 0, "slippage": 0, "max_trades_per_day": 2,
        "stop_after_first_loss": True,
        "warmup": "Up to two prior monthly files; score trades entered in target ET month only",
        "prices": "Unadjusted recorded quarterly-source lines in monthly files",
        "rth_days": "Weekdays with all fifteen 09:30-09:44 ET opening-range bars",
        "scope": "Standalone monthly resets; not a continuous compounded account",
    }, indent=2), encoding="utf-8")
    print(summary[["month", "rth_days", "trading_days", "trades", "win_rate", "net_profit", "profit_factor"]].to_string(index=False))
    print(f"Saved results: {args.output_dir / 'monthly_results.csv'}")


if __name__ == "__main__":
    main()
