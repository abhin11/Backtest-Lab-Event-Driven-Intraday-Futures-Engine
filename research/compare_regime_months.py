"""Compare 10:00 ET regime observations with independent ORB7/MR7 daily trades.

Uses the existing daily research log and saved monthly trade CSVs; it does not
rerun strategies or choose a strategy based on the outcome.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from research.daily_research_log import REGIME_FIELDS, ROOT, TZ


DEFAULT_MONTHS = ["2026-02", "2025-06", "2026-05", "2025-04"]
OUT_DIR = ROOT / "output" / "regime_four_months"
TRADE_PATHS = {
    "ORB7": ROOT / "output" / "monthly_orb_vwap",
    "MR7": ROOT / "output" / "monthly_mean_reversion" / "stop7_rr2p5_qty3",
}


def _trades(month: str, strategy: str) -> pd.DataFrame:
    path = TRADE_PATHS[strategy] / f"MES_{month}_trades.csv"
    trades = pd.read_csv(path)
    if not trades.empty:
        trades["date"] = (pd.to_datetime(trades["entry_time"], utc=True)
                          .dt.tz_convert(TZ).dt.strftime("%Y-%m-%d"))
    else:
        trades["date"] = pd.Series(dtype=str)
    trades.insert(0, "strategy", strategy)
    return trades


def build(months: list[str], out_dir: Path = OUT_DIR) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    if len(months) != 4 or len(set(months)) != 4:
        raise ValueError("Provide exactly four distinct YYYY-MM months")
    log = pd.read_csv(ROOT / "output" / "daily_research" / "daily_research_log.csv",
                      dtype={"date": str})
    log["month"] = log["date"].str[:7]
    selected = log.loc[log["month"].isin(months)].copy()
    if not set(months).issubset(set(selected["month"])):
        raise ValueError(f"Missing daily research rows for: {set(months) - set(selected['month'])}")
    if selected.duplicated("date").any():
        raise ValueError("Daily research log has duplicate dates")

    all_trades = pd.concat([_trades(month, strategy)
                            for month in months for strategy in TRADE_PATHS], ignore_index=True)
    valid_dates = set(selected["date"])
    if not set(all_trades["date"]).issubset(valid_dates):
        raise ValueError("Trade file has a date missing from the daily research log")

    for strategy, prefix in (("ORB7", "orb7"), ("MR7", "mr7")):
        subset = all_trades.loc[all_trades["strategy"].eq(strategy)]
        grouped = subset.groupby("date").agg(trades=("net_pnl", "size"),
                                              net_pnl=("net_pnl", "sum"))
        complete = selected.loc[selected["data_status"].eq("session_complete")].set_index("date")
        actual = grouped.reindex(complete.index).fillna(0)
        if not actual["trades"].eq(complete[f"{prefix}_trades"]).all():
            raise ValueError(f"{strategy} trade counts do not reconcile with daily log")
        if not (actual["net_pnl"] - complete[f"{prefix}_net_pnl"]).abs().lt(0.01).all():
            raise ValueError(f"{strategy} P&L does not reconcile with daily log")
        selected[f"{prefix}_result"] = selected.apply(
            lambda row: "INCOMPLETE" if row["data_status"] != "session_complete"
            else "NO TRADE" if row[f"{prefix}_trades"] == 0
            else f"{int(row[f'{prefix}_trades'])} trade(s)", axis=1)

    columns = (["month", "date", "data_status", "rth_bars"] + REGIME_FIELDS +
               ["orb7_result", "orb7_trades", "orb7_wins", "orb7_losses", "orb7_net_pnl",
                "mr7_result", "mr7_trades", "mr7_wins", "mr7_losses", "mr7_net_pnl",
                "better_after_close"])
    daily = selected[columns].sort_values("date").reset_index(drop=True)
    summary_rows = []
    labels = {
        "2026-02": "Both profitable", "2025-06": "Both unprofitable",
        "2026-05": "ORB7 loss, MR7 profit", "2025-04": "ORB7 profit, MR7 loss",
    }
    for month in months:
        frame = daily.loc[daily["month"].eq(month)]
        complete = frame.loc[frame["data_status"].eq("session_complete")]
        summary_rows.append({
            "month": month, "selection_reason": labels.get(month, "User selected"),
            "observed_dates": len(frame), "complete_days": len(complete),
            "average_10am_score": complete["directional_score"].mean(),
            "directional_expansion_days": int(complete["regime"].eq("directional_expansion").sum()),
            "mean_reversion_days": int(complete["regime"].eq("mean_reversion").sum()),
            "volatile_chop_days": int(complete["regime"].eq("volatile_chop").sum()),
            "orb7_trade_days": int(complete["orb7_trades"].gt(0).sum()),
            "orb7_trades": int(complete["orb7_trades"].sum()),
            "orb7_net_pnl": complete["orb7_net_pnl"].sum(),
            "mr7_trade_days": int(complete["mr7_trades"].gt(0).sum()),
            "mr7_trades": int(complete["mr7_trades"].sum()),
            "mr7_net_pnl": complete["mr7_net_pnl"].sum(),
        })
    summary = pd.DataFrame(summary_rows)
    summary["month"] = pd.Categorical(summary["month"], months, ordered=True)
    summary = summary.sort_values("month").reset_index(drop=True)
    summary["month"] = summary["month"].astype(str)

    trade_columns = ["strategy", "date", "entry_time", "exit_time", "direction",
                     "entry_price", "exit_price", "quantity", "stop_loss", "take_profit",
                     "gross_pnl", "fees", "net_pnl", "r_multiple", "exit_reason", "month"]
    all_trades = all_trades[trade_columns].sort_values(["date", "entry_time", "strategy"])
    all_trades = all_trades.merge(daily[["date", "data_status"]], on="date", how="left",
                                  validate="many_to_one")
    all_trades["included_in_summary"] = all_trades["data_status"].eq("session_complete")
    out_dir.mkdir(parents=True, exist_ok=True)
    summary.to_csv(out_dir / "monthly_summary.csv", index=False)
    daily.to_csv(out_dir / "daily_comparison.csv", index=False)
    all_trades.to_csv(out_dir / "trades.csv", index=False)
    return summary, daily, all_trades


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("months", nargs="*", default=DEFAULT_MONTHS)
    args = parser.parse_args()
    summary, daily, trades = build(args.months)
    print(summary.to_string(index=False))
    print(f"Saved {len(daily)} daily rows and {len(trades)} trade rows to {OUT_DIR}")


if __name__ == "__main__":
    main()
