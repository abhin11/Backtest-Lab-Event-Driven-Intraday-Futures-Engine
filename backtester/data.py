from __future__ import annotations

from pathlib import Path
import pandas as pd
import numpy as np

REQUIRED_COLUMNS = ["timestamp", "open", "high", "low", "close", "volume"]
YFINANCE_COLUMNS = {
    "open": "open",
    "high": "high",
    "low": "low",
    "close": "close",
    "volume": "volume",
}


def _apply_timezone(ts: pd.Series, timezone: str | None) -> pd.Series:
    if timezone is None:
        return ts
    if getattr(ts.dt, "tz", None) is None:
        return ts.dt.tz_localize(timezone)
    return ts.dt.tz_convert(timezone)


def validate_ohlcv(data: pd.DataFrame) -> pd.DataFrame:
    """Validate OHLCV data without changing prices or timestamps."""
    if not isinstance(data, pd.DataFrame):
        raise TypeError("data must be a pandas DataFrame")

    missing = [c for c in REQUIRED_COLUMNS if c not in data.columns]
    if missing:
        raise ValueError(f"Missing required columns: {missing}")

    df = data[REQUIRED_COLUMNS].copy()

    if df.empty:
        raise ValueError("OHLCV data is empty")

    ts = pd.to_datetime(df["timestamp"], errors="coerce")
    df["timestamp"] = ts
    if ts.isna().any():
        raise ValueError("timestamp contains invalid values")

    if ts.duplicated().any():
        dupes = ts[ts.duplicated()].tolist()
        raise ValueError(f"Duplicate timestamps found: {dupes[:5]}")

    if not ts.is_monotonic_increasing:
        raise ValueError("Data must be sorted chronologically by timestamp")

    numeric = ["open", "high", "low", "close", "volume"]
    for col in numeric:
        df[col] = pd.to_numeric(df[col], errors="coerce")
        if df[col].isna().any():
            raise ValueError(f"{col} contains non-numeric or missing values")

    if not np.isfinite(df[numeric].to_numpy(dtype=float)).all():
        raise ValueError("OHLCV contains NaN or infinite numeric values")

    if (df[["open", "high", "low", "close"]] <= 0).any().any():
        raise ValueError("OHLC prices must be positive")

    if (df["volume"] < 0).any():
        raise ValueError("volume cannot be negative")

    bad = (
        (df["high"] < df[["open", "close", "low"]].max(axis=1)) |
        (df["low"] > df[["open", "close", "high"]].min(axis=1))
    )
    if bad.any():
        raise ValueError("Invalid OHLC relationship found")

    return df


def load_data(path: str | Path, timezone: str | None = None) -> pd.DataFrame:
    """
    Load and validate CSV OHLCV data.

    If timestamps are timezone-naive, `timezone` may be supplied to localize them.
    If timestamps already contain a timezone, `timezone` converts them to that zone.
    The returned data is sorted chronologically. Duplicate timestamps are rejected.
    """
    df = pd.read_csv(path)
    if "timestamp" not in df.columns:
        raise ValueError("CSV must contain a timestamp column")

    ts = pd.to_datetime(df["timestamp"], errors="coerce")
    df["timestamp"] = ts
    if ts.isna().any():
        raise ValueError("CSV contains invalid timestamps")

    ts = _apply_timezone(ts, timezone)

    df["timestamp"] = ts

    # Sorting is explicit and deterministic; no price values are altered.
    df = df.sort_values("timestamp", kind="mergesort").reset_index(drop=True)
    return validate_ohlcv(df)


