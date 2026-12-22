"""Record causal 10:00 ET regime factors and ORB7/MR7 shadow results by day.

NinjaTrader exports go in input/daily_exports. Run --backfill once to populate
the historical log from recorded monthly data and saved monthly trade logs.
Run --refresh repeatedly to upsert new exported sessions. No orders are sent.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, time
from pathlib import Path

import pandas as pd
import yaml

from research.backtest_monthly_mes import _month_key
from backtester.configuration import load_config
from backtester.data import load_semicolon_ohlcv
from backtester.runner import run_backtest
from backtester.strategy_catalog import get_strategy_spec


ROOT = Path(__file__).resolve().parents[1]
DAILY_SETTINGS = yaml.safe_load((ROOT / "configs" / "daily_research.yaml").read_text(encoding="utf-8"))
EXPORT_DIR = Path(os.environ.get(
    "BACKTEST_DAILY_EXPORT_DIR", ROOT / DAILY_SETTINGS["export_folder"]))
OUTPUT_DIR = Path(os.environ.get("BACKTEST_DAILY_OUTPUT_DIR", ROOT / "output" / "daily_research"))
LOG_PATH = OUTPUT_DIR / "daily_research_log.csv"
STATE_PATH = OUTPUT_DIR / "input_state.json"
TZ = "America/New_York"
REGIME_FIELDS = [
    "analysis_time", "regime", "interpretation", "directional_score",
    "enabled_score_factors", "required_directional_score", "or_high", "or_low",
    "or_size", "median_prior_or", "or_expansion", "opening_displacement",
    "opening_path_travel", "efficiency", "opening_volume", "median_prior_volume",
    "opening_rvol", "vwap_0945", "vwap_1000", "atr_5m_14",
    "vwap_slope_score", "close_location", "vwap_crossings",
    "or_expansion_pass", "efficiency_pass", "rvol_pass", "vwap_slope_pass",
    "close_location_pass", "vwap_crossings_pass", "volatile_chop_flag",
    "mean_reversion_flag",
]
SHADOW_FIELDS = [
    "trades", "wins", "losses", "net_pnl", "average_r",
    "stop_exits", "target_exits", "force_closes",
]
LOG_COLUMNS = (["date", "source", "data_status", "rth_bars", "last_bar_et"]
               + REGIME_FIELDS
               + [f"{prefix}_{name}" for prefix in ("orb7", "mr7") for name in SHADOW_FIELDS]
               + ["better_after_close"])


def _monthly_files() -> list[Path]:
    return sorted((ROOT / "input" / "mes_monthly").glob("MES_*.txt"), key=_month_key)


def _load_bars(path: Path) -> pd.DataFrame:
    return load_semicolon_ohlcv(
        path, source_timezone="UTC", timezone=TZ, interval=None,
        timestamps_are_bar_end=True, source_bar_interval="1min",
    )


def _load_export_bars(path: Path) -> pd.DataFrame:
    return load_semicolon_ohlcv(
        path, source_timezone=DAILY_SETTINGS["source_timezone"], timezone=TZ,
        interval=None,
        timestamps_are_bar_end=bool(DAILY_SETTINGS["timestamps_are_bar_end"]),
        source_bar_interval=DAILY_SETTINGS["source_bar_interval"],
    )


def _regime_snapshots(data: pd.DataFrame) -> dict[str, dict]:
    cfg = load_config(ROOT / "configs" / "regime_analyzer.yaml")
    spec = get_strategy_spec("regime_analyzer")
    analyzer = spec.build_strategy(params=cfg["strategy"]["parameters"],
                                   filters=cfg["strategy"]["filters"])
    analyzer.on_start(data)
    return {str(row["date"]): row for row in analyzer.regime_log}


def _strategy_config(name: str) -> dict:
    filename = "continuous_mes.yaml" if name == "orb7" else "mean_reversion.yaml"
    cfg = load_config(ROOT / "configs" / filename)
    cfg["strategy"]["name"] = "orb_vwap" if name == "orb7" else "mean_reversion"
    cfg["strategy"]["parameters"].update(fixed_stop_points=7,
                                           max_entries_per_day=2)
    cfg["strategy"]["filters"]["use_fixed_point_stop"] = True
    if name == "orb7":
        cfg["strategy"]["parameters"]["risk_reward_multiple"] = 2.5
    else:
        cfg["strategy"]["parameters"]["fixed_stop_r_multiple"] = 2.5
        cfg["strategy"]["filters"]["use_fixed_point_target"] = True
    cfg["execution"].update(commission_per_order=0, commission_per_contract=0,
                            slippage=0, spread=0)
    cfg["risk"].update(initial_balance=25_000, sizing_mode="fixed",
                       fixed_quantity=3, max_risk_per_trade=250,
                       max_daily_loss=250, max_trades_per_day=2,
                       max_consecutive_losses_per_day=1, max_drawdown=None)
    return cfg


def _trades_for_day(trades: pd.DataFrame, day: str) -> pd.DataFrame:
    if trades.empty:
        return trades
    stamps = pd.to_datetime(trades["entry_time"], utc=True).dt.tz_convert(TZ)
    return trades.loc[stamps.dt.strftime("%Y-%m-%d").eq(day)].copy()


def _trade_stats(trades: pd.DataFrame) -> dict:
    if trades.empty:
        return dict(trades=0, wins=0, losses=0, net_pnl=0.0, average_r=None,
                    stop_exits=0, target_exits=0, force_closes=0)
    pnl = trades["net_pnl"].astype(float)
    reasons = trades["exit_reason"].astype(str)
    return dict(trades=len(trades), wins=int((pnl > 0).sum()),
                losses=int((pnl < 0).sum()), net_pnl=float(pnl.sum()),
                average_r=float(trades["r_multiple"].astype(float).mean()),
                stop_exits=int(reasons.str.startswith("stop").sum()),
                target_exits=int(reasons.eq("take_profit").sum()),
                force_closes=int(reasons.eq("strategy_close").sum()))


def _rth_bars(day_data: pd.DataFrame) -> int:
    stamps = day_data["timestamp"]
    return int(stamps.dt.time.between(time(9, 30), time(15, 59)).sum())


def _complete_opening(day_data: pd.DataFrame) -> bool:
    stamps = day_data["timestamp"]
    opening = stamps.loc[stamps.dt.time.between(time(9, 30), time(9, 59))]
    expected = pd.date_range(f"{stamps.iloc[0].date()} 09:30", periods=30,
                             freq="1min", tz=TZ)
    return opening.reset_index(drop=True).equals(pd.Series(expected))


def _complete_session(day_data: pd.DataFrame) -> bool:
    stamps = day_data["timestamp"]
    rth = stamps.loc[stamps.dt.time.between(time(9, 30), time(15, 59))]
    expected = pd.date_range(f"{stamps.iloc[0].date()} 09:30", periods=390,
                             freq="1min", tz=TZ)
    return rth.reset_index(drop=True).equals(pd.Series(expected))


def _record(day: str, day_data: pd.DataFrame, snapshot: dict | None,
            *, source: str, orb_trades: pd.DataFrame | None = None,
            mr_trades: pd.DataFrame | None = None) -> dict:
    complete_opening = _complete_opening(day_data)
    complete_session = _complete_session(day_data)
    status = ("session_complete" if complete_session else
              "opening_ready" if complete_opening else "opening_incomplete")
    if source == "monthly_backfill" and status == "opening_ready":
        status = "historical_incomplete"
    row = dict.fromkeys(LOG_COLUMNS)
    row.update(date=day, source=source, data_status=status,
               rth_bars=_rth_bars(day_data),
               last_bar_et=str(day_data["timestamp"].iloc[-1]))
    if complete_opening and snapshot is not None:
        row.update({key: snapshot.get(key) for key in REGIME_FIELDS})
    if complete_session and orb_trades is not None and mr_trades is not None:
        orb, mr = _trade_stats(orb_trades), _trade_stats(mr_trades)
        row.update({f"orb7_{key}": value for key, value in orb.items()})
        row.update({f"mr7_{key}": value for key, value in mr.items()})
        row["better_after_close"] = (
            "orb7" if orb["net_pnl"] > mr["net_pnl"] else
            "mr7" if mr["net_pnl"] > orb["net_pnl"] else "tie"
        )
    return row


def _save_rows(rows: list[dict]) -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    previous = pd.read_csv(LOG_PATH, dtype={"date": str}) if LOG_PATH.exists() else pd.DataFrame(columns=LOG_COLUMNS)
    fresh = pd.DataFrame(rows, columns=LOG_COLUMNS)
    if fresh.empty:
        return
    combined = pd.concat([previous, fresh], ignore_index=True)
    combined["_priority"] = combined["source"].eq("ninjatrader_export").astype(int)
    combined = (combined.sort_values("_priority", kind="mergesort")
                .drop_duplicates("date", keep="last")
                .drop(columns="_priority")[LOG_COLUMNS]
                .sort_values("date").reset_index(drop=True))
    temp = LOG_PATH.with_suffix(".csv.tmp")
    combined.to_csv(temp, index=False)
    os.replace(temp, LOG_PATH)
    print(f"Saved {len(fresh)} updated day(s); {len(combined)} total rows: {LOG_PATH}")


def _backfill_month(job: tuple[str, list[str]]) -> list[dict]:
    month, paths = job
    data = pd.concat([_load_bars(Path(path)) for path in paths], ignore_index=True)
    if not data["timestamp"].is_monotonic_increasing or data["timestamp"].duplicated().any():
        raise ValueError(f"Unsorted or duplicate timestamps around {month}")
    snapshots = _regime_snapshots(data)
    trade_paths = [ROOT / "output" / "monthly_orb_vwap" / f"MES_{month}_trades.csv",
                   ROOT / "output" / "monthly_mean_reversion" / "stop7_rr2p5_qty3" / f"MES_{month}_trades.csv"]
    if not all(p.exists() for p in trade_paths):
        raise FileNotFoundError(f"Missing ORB7/MR7 saved trades for {month}")
    trades = [pd.read_csv(path) for path in trade_paths]
    target = data.loc[data["timestamp"].dt.strftime("%Y-%m").eq(month)]
    rows = []
    for session_date, day_data in target.groupby(target["timestamp"].dt.date):
        if session_date.weekday() >= 5 or _rth_bars(day_data) == 0:
            continue
        day = session_date.isoformat()
        rows.append(_record(day, day_data, snapshots.get(day), source="monthly_backfill",
                            orb_trades=_trades_for_day(trades[0], day),
                            mr_trades=_trades_for_day(trades[1], day)))
    return rows


def backfill(workers: int) -> None:
    files = _monthly_files()
    jobs = [(str(_month_key(path)), [str(p) for p in files[max(0, i - 2):i + 1]])
            for i, path in enumerate(files)]
    if workers > 1:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            rows = [row for month_rows in pool.map(_backfill_month, jobs) for row in month_rows]
    else:
        rows = [row for job in jobs for row in _backfill_month(job)]
    _save_rows(rows)


def _signature(paths: list[Path]) -> str:
    listing = [(str(path.resolve()), path.stat().st_size, path.stat().st_mtime_ns)
               for path in paths]
    return hashlib.sha256(json.dumps({"files": listing, "settings": DAILY_SETTINGS},
                                     sort_keys=True).encode("utf-8")).hexdigest()


def refresh() -> None:
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    paths = sorted([*EXPORT_DIR.glob("*.txt"), *EXPORT_DIR.glob("*.csv")])
    if not paths:
        print(f"No NinjaTrader exports in {EXPORT_DIR}. Nothing to update.")
        return
    signature = _signature(paths)
    state = json.loads(STATE_PATH.read_text(encoding="utf-8")) if STATE_PATH.exists() else {}
    if state.get("input_signature") == signature and LOG_PATH.exists():
        print("Exports unchanged; daily research log is current.")
        return
    exports = pd.concat([_load_export_bars(path) for path in paths], ignore_index=True)
    exports = exports.sort_values("timestamp", kind="mergesort").drop_duplicates("timestamp", keep="last")
    export_dates = exports["timestamp"].dt.date.drop_duplicates().tolist()
    archive = _monthly_files()
    previous_dates = (set(pd.read_csv(LOG_PATH, usecols=["date"], dtype=str)["date"])
                      if LOG_PATH.exists() else set())
    old_day_hashes = state.get("day_hashes", {})
    day_hashes = dict(old_day_hashes)
    archive_cache: dict[Path, pd.DataFrame] = {}
    rows = []
    for session_date in export_dates:
        if session_date.weekday() >= 5:
            continue
        day = session_date.isoformat()
        exported_day = exports.loc[exports["timestamp"].dt.date.eq(session_date)]
        digest = hashlib.sha256(pd.util.hash_pandas_object(
            exported_day[["timestamp", "open", "high", "low", "close", "volume"]],
            index=False).values.tobytes()).hexdigest()
        day_hashes[day] = digest
        if day in previous_dates and old_day_hashes.get(day) == digest:
            continue
        month = pd.Period(session_date, freq="M")
        history = [p for p in archive if _month_key(p) <= month][-3:]
        for path in history:
            if path not in archive_cache:
                archive_cache[path] = _load_bars(path)
        frames = [archive_cache[path] for path in history] + [exports]
        data = pd.concat(frames, ignore_index=True)
        data = (data.loc[data["timestamp"].dt.date.le(session_date)]
                .sort_values("timestamp", kind="mergesort")
                .drop_duplicates("timestamp", keep="last")
                .reset_index(drop=True))
        day_data = data.loc[data["timestamp"].dt.date.eq(session_date)]
        if day_data.empty or _rth_bars(day_data) == 0:
            continue
        snapshot = _regime_snapshots(data).get(day) if _complete_opening(day_data) else None
        orb_trades = mr_trades = None
        if _complete_session(day_data):
            orb = run_backtest(_strategy_config("orb7"), project_dir=ROOT, data=data).result.trades
            mr = run_backtest(_strategy_config("mr7"), project_dir=ROOT, data=data).result.trades
            orb_trades, mr_trades = _trades_for_day(orb, day), _trades_for_day(mr, day)
        rows.append(_record(day, day_data, snapshot, source="ninjatrader_export",
                            orb_trades=orb_trades, mr_trades=mr_trades))
    _save_rows(rows)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    state_temp = STATE_PATH.with_suffix(".json.tmp")
    state_temp.write_text(json.dumps({"input_signature": signature,
                                      "day_hashes": day_hashes,
                                      "updated_utc": datetime.now().astimezone().isoformat(),
                                      "export_files": [path.name for path in paths]}, indent=2),
                          encoding="utf-8")
    os.replace(state_temp, STATE_PATH)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--backfill", action="store_true")
    mode.add_argument("--refresh", action="store_true")
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    if args.backfill:
        backfill(args.workers)
    else:
        refresh()


if __name__ == "__main__":
    main()
