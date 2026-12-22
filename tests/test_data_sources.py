import pandas as pd

from backtester.data_sources import load_market_data


def sample():
    return pd.DataFrame({
        "timestamp": pd.date_range("2026-01-02 14:30", periods=3, freq="min"),
        "open": [1, 2, 3], "high": [2, 3, 4], "low": [.5, 1.5, 2.5],
        "close": [1.5, 2.5, 3.5], "volume": [10, 20, 30],
    })


def cfg(path):
    return {"source": "file", "path": str(path), "format": "auto", "timestamp_column": "timestamp",
            "source_timezone": "UTC", "target_timezone": "America/New_York", "interval": None,
            "yfinance": {}}


def test_csv_and_parquet_share_normalized_interface(tmp_path):
    csv, parquet = tmp_path / "bars.csv", tmp_path / "bars.parquet"
    sample().to_csv(csv, index=False)
    sample().to_parquet(parquet, index=False)
    csv_data, _ = load_market_data(cfg(csv))
    parquet_data, _ = load_market_data(cfg(parquet))
    pd.testing.assert_frame_equal(csv_data, parquet_data)


def test_saved_monthly_mes_path_still_loads_after_organizing_input(tmp_path):
    folder = tmp_path / "input" / "mes_monthly"
    folder.mkdir(parents=True)
    (folder / "MES_JAN_26.txt").write_text("20260102 143100;5000;5001;4999;5000;12\n")
    config = cfg("input/MES_JAN_26.txt")
    config["source_bar_interval"] = "1min"
    config["timestamps_are_bar_end"] = True
    bars, source = load_market_data(config, project_dir=tmp_path)
    assert len(bars) == 1
    assert source.endswith("mes_monthly\\MES_JAN_26.txt") or source.endswith("mes_monthly/MES_JAN_26.txt")


def test_csv_with_date_column_and_dmy_timestamps(tmp_path):
    csv_path = tmp_path / "nifty_sample.csv"
    csv_path.write_text(
        "date,open,high,low,close,volume\n"
        "09-01-2015 09:15,8285.45,8295.9,8285.45,8292.1,0\n"
        "15-05-2026 10:37,23817.45,23822.1,23813.85,23815.55,0\n",
        encoding="utf-8",
    )
    config = {
        "source": "file",
        "path": str(csv_path),
        "format": "auto",
        "timestamp_column": "timestamp",
        "source_timezone": "Asia/Kolkata",
        "target_timezone": "Asia/Kolkata",
        "interval": None,
        "yfinance": {},
    }
    bars, _ = load_market_data(config)
    assert len(bars) == 2
    assert bars["timestamp"].iloc[0].strftime("%Y-%m-%d %H:%M") == "2015-01-09 09:15"
    assert bars["timestamp"].iloc[1].strftime("%Y-%m-%d %H:%M") == "2026-05-15 10:37"
    assert str(bars["timestamp"].dt.tz) == "Asia/Kolkata"