def load_semicolon_ohlcv(
    path: str | Path,
    *,
    source_timezone: str = "UTC",
    timezone: str | None = None,
    interval: str | None = None,
    timestamps_are_bar_end: bool = False,
    source_bar_interval: str = "1min",
) -> pd.DataFrame:
    """Load headerless `timestamp;open;high;low;close;volume` market data."""
    columns = ["timestamp", "open", "high", "low", "close", "volume"]
    df = pd.read_csv(path, sep=";", header=None, names=columns)

    timestamps = pd.to_datetime(
        df["timestamp"],
        format="%Y%m%d %H%M%S",
        errors="coerce",
    )
    if timestamps.isna().any():
        raise ValueError("Text data contains invalid timestamps")

    timestamps = timestamps.dt.tz_localize(source_timezone)
    if timezone is not None:
        timestamps = timestamps.dt.tz_convert(timezone)
    if timestamps_are_bar_end:
        # Convert closing timestamps to interval-start timestamps before
        # left-closed resampling. For example, a 09:31 one-minute bar belongs
        # to the true 09:30-09:35 five-minute bucket.
        timestamps = timestamps - pd.to_timedelta(source_bar_interval)
    df["timestamp"] = timestamps
    df = (
        df.sort_values("timestamp", kind="mergesort")
        .drop_duplicates("timestamp", keep="last")
        .reset_index(drop=True)
    )
    df = validate_ohlcv(df)

    if interval is None:
        return df

    pandas_interval = interval
    normalized_interval = interval.strip().lower()
    if normalized_interval.endswith("m") and normalized_interval[:-1].isdigit():
        pandas_interval = f"{normalized_interval[:-1]}min"

    resampled = (
        df.set_index("timestamp")
        .resample(pandas_interval, label="left", closed="left")
        .agg({
            "open": "first",
            "high": "max",
            "low": "min",
            "close": "last",
            "volume": "sum",
        })
        .dropna()
        .reset_index()
    )
    return validate_ohlcv(resampled)


def _normalize_yfinance_columns(data: pd.DataFrame) -> pd.DataFrame:
    if isinstance(data.columns, pd.MultiIndex):
        selected = {}
        for column in data.columns:
            labels = [str(label).strip().lower() for label in column]
            for label in labels:
                if label in YFINANCE_COLUMNS and YFINANCE_COLUMNS[label] not in selected:
                    selected[YFINANCE_COLUMNS[label]] = data[column]
                    break
        return pd.DataFrame(selected, index=data.index)

    rename = {
        column: YFINANCE_COLUMNS[str(column).strip().lower()]
        for column in data.columns
        if str(column).strip().lower() in YFINANCE_COLUMNS
    }
    return data.rename(columns=rename)


def load_yfinance_data(
    ticker: str,
    *,
    period: str = "1y",
    interval: str = "1d",
    start=None,
    end=None,
    timezone: str | None = None,
    auto_adjust: bool = True,
    prepost: bool = False,
    repair: bool = False,
    timeout: float | None = 10,
    downloader=None,
) -> pd.DataFrame:
    """
    Fetch OHLCV data from Yahoo Finance through yfinance and validate it.

    By default, `end` is left unset, so yfinance fetches data through its latest
    available bar at request time. Use either `period` or `start`/`end`.
    """
    if not ticker or not str(ticker).strip():
        raise ValueError("ticker is required")

    if downloader is None:
        try:
            import yfinance as yf
        except ImportError as exc:
            raise ImportError(
                "yfinance is required. Install it with: pip install yfinance"
            ) from exc
        downloader = yf.download

    download_kwargs = {
        "tickers": str(ticker).strip().upper(),
        "interval": interval,
        "auto_adjust": auto_adjust,
        "prepost": prepost,
        "repair": repair,
        "progress": False,
        "threads": False,
        "timeout": timeout,
        "multi_level_index": False,
    }
    if start is not None or end is not None:
        download_kwargs["start"] = start
        download_kwargs["end"] = end
    else:
        download_kwargs["period"] = period

    raw = downloader(**download_kwargs)
    if raw is None or raw.empty:
        raise ValueError(f"No yfinance data returned for {ticker}")

    normalized = _normalize_yfinance_columns(raw)
    missing = [c for c in ["open", "high", "low", "close", "volume"] if c not in normalized.columns]
    if missing:
        raise ValueError(f"yfinance data is missing required columns: {missing}")

    df = normalized[["open", "high", "low", "close", "volume"]].copy()
    df.insert(0, "timestamp", pd.to_datetime(raw.index, errors="coerce"))
    df["timestamp"] = _apply_timezone(df["timestamp"], timezone)
    df = df.sort_values("timestamp", kind="mergesort").reset_index(drop=True)
    return validate_ohlcv(df)
