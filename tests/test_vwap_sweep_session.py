import pandas as pd

from backtester.strategies.Vwap_Sweep import VWAPSweepPullbackStrategy
from backtester.strategy import CLOSE, NONE


def test_globex_bars_after_1800_are_recorded_without_force_flat():
    timestamps = pd.to_datetime([
        "2026-01-05 18:00", "2026-01-05 18:01",
        "2026-01-06 00:01", "2026-01-06 09:29",
    ]).tz_localize("America/New_York")
    data = pd.DataFrame({"timestamp": timestamps,
                         "high": [5001, 5010, 5005, 5004],
                         "low": [4999, 4990, 4970, 4995]})
    strategy = VWAPSweepPullbackStrategy()
    assert [strategy.on_bar(data, i) for i in range(len(data))] == [NONE] * len(data)
    assert strategy._session.globex_high == 5010
    assert strategy._session.globex_low == 4970
    assert strategy._session.date.isoformat() == "2026-01-06"


def test_force_flat_still_applies_in_regular_session():
    data = pd.DataFrame({"timestamp": [pd.Timestamp("2026-01-06 15:50", tz="America/New_York")]})
    assert VWAPSweepPullbackStrategy().on_bar(data, 0) == CLOSE
