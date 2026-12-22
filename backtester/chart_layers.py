"""Read-only chart snapshots assembled after a run from its existing data."""

from __future__ import annotations

from datetime import time

import pandas as pd


INDICATOR_COLUMNS = ("vwap", "ema", "upper_band", "lower_band", "range_high", "range_low")


def build_chart_layers(data: pd.DataFrame, strategy, config: dict) -> pd.DataFrame:
    """Export available strategy indicators; never feed chart data into signals."""
    timestamps = data["timestamp"].reset_index(drop=True)
    layers = pd.DataFrame({"timestamp": timestamps})
    index = pd.Index(timestamps)
    sources = {"vwap": getattr(strategy, "_vwap", None),
               "ema": getattr(strategy, "_ema", None)}
    completed_ema = getattr(strategy, "_ema5m", None)
    if sources["ema"] is None and isinstance(completed_ema, pd.Series):
        # A completed five-minute EMA becomes visible at that bar's final minute.
        sources["ema"] = completed_ema.reindex(index, method="ffill")
    existing = getattr(strategy, "_indicators", None)
    if isinstance(existing, pd.DataFrame):
        for column in INDICATOR_COLUMNS:
            if column in existing:
                sources[column] = existing[column]
    for column, series in sources.items():
        if isinstance(series, pd.Series):
            layers[column] = pd.to_numeric(series.reindex(index), errors="coerce").to_numpy(dtype=float)

    # Opening-range levels are display-only and are derived from the exact
    # saved bars. Strategies without an opening_range_minutes parameter have
    # no OR layer. A partial range is never drawn as a completed one.
    params = config["strategy"]["parameters"]
    minutes = params.get("opening_range_minutes")
    if minutes is not None:
        start = time.fromisoformat(str(params.get("session_start", "09:30")))
        dates = timestamps.dt.date
        starts = pd.to_datetime(dates.astype(str) + " " + start.isoformat())
        if timestamps.dt.tz is not None:
            starts = starts.dt.tz_localize(timestamps.dt.tz)
        ends = starts + pd.Timedelta(minutes=int(minutes))
        within = (timestamps >= starts) & (timestamps < ends)
        opening = data.loc[within.to_numpy()].copy()
        if not opening.empty:
            opening["session_date"] = opening["timestamp"].dt.date
            levels = opening.groupby("session_date").agg(
                or_high=("high", "max"), or_low=("low", "min"),
                bars=("timestamp", "size"))
            complete = dates.map(levels["bars"]).fillna(0) >= int(minutes)
            visible = complete & (timestamps >= ends)
            for column in ("or_high", "or_low"):
                layers[column] = pd.to_numeric(dates.map(levels[column]).where(visible), errors="coerce")
    return layers
