import pandas as pd

from backtester.engine import BacktestConfig, Backtester
from backtester.strategy import BUY, NONE, OrderIntent, Strategy


class SameBarStrategy(Strategy):
    def on_bar(self, data, i):
        return OrderIntent(BUY, stop_loss=99, take_profit=101, quantity=1) if i == 0 else NONE


def test_configurable_same_bar_target_priority():
    data = pd.DataFrame({"timestamp": pd.date_range("2026-01-01", periods=3, freq="min", tz="UTC"),
                         "open": [100, 100, 100], "high": [100, 102, 100], "low": [100, 98, 100],
                         "close": [100, 100, 100], "volume": [1, 1, 1]})
    result = Backtester(config=BacktestConfig(fixed_quantity=1, conservative_intrabar=False)).run(SameBarStrategy(), data)
    assert result.trades.iloc[0].exit_price == 101
    assert result.trades.iloc[0].exit_reason == "stop_and_target_same_bar_target_first"
