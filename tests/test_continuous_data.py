from pathlib import Path

import pandas as pd

from backtester.continuous_data import load_continuous_contract_folder


def _write_contract(path: Path, dates: list[str], base: float, partial_last=False):
    rows = []
    for position, date in enumerate(dates):
        periods = 30 if partial_last and position == len(dates) - 1 else 390
        timestamps = pd.date_range(f"{date} 09:30", periods=periods, freq="min")
        for offset, timestamp in enumerate(timestamps):
            price = base + offset * 0.25
            rows.append([timestamp.strftime("%Y%m%d %H%M%S"), price, price + 0.25, price - 0.25, price, 10])
    pd.DataFrame(rows).to_csv(path, sep=";", header=False, index=False)


def test_continuous_contract_stitching_adjusts_roll_and_excludes_partial_session(tmp_path):
    _write_contract(tmp_path / "MES 03-26.Last.txt", ["2026-01-05", "2026-01-06"], 100.0)
    _write_contract(tmp_path / "MES 06-26.Last.txt", ["2026-01-06", "2026-01-07", "2026-01-08"], 110.0, partial_last=True)

    data, report = load_continuous_contract_folder(
        tmp_path,
        source_timezone="UTC",
        target_timezone="UTC",
        timestamps_are_bar_end=False,
    )

    assert not data["timestamp"].duplicated().any()
    assert set(data["timestamp"].dt.date) == {
        pd.Timestamp("2026-01-05").date(),
        pd.Timestamp("2026-01-06").date(),
        pd.Timestamp("2026-01-07").date(),
    }
    assert report.rollover_count == 1
    assert report.incomplete_sessions_excluded == 1
    assert report.rows_after_stitching == 3 * 390
    assert data.loc[data["timestamp"].dt.date == pd.Timestamp("2026-01-05").date(), "open"].iat[0] == 110.0
