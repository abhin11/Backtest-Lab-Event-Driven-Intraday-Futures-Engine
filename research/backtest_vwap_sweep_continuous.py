"""Reproducible, read-only-engine continuous MES VWAP sweep research run."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import pandas as pd

from backtester.configuration import load_config
from backtester.runner import run_backtest


ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "configs" / "vwap_sweep_continuous_mes.yaml"
OUTPUT = Path(os.environ.get("VWAP_SWEEP_OUTPUT", ROOT / "output" / "vwap_sweep_continuous_mes"))
TIMEZONE = "America/New_York"


def main() -> None:
    config = load_config(CONFIG)
    run = run_backtest(config, project_dir=ROOT)
    trades = run.result.trades.copy()
    entries = run.result.entry_log.copy()
    stamps = run.data["timestamp"].dt.tz_convert(TIMEZONE)
    periods = stamps.dt.strftime("%Y-%m")
    months = sorted(periods.unique())
    rth = stamps.dt.hour.between(9, 15) & (
        (stamps.dt.hour != 9) | stamps.dt.minute.ge(30))
    rth_counts = pd.DataFrame({"month": periods.loc[rth].to_numpy(),
                               "date": stamps.loc[rth].dt.date.to_numpy()})
    rth_days = rth_counts.groupby("month")["date"].nunique()
    if not trades.empty:
        trades["month"] = pd.to_datetime(trades["entry_time"], utc=True).dt.tz_convert(TIMEZONE).dt.strftime("%Y-%m")
        entries_with_setup = entries[["entry_time", "direction", "setup"]]
        trades = trades.merge(entries_with_setup, on=["entry_time", "direction"],
                              how="left", validate="one_to_one")
        if trades["setup"].isna().any():
            raise ValueError("An executed trade has no matching setup label")
    rows = []
    for month in months:
        subset = trades.loc[trades["month"].eq(month)] if not trades.empty else trades
        pnl = subset["net_pnl"].astype(float) if not subset.empty else pd.Series(dtype=float)
        wins, losses = pnl.loc[pnl.gt(0)], pnl.loc[pnl.lt(0)]
        rows.append({
            "month": month,
            "rth_days": int(rth_days.get(month, 0)),
            "trading_days": int(pd.to_datetime(subset["entry_time"], utc=True)
                                .dt.tz_convert(TIMEZONE).dt.date.nunique()) if not subset.empty else 0,
            "trades": len(subset), "wins": len(wins), "losses": len(losses),
            "win_rate": len(wins) / len(subset) if len(subset) else 0.0,
            "gross_pnl": float(subset["gross_pnl"].sum()) if len(subset) else 0.0,
            "fees": float(subset["fees"].sum()) if len(subset) else 0.0,
            "net_profit": float(pnl.sum()),
            "profit_factor": float(wins.sum() / -losses.sum()) if len(losses) else None,
            "expectancy": float(pnl.mean()) if len(pnl) else 0.0,
            "sweep_trades": int(subset["setup"].eq("SETUP_A_SWEEP").sum()) if len(subset) else 0,
            "sweep_net": float(subset.loc[subset["setup"].eq("SETUP_A_SWEEP"), "net_pnl"].sum()) if len(subset) else 0.0,
            "pullback_trades": int(subset["setup"].eq("SETUP_B_TREND_PULLBACK").sum()) if len(subset) else 0,
            "pullback_net": float(subset.loc[subset["setup"].eq("SETUP_B_TREND_PULLBACK"), "net_pnl"].sum()) if len(subset) else 0.0,
        })
    OUTPUT.mkdir(parents=True, exist_ok=True)
    monthly = pd.DataFrame(rows)
    monthly.to_csv(OUTPUT / "monthly_results.csv", index=False)
    monthly.to_json(OUTPUT / "monthly_results.json", orient="records")
    trades.to_csv(OUTPUT / "trades.csv", index=False)
    entries.to_csv(OUTPUT / "entry_log.csv", index=False)
    (OUTPUT / "metrics.json").write_text(json.dumps({
        "source": run.source, "bars": len(run.data),
        "first_bar": str(stamps.iloc[0]), "last_bar": str(stamps.iloc[-1]),
        "metrics": run.result.metrics,
    }, indent=2, default=float), encoding="utf-8")
    (OUTPUT / "config.yaml").write_text(CONFIG.read_text(encoding="utf-8"), encoding="utf-8")
    print(json.dumps({"bars": len(run.data), "trades": len(trades),
                      "net_profit": run.result.metrics["net_profit"],
                      "months": len(rows), "output": str(OUTPUT)}, default=float), flush=True)


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    main()
