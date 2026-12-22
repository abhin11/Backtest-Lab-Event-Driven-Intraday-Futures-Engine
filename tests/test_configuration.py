from backtester.configuration import normalize_config
from backtester.runner import build_engine_config
from backtester.strategy_catalog import get_strategy_spec


def test_yaml_strategy_switch_and_filter_defaults():
    config = normalize_config({"strategy": {"name": "orb_retest"}})
    assert config["strategy"]["name"] == "orb_retest"
    assert config["strategy"]["filters"]["use_retest_filter"] is True


def test_one_filter_toggle_does_not_change_other_attributes():
    spec = get_strategy_spec("orb_vwap")
    baseline = spec.build_strategy()
    changed = spec.build_strategy(filters={"use_ema_slope_filter": False})
    assert changed.use_ema_slope_filter is False
    for key in spec.filter_defaults:
        if key != "use_ema_slope_filter":
            assert getattr(changed, key) == getattr(baseline, key)
    for key in spec.parameter_defaults:
        assert getattr(changed, key) == getattr(baseline, key)


def test_execution_and_risk_configuration_mapping():
    config = normalize_config({
        "execution": {"slippage": .5, "commission_per_contract": 1.2,
                      "point_multiplier": 50, "intrabar_priority": "target"},
        "risk": {"initial_balance": 25_000, "risk_per_trade_pct": .5,
                 "max_trades_per_day": 3},
    })
    built = build_engine_config(config)
    assert built.slippage == .5
    assert built.commission_per_contract == 1.2
    assert built.contract_multiplier == 50
    assert built.risk_per_trade == .005
    assert built.risk.max_trades_per_day == 3
    assert built.conservative_intrabar is False
