import pandas as pd

from backtester.results import BacktestResult


def test_chart_trace_count_stays_bounded_and_old_trades_remain_inspectable():
    timestamps = pd.date_range("2026-01-05 09:30", periods=1000, freq="min")
    prices = pd.DataFrame({
        "timestamp": timestamps,
        "open": 5000.0,
        "high": 5001.0,
        "low": 4999.0,
        "close": 5000.0,
    })
    trades = pd.DataFrame([
        {
            "entry_time": timestamps[20 + i * 30],
            "exit_time": timestamps[25 + i * 30],
            "direction": "LONG" if i % 2 == 0 else "SHORT",
            "entry_price": 5000.0,
            "exit_price": 5000.5 if i % 2 == 0 else 4999.5,
            "quantity": 2,
            "stop_loss": 4993.0 if i % 2 == 0 else 5007.0,
            "take_profit": 5017.5 if i % 2 == 0 else 4982.5,
            "net_pnl": 5.0 if i % 2 == 0 else -5.0,
            "exit_reason": "take_profit" if i % 2 == 0 else "stop_loss",
            "r_multiple": 1.0 if i % 2 == 0 else -1.0,
        }
        for i in range(30)
    ])
    result = BacktestResult({}, trades, None, None, prices)

    recent = result.plot_interactive(max_bars=200)
    assert len(recent.data) <= 6
    assert len(recent.data[0].x) == 200
    assert len(recent.layout.shapes) == 2
    assert len(recent.layout.updatemenus[0].buttons) == 5

    first_trade = result.plot_interactive(max_bars=200, focus_trade_number=1)
    assert first_trade.data[0].x[0] == timestamps[0]
    assert len(first_trade.layout.shapes) == 2
    assert first_trade.layout.shapes[0].y0 == 4993.0
    assert first_trade.layout.updatemenus[0].buttons[1].label.startswith("#01 LONG")

    bare = result.plot_interactive(show_trades=False, max_bars=200)
    assert len(bare.data) == 1
    assert not bare.layout.shapes
