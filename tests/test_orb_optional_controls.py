import pandas as pd
import pytest

from backtester.engine import BacktestConfig, Backtester
from backtester.strategy import BUY, NONE, OrderIntent, Strategy
from backtester.strategy_catalog import get_strategy_spec
import pandas as pd


class OneEntry(Strategy):
    def __init__(self, controls):
        self.controls = controls

    def on_start(self, data):
        self._trailing_atr = pd.Series(5.0, index=data.timestamp)

    @staticmethod
    def _value(series, ts):
        return float(series.loc[ts])

    def on_bar(self, data, i):
        return (OrderIntent(BUY, stop_loss=90, take_profit=140, quantity=2,
                            metadata={"orb_exit_controls": self.controls}) if i == 0 else NONE)


def candles(highs, lows, opens=None):
    opens = opens or [100] * len(highs)
    return pd.DataFrame({"timestamp": pd.date_range("2026-01-02 10:00", periods=len(highs), freq="min"),
                         "open": opens, "high": highs, "low": lows,
                         "close": opens, "volume": [10] * len(highs)})


def controls(**overrides):
    return {"use_breakeven": False, "breakeven_trigger_mode": "target_fraction",
            "breakeven_trigger_value": 0.5, "use_speed_exit": False,
            "speed_milestone_mode": "points", "speed_milestone_value": 15,
            "speed_window_minutes": 1, "slow_exit_fraction": 0.5,
            "use_trailing_stop": False, "trailing_activation_r": 2,
            "trailing_atr_multiple": 2, "runner_exit_mode": "target_or_trail",
            "tick_size": 0.25, **overrides}


def test_breakeven_activates_on_following_bar_and_preserves_original_r():
    data = candles([100, 121, 105], [100, 99, 99])
    result = Backtester(config=BacktestConfig(fixed_quantity=2, integer_quantity=True)).run(
        OneEntry(controls(use_breakeven=True)), data)
    trade = result.trades.iloc[0]
    assert trade.stop_loss == 90
    assert trade.exit_price == 100
    assert trade.r_multiple == 0
    assert trade.breakeven_activated


def test_slow_partial_counts_as_one_trade_and_aggregates_pnl():
    data = candles([100, 105, 115, 145], [100, 99, 99, 99], [100, 100, 100, 116])
    result = Backtester(config=BacktestConfig(fixed_quantity=2, integer_quantity=True,
                                               contract_multiplier=5)).run(
        OneEntry(controls(use_speed_exit=True)), data)
    assert len(result.trades) == 1
    trade = result.trades.iloc[0]
    assert trade.partial_exit_count == 1
    assert trade.quantity == 2
    assert trade.net_pnl == pytest.approx((16 + 40) * 5)
    assert trade.r_multiple == pytest.approx(280 / 100)
    assert trade.speed_class == "slow"


def test_optional_settings_are_independent_and_default_off():
    spec = get_strategy_spec("orb_vwap")
    base = spec.build_strategy()
    altered = spec.build_strategy(params={"signal_timeframe_minutes": 5},
                                  filters={"use_speed_exit": True})
    assert (base.use_breakeven, base.use_speed_exit, base.use_trailing_stop) == (False, False, False)
    assert altered.use_speed_exit and not altered.use_breakeven and not altered.use_trailing_stop
    assert altered.signal_timeframe_minutes == 5


def test_trailing_stop_tightens_only_after_completed_activation_bar():
    data = candles([100, 121, 118], [100, 99, 110], [100, 100, 116])
    result = Backtester(config=BacktestConfig(fixed_quantity=2, integer_quantity=True)).run(
        OneEntry(controls(use_trailing_stop=True)), data)
    trade = result.trades.iloc[0]
    assert trade.trailing_activated
    assert trade.stop_loss == 90
    assert trade.exit_price == 111  # 121 high minus two times the 5-point ATR
    assert trade.r_multiple == pytest.approx(1.1)


def test_partial_trade_charges_each_exit_and_keeps_one_trade_count():
    data = candles([100, 105, 115, 145], [100, 99, 99, 99], [100, 100, 100, 116])
    result = Backtester(config=BacktestConfig(fixed_quantity=2, integer_quantity=True,
                                               contract_multiplier=5, commission=1,
                                               commission_per_contract=0.62)).run(
        OneEntry(controls(use_speed_exit=True)), data)
    trade = result.trades.iloc[0]
    assert result.metrics["number_of_trades"] == 1
    assert trade.fees == pytest.approx(5.48)
    assert trade.net_pnl == pytest.approx(274.52)


def test_orb_vwap_handles_zero_volume_without_natype_crash():
    ts = pd.date_range("2026-01-02 09:15", periods=45, freq="1min", tz="Asia/Kolkata")
    data = pd.DataFrame({
        "timestamp": ts,
        "open": [100.0] * 15 + [102.0] * 30,
        "high": [101.0] * 15 + [103.0] * 30,
        "low": [99.0] * 15 + [100.5] * 30,
        "close": [100.5] * 15 + [102.5] * 30,
        "volume": [0] * 45,
    })
    spec = get_strategy_spec("orb_vwap")
    strat = spec.build_strategy(
        params={"session_start": "09:15", "session_end": "15:30", "entry_cutoff": "15:00",
                "force_flat_time": "15:20", "opening_range_minutes": 15, "tick_size": 0.05},
        filters={"use_vwap_filter": False, "use_ema_filter": False, "use_adaptive_or_filter": False},
    )
    result = Backtester(config=BacktestConfig(fixed_quantity=1, integer_quantity=True)).run(strat, data)
    assert result.metrics["number_of_trades"] >= 0
