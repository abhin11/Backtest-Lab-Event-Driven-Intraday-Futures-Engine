from __future__ import annotations

from io import BytesIO
from pathlib import Path
import re
from typing import Any

import pandas as pd

from .data import load_semicolon_ohlcv, load_yfinance_data, validate_ohlcv
from .continuous_data import load_continuous_contract_folder


def resolve_local_data_path(value: str | Path, project_dir: str | Path) -> Path:
    """Keep old saved monthly MES paths usable after input organization."""
    root = Path(project_dir).resolve()
    path = Path(value)
    if not path.is_absolute():
        path = root / path
    if path.exists():
        return path
    if (path.parent.resolve() == (root / "input").resolve()
            and re.fullmatch(r"MES_[A-Z]{3}_\d{2}\.txt", path.name)):
        moved = root / "input" / "mes_monthly" / path.name
        if moved.is_file():
            return moved
    return path


def _interval(value: str | None) -> str | None:
    if not value:
        return None
    value = value.strip().lower()
    return f"{value[:-1]}min" if value.endswith("m") and value[:-1].isdigit() else value


TIMESTAMP_ALIASES = ("timestamp", "datetime", "date_time", "date", "time")


def _parse_timestamps(series: pd.Series) -> pd.Series:
    if pd.api.types.is_datetime64_any_dtype(series):
        return series

    text = series.astype("string").str.strip()
    sample = text.dropna().head(50)
    if not sample.empty:
        # Detect non-ISO DD-MM-YYYY / MM-DD-YYYY (or slash) timestamps explicitly
        # before falling back to generic parsing, which otherwise treats DD-MM-YYYY as invalid.
        dmy_pattern = sample.str.match(r"^\d{2}([-/])\d{2}\1\d{4}(?:\s+\d{2}:\d{2}(?::\d{2})?)?$")
        if bool(dmy_pattern.all()):
            sep = "-" if "-" in str(sample.iloc[0]) else "/"
            has_seconds = bool(sample.str.contains(r":\d{2}:\d{2}$", regex=True).any())
            time_fmt = " %H:%M:%S" if has_seconds else (" %H:%M" if bool(sample.str.contains(r"\d{2}:\d{2}$", regex=True).any()) else "")
            dmy_fmt = f"%d{sep}%m{sep}%Y{time_fmt}"
            mdy_fmt = f"%m{sep}%d{sep}%Y{time_fmt}"

            first_num = pd.to_numeric(text.str.slice(0, 2), errors="coerce")
            second_num = pd.to_numeric(text.str.slice(3, 5), errors="coerce")
            if bool((first_num > 12).any()) and not bool((second_num > 12).any()):
                return pd.to_datetime(text, format=dmy_fmt, errors="coerce")
            if bool((second_num > 12).any()) and not bool((first_num > 12).any()):
                return pd.to_datetime(text, format=mdy_fmt, errors="coerce")

            parsed_dmy = pd.to_datetime(text, format=dmy_fmt, errors="coerce")
            if not parsed_dmy.isna().any():
                return parsed_dmy
            parsed_mdy = pd.to_datetime(text, format=mdy_fmt, errors="coerce")
            if not parsed_mdy.isna().any():
                return parsed_mdy

    return pd.to_datetime(series, errors="coerce")


