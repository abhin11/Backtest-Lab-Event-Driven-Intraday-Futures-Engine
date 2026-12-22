from __future__ import annotations

from dataclasses import dataclass
from datetime import time
from pathlib import Path
import re

import pandas as pd

from .data import load_semicolon_ohlcv, validate_ohlcv


CONTRACT_PATTERN = re.compile(r"(?P<month>03|06|09|12)-(?P<year>\d{2})")


@dataclass(frozen=True)
class ContinuousDataReport:
    files: int
    rows_before_stitching: int
    rows_after_stitching: int
    start: pd.Timestamp
    end: pd.Timestamp
    rollover_count: int
    incomplete_sessions_excluded: int
    weekend_rth_rows_excluded: int
    largest_gap: pd.Timedelta


def _contract_sort_key(path: Path) -> tuple[int, int]:
    match = CONTRACT_PATTERN.search(path.stem)
    if not match:
        raise ValueError(
            f"Cannot identify contract month/year from '{path.name}'. "
            "Expected a name such as MES 03-26.Last.txt."
        )
    return 2000 + int(match.group("year")), int(match.group("month"))


def _back_adjust(contracts: list[pd.DataFrame]) -> list[pd.DataFrame]:
    """Additively back-adjust older contracts while preserving the latest prices."""
    adjustments = [0.0] * len(contracts)
    cumulative = 0.0
    for index in range(len(contracts) - 2, -1, -1):
        current = contracts[index].set_index("timestamp")
        following = contracts[index + 1].set_index("timestamp")
        common = current.index.intersection(following.index)
        if common.empty:
            raise ValueError(
                f"No overlapping timestamps between {contracts[index]['contract'].iat[0]} "
                f"and {contracts[index + 1]['contract'].iat[0]}; a safe roll adjustment cannot be calculated."
            )
        reference = common.max()
        roll_difference = float(following.at[reference, "close"] - current.at[reference, "close"])
        cumulative += roll_difference
        adjustments[index] = cumulative

    adjusted: list[pd.DataFrame] = []
    for frame, amount in zip(contracts, adjustments):
        copy = frame.copy()
        if amount:
            copy[["open", "high", "low", "close"]] = copy[["open", "high", "low", "close"]] + amount
        adjusted.append(copy)
    return adjusted


def load_continuous_contract_folder(
    folder: str | Path,
    *,
    pattern: str = "MES *.Last.txt",
    source_timezone: str = "UTC",
    target_timezone: str = "America/New_York",
    timestamps_are_bar_end: bool = True,
    source_bar_interval: str = "1min",
    back_adjust: bool = True,
    exclude_incomplete_rth_sessions: bool = True,
    expected_rth_bars: int = 390,
) -> tuple[pd.DataFrame, ContinuousDataReport]:
    """Load quarterly futures files as one causal front-month series.

    Each outgoing contract remains active through its final timestamp. Overlap
    rows from the next contract are discarded until that point. Older prices
    are optionally adjusted by the close difference observed in the overlap,
    preserving intraday point changes while preventing indicator jumps.
    """
    folder = Path(folder)
    if not folder.is_dir():
        raise FileNotFoundError(f"Contract folder not found: {folder}")
    files = sorted(folder.glob(pattern), key=_contract_sort_key)
    if len(files) < 2:
        raise ValueError(f"Continuous data requires at least two matching contract files in {folder}")

    contracts: list[pd.DataFrame] = []
    rows_before = 0
    for path in files:
        frame = load_semicolon_ohlcv(
            path,
            source_timezone=source_timezone,
            timezone=target_timezone,
            interval=None,
            timestamps_are_bar_end=timestamps_are_bar_end,
            source_bar_interval=source_bar_interval,
        )
        frame["contract"] = path.stem.replace(".Last", "")
        rows_before += len(frame)
        contracts.append(frame)

    price_frames = _back_adjust(contracts) if back_adjust else [frame.copy() for frame in contracts]
    stitched: list[pd.DataFrame] = []
    previous_end: pd.Timestamp | None = None
    for frame in price_frames:
        selected = frame if previous_end is None else frame[frame["timestamp"] > previous_end]
        if selected.empty:
            raise ValueError(f"Contract {frame['contract'].iat[0]} has no rows after the previous contract ends")
        stitched.append(selected)
        previous_end = frame["timestamp"].max()

    combined = pd.concat(stitched, ignore_index=True).sort_values("timestamp", kind="mergesort")
    if combined["timestamp"].duplicated().any():
        raise ValueError("Continuous stitching produced duplicate timestamps")

    timestamps = combined["timestamp"]
    in_rth_clock = timestamps.dt.time.between(time(9, 30), time(15, 59))
    weekend_rth = in_rth_clock & (timestamps.dt.day_of_week >= 5)
    weekend_rows = int(weekend_rth.sum())
    combined = combined.loc[~weekend_rth].copy()

    excluded_sessions = 0
    if exclude_incomplete_rth_sessions:
        timestamps = combined["timestamp"]
        in_rth = timestamps.dt.time.between(time(9, 30), time(15, 59)) & (timestamps.dt.day_of_week < 5)
        dates = timestamps.dt.date
        counts = combined.loc[in_rth].groupby(dates[in_rth]).size()
        incomplete = set(counts[counts != expected_rth_bars].index)
        excluded_sessions = len(incomplete)
        remove = in_rth & dates.isin(incomplete)
        combined = combined.loc[~remove].copy()

    combined = combined.reset_index(drop=True)
    gaps = combined["timestamp"].diff().dropna()
    report = ContinuousDataReport(
        files=len(files),
        rows_before_stitching=rows_before,
        rows_after_stitching=len(combined),
        start=combined["timestamp"].iat[0],
        end=combined["timestamp"].iat[-1],
        rollover_count=len(files) - 1,
        incomplete_sessions_excluded=excluded_sessions,
        weekend_rth_rows_excluded=weekend_rows,
        largest_gap=gaps.max() if not gaps.empty else pd.Timedelta(0),
    )
    return validate_ohlcv(combined), report
