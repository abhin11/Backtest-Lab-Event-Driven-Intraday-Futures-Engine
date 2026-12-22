import pandas as pd
import pytest

from backtester.data import load_semicolon_ohlcv
from backtester.strategies.mean_reversion import ChoppyMarketMeanReversionStrategy


def test_end_stamped_minutes_resample_into_true_five_minute_bucket(tmp_path):
    source = tmp_path / "bars.txt"
    source.write_text(
        "20260102 093100;100;101;99;100.5;1\n"
        "20260102 093200;100.5;102;100;101;2\n"
        "20260102 093300;101;103;100.5;102;3\n"
        "20260102 093400;102;104;101;103;4\n"
        "20260102 093500;103;105;102;104;5\n",
        encoding="utf-8",
    )

    result = load_semicolon_ohlcv(
        source,
        source_timezone="UTC",
        timezone="UTC",
        interval="5min",
        timestamps_are_bar_end=True,
        source_bar_interval="1min",
    )

    assert len(result) == 1
    assert result.iloc[0].timestamp == pd.Timestamp("2026-01-02 09:30:00", tz="UTC")
    assert result.iloc[0].open == 100
    assert result.iloc[0].high == 105
    assert result.iloc[0].low == 99
    assert result.iloc[0].close == 104
    assert result.iloc[0].volume == 15


def test_choppiness_period_must_be_at_least_two():
    with pytest.raises(ValueError, match="at least 2"):
        ChoppyMarketMeanReversionStrategy(choppiness_period=1)