def _normalise_frame(df: pd.DataFrame, cfg: dict[str, Any]) -> pd.DataFrame:
    timestamp = cfg.get("timestamp_column", "timestamp")
    df = df.rename(columns={c: str(c).strip().lower() for c in df.columns})
    timestamp = timestamp.strip().lower()
    if timestamp != "timestamp" and timestamp in df.columns:
        df = df.rename(columns={timestamp: "timestamp"})
    if "timestamp" not in df.columns:
        alias = next((col for col in TIMESTAMP_ALIASES if col in df.columns), None)
        if alias is not None:
            df = df.rename(columns={alias: "timestamp"})
        elif df.index.name:
            df = df.reset_index().rename(columns={df.index.name: "timestamp"})
        else:
            raise ValueError("Data must include a timestamp column")
    ts = _parse_timestamps(df["timestamp"])
    if ts.isna().any():
        raise ValueError("Data contains invalid timestamps")
    source_tz, target_tz = cfg.get("source_timezone"), cfg.get("target_timezone")
    if getattr(ts.dt, "tz", None) is None and source_tz:
        ts = ts.dt.tz_localize(source_tz)
    if target_tz:
        ts = ts.dt.tz_convert(target_tz) if getattr(ts.dt, "tz", None) else ts.dt.tz_localize(target_tz)
    if cfg.get("timestamps_are_bar_end", False):
        ts = ts - pd.to_timedelta(cfg.get("source_bar_interval", "1min"))
    df["timestamp"] = ts
    df = df.sort_values("timestamp", kind="mergesort").drop_duplicates("timestamp", keep="last")
    df = validate_ohlcv(df.reset_index(drop=True))
    interval = _interval(cfg.get("interval"))
    if interval:
        df = (df.set_index("timestamp").resample(interval, label="left", closed="left")
              .agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"})
              .dropna().reset_index())
    return validate_ohlcv(df)


def load_market_data(cfg: dict[str, Any], *, project_dir: str | Path = ".",
                     upload: bytes | None = None, upload_name: str | None = None) -> tuple[pd.DataFrame, str]:
    source = cfg["source"]
    if source == "folder":
        folder = Path(cfg.get("folder", "input"))
        if not folder.is_absolute():
            folder = Path(project_dir) / folder
        data, report = load_continuous_contract_folder(
            folder,
            pattern=cfg.get("pattern", "MES *.Last.txt"),
            source_timezone=cfg.get("source_timezone", "UTC"),
            target_timezone=cfg.get("target_timezone", "America/New_York"),
            timestamps_are_bar_end=bool(cfg.get("timestamps_are_bar_end", False)),
            source_bar_interval=cfg.get("source_bar_interval", "1min"),
            back_adjust=bool(cfg.get("back_adjust", True)),
            exclude_incomplete_rth_sessions=bool(cfg.get("exclude_incomplete_rth_sessions", True)),
            expected_rth_bars=int(cfg.get("expected_rth_bars", 390)),
        )
        return data, (
            f"continuous-folder:{folder} ({report.files} contracts, "
            f"{report.incomplete_sessions_excluded} incomplete sessions excluded)"
        )
    if source == "yfinance":
        y = cfg["yfinance"]
        data = load_yfinance_data(y["ticker"], period=y.get("period", "60d"),
                                  interval=y.get("interval", "5m"), timezone=cfg.get("target_timezone"),
                                  prepost=bool(y.get("prepost", False)))
        return data, f"yfinance:{y['ticker']}"

    if source == "upload":
        if upload is None:
            raise ValueError("No uploaded data was supplied")
        stream, name = BytesIO(upload), upload_name or "upload.csv"
    else:
        path = resolve_local_data_path(cfg["path"], project_dir)
        if not path.exists():
            raise FileNotFoundError(f"Input data not found: {path}")
        if path.suffix.lower() == ".txt":
            return load_semicolon_ohlcv(path, source_timezone=cfg.get("source_timezone", "UTC"),
                                        timezone=cfg.get("target_timezone"), interval=cfg.get("interval"),
                                        timestamps_are_bar_end=bool(cfg.get("timestamps_are_bar_end", False)),
                                        source_bar_interval=cfg.get("source_bar_interval", "1min")), str(path)
        stream, name = path, path.name

    suffix = Path(name).suffix.lower()
    if suffix in {".parquet", ".pq"}:
        frame = pd.read_parquet(stream)
    elif suffix == ".txt":
        frame = pd.read_csv(stream, sep=";", header=None,
                            names=["timestamp", "open", "high", "low", "close", "volume"])
        frame["timestamp"] = pd.to_datetime(frame["timestamp"], format="%Y%m%d %H%M%S", errors="coerce")
    else:
        frame = pd.read_csv(stream)
    return _normalise_frame(frame, cfg), name
