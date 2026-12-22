from __future__ import annotations

from dataclasses import dataclass
from datetime import time
from pathlib import Path
from typing import Any, Callable

from .custom_strategies import load_custom_specs_raw
from .strategies import (OpeningRangeBreakoutRetestStrategy, ORBVWAPStrategy,
                         ORBFailedBreakoutStrategy,
                         ChoppyMarketMeanReversionStrategy,
                         OpeningRegimeAnalyzerStrategy, VWAPSweepPullbackStrategy)


def parse_time(value: str | time | None) -> time | None:
    return value if value is None or isinstance(value, time) else time.fromisoformat(value)


@dataclass(frozen=True)
class StrategyContext:
    trade_long: bool = True
    trade_short: bool = True
    initial_balance: float = 100_000.0
    prop_max_drawdown: float = 5_000.0


@dataclass(frozen=True)
class StrategySpec:
    key: str
    label: str
    description: str
    factory: Callable[[dict[str, Any]], object]
    parameter_defaults: dict[str, Any]
    filter_defaults: dict[str, bool]
    required_data_interval: str | None = None

    def build_strategy(self, context: StrategyContext | None = None,
                       params: dict[str, Any] | None = None,
                       filters: dict[str, bool] | None = None):
        values = {**self.parameter_defaults, **(params or {}),
                  **self.filter_defaults, **(filters or {})}
        if context:
            if not params or "trade_long" not in params:
                values["trade_long"] = context.trade_long
            if not params or "trade_short" not in params:
                values["trade_short"] = context.trade_short
        return self.factory(values)


def _orb_retest(v: dict[str, Any]):
    return OpeningRangeBreakoutRetestStrategy(
        opening_range_minutes=int(v["opening_range_minutes"]), session_start=parse_time(v["session_start"]),
        session_end=parse_time(v["session_end"]), confirmation_bars=int(v["confirmation_bars"]),
        retest_timeout_minutes=int(v["retest_timeout_minutes"]), retest_tolerance=float(v["retest_tolerance"]),
        stop_buffer=float(v["stop_buffer"]), target_range_multiple=v.get("target_range_multiple"),
        risk_reward_multiple=v.get("risk_reward_multiple"), min_opening_range=v.get("min_opening_range"),
        max_opening_range=v.get("max_opening_range"), max_entries_per_day=int(v["max_entries_per_day"]),
        trade_long=bool(v["trade_long"]), trade_short=bool(v["trade_short"]),
        no_new_entries_after=parse_time(v.get("entry_cutoff")), close_time=parse_time(v.get("force_flat_time")),
        use_confirmation_filter=bool(v["use_confirmation_filter"]), use_retest_filter=bool(v["use_retest_filter"]),
        use_entry_cutoff_filter=bool(v["use_entry_cutoff_filter"]),
        use_opening_range_filter=bool(v["use_opening_range_filter"]),
    )


ORB_VWAP_FILTERS = {
    "use_adaptive_or_filter": True, "use_vwap_filter": True, "use_ema_filter": True,
    "use_ema_slope_filter": False, "use_breakout_buffer_filter": True, "use_retest_filter": True,
    "use_directional_retest_close_filter": True, "use_breakout_expiry_filter": False,
    "use_midpoint_invalidation_filter": False, "use_fixed_point_stop": False,
    "use_breakeven": False, "use_speed_exit": False, "use_trailing_stop": False,
}


def _orb_vwap(v: dict[str, Any], strategy_class=ORBVWAPStrategy):
    return strategy_class(
        opening_range_minutes=int(v["opening_range_minutes"]), session_start=parse_time(v["session_start"]),
        session_end=parse_time(v["session_end"]), entry_cutoff=parse_time(v["entry_cutoff"]),
        force_flat_time=parse_time(v["force_flat_time"]), ema_period=int(v["ema_period"]),
        ema_slope_bars=int(v["ema_slope_bars"]), or_lookback_sessions=int(v["or_lookback_sessions"]),
        min_or_percentile=float(v["min_or_percentile"]), max_or_percentile=float(v["max_or_percentile"]),
        breakout_buffer_ticks=int(v["breakout_buffer_ticks"]),
        retest_tolerance_ticks=int(v["retest_tolerance_ticks"]),
        breakout_expiry_minutes=int(v["breakout_expiry_minutes"]), stop_buffer_ticks=int(v["stop_buffer_ticks"]),
        min_stop_ticks=int(v["min_stop_ticks"]), risk_reward_multiple=float(v["risk_reward_multiple"]),
        fixed_stop_points=float(v["fixed_stop_points"]),
        signal_timeframe_minutes=int(v["signal_timeframe_minutes"]),
        breakeven_trigger_mode=str(v["breakeven_trigger_mode"]),
        breakeven_trigger_value=float(v["breakeven_trigger_value"]),
        speed_milestone_mode=str(v["speed_milestone_mode"]),
        speed_milestone_value=float(v["speed_milestone_value"]),
        speed_window_minutes=int(v["speed_window_minutes"]),
        slow_exit_fraction=float(v["slow_exit_fraction"]),
        trailing_activation_r=float(v["trailing_activation_r"]),
        trailing_atr_period=int(v["trailing_atr_period"]),
        trailing_atr_multiple=float(v["trailing_atr_multiple"]),
        runner_exit_mode=str(v["runner_exit_mode"]),
        max_entries_per_day=int(v["max_entries_per_day"]), trade_long=bool(v["trade_long"]),
        trade_short=bool(v["trade_short"]), tick_size=float(v["tick_size"]),
        **{key: bool(v[key]) for key in ORB_VWAP_FILTERS},
    )


def _orb_failed_breakout(v: dict[str, Any]):
    return _orb_vwap(v, strategy_class=lambda **kwargs: ORBFailedBreakoutStrategy(
        consolidation_bars=int(v["consolidation_bars"]),
        use_recovery_entry=bool(v["use_recovery_entry"]),
        use_consolidation_entry=bool(v["use_consolidation_entry"]), **kwargs))


MEAN_REVERSION_FILTERS = {
    "use_adx_filter": True, "use_choppiness_filter": True, "use_flat_vwap_filter": True,
    "use_range_boundary_setup": True, "use_vwap_deviation_setup": True,
    "use_fixed_point_stop": False, "use_fixed_point_target": False,
}


def _mean_reversion(v: dict[str, Any]):
    times = {"session_start", "session_end", "entry_cutoff", "force_flat_time"}
    params = {key: (parse_time(value) if key in times else value)
              for key, value in v.items() if not key.startswith("use_")}
    return ChoppyMarketMeanReversionStrategy(
        **params, **{key: bool(v[key]) for key in MEAN_REVERSION_FILTERS}
    )


VWAP_SWEEP_FILTERS = {
    "use_sweep_setup": True, "use_trend_pullback_setup": True,
    "use_breakeven": True, "use_speed_exit": True, "use_trailing_stop": True,
}


def _vwap_sweep(v: dict[str, Any]):
    times = {"session_start", "session_end", "morning_cutoff", "afternoon_start",
             "afternoon_cutoff", "force_flat_time"}
    params = {key: (parse_time(value) if key in times else value)
              for key, value in v.items() if key not in VWAP_SWEEP_FILTERS}
    return VWAPSweepPullbackStrategy(
        **params, **{key: bool(v[key]) for key in VWAP_SWEEP_FILTERS}
    )


REGIME_ANALYZER_FILTERS = {
    "use_or_expansion_score": True,
    "use_efficiency_score": True,
    "use_rvol_score": True,
    "use_vwap_slope_score": True,
    "use_close_location_score": True,
    "use_vwap_crossings_score": True,
    "use_mean_efficiency_filter": True,
    "use_mean_vwap_slope_filter": True,
    "use_mean_crossings_filter": True,
    "use_volatile_chop_override": True,
}


def _regime_analyzer(v: dict[str, Any]):
    return OpeningRegimeAnalyzerStrategy(
        session_start=parse_time(v["session_start"]),
        classification_time=parse_time(v["classification_time"]),
        session_end=parse_time(v["session_end"]),
        history_sessions=int(v["history_sessions"]),
        or_expansion_threshold=float(v["or_expansion_threshold"]),
        exceptional_or_threshold=float(v["exceptional_or_threshold"]),
        directional_efficiency_threshold=float(v["directional_efficiency_threshold"]),
        choppy_efficiency_threshold=float(v["choppy_efficiency_threshold"]),
        rvol_threshold=float(v["rvol_threshold"]),
        vwap_slope_trend_threshold=float(v["vwap_slope_trend_threshold"]),
        vwap_slope_flat_threshold=float(v["vwap_slope_flat_threshold"]),
        close_location_high=float(v["close_location_high"]),
        close_location_low=float(v["close_location_low"]),
        directional_crossings_max=int(v["directional_crossings_max"]),
        choppy_crossings_min=int(v["choppy_crossings_min"]),
        directional_score_min=int(v["directional_score_min"]),
        atr_period=int(v["atr_period"]),
        **{key: bool(v[key]) for key in REGIME_ANALYZER_FILTERS},
    )


STRATEGIES = {
    "orb_retest": StrategySpec("orb_retest", "ORB breakout retest",
        "Opening-range breakout, confirmation and retest.", _orb_retest,
        {"opening_range_minutes": 30, "session_start": "09:30", "session_end": "16:00",
         "confirmation_bars": 1, "retest_timeout_minutes": 90, "retest_tolerance": 0.03,
         "stop_buffer": 0.02, "target_range_multiple": None, "risk_reward_multiple": 1.5,
         "min_opening_range": None, "max_opening_range": None, "max_entries_per_day": 2,
         "trade_long": True, "trade_short": True, "entry_cutoff": "15:30", "force_flat_time": "15:55"},
        {"use_confirmation_filter": True, "use_retest_filter": True,
         "use_entry_cutoff_filter": True, "use_opening_range_filter": True}),
    "orb_vwap": StrategySpec("orb_vwap", "ORB VWAP Trend",
        "Adaptive opening-range breakout with VWAP and completed-EMA trend filters.", _orb_vwap,
        {"opening_range_minutes": 30, "session_start": "09:30", "session_end": "16:00",
         "entry_cutoff": "15:30", "force_flat_time": "15:55", "ema_period": 50, "ema_slope_bars": 4,
         "or_lookback_sessions": 20, "min_or_percentile": .20, "max_or_percentile": .95,
         "breakout_buffer_ticks": 1, "retest_tolerance_ticks": 1, "breakout_expiry_minutes": 45,
         "stop_buffer_ticks": 1, "min_stop_ticks": 4, "risk_reward_multiple": 1.0,
         "fixed_stop_points": 7.0,
         "signal_timeframe_minutes": 1,
         "breakeven_trigger_mode": "target_fraction", "breakeven_trigger_value": 0.5,
         "speed_milestone_mode": "points", "speed_milestone_value": 15.0,
         "speed_window_minutes": 30, "slow_exit_fraction": 0.5,
         "trailing_activation_r": 2.0, "trailing_atr_period": 14,
         "trailing_atr_multiple": 2.0, "runner_exit_mode": "target_or_trail",
         "max_entries_per_day": 2, "trade_long": True, "trade_short": True, "tick_size": .25},
        ORB_VWAP_FILTERS),
    "orb_failed_breakout": StrategySpec("orb_failed_breakout", "ORB VWAP Failed Breakout",
        "Original ORB retest plus recovery or consolidation breakout after a failed OR breakout.",
        _orb_failed_breakout,
        {"opening_range_minutes": 15, "session_start": "09:30", "session_end": "16:00",
         "entry_cutoff": "15:30", "force_flat_time": "15:55", "ema_period": 50, "ema_slope_bars": 4,
         "or_lookback_sessions": 20, "min_or_percentile": .20, "max_or_percentile": .95,
         "breakout_buffer_ticks": 1, "retest_tolerance_ticks": 4, "breakout_expiry_minutes": 45,
         "stop_buffer_ticks": 1, "min_stop_ticks": 4, "risk_reward_multiple": 2.0,
         "fixed_stop_points": 10.0, "consolidation_bars": 3,
         "signal_timeframe_minutes": 1,
         "breakeven_trigger_mode": "target_fraction", "breakeven_trigger_value": 0.5,
         "speed_milestone_mode": "points", "speed_milestone_value": 15.0,
         "speed_window_minutes": 30, "slow_exit_fraction": 0.5,
         "trailing_activation_r": 2.0, "trailing_atr_period": 14,
         "trailing_atr_multiple": 2.0, "runner_exit_mode": "target_or_trail",
         "max_entries_per_day": 1, "trade_long": True, "trade_short": True, "tick_size": .25},
        {**ORB_VWAP_FILTERS, "use_adaptive_or_filter": False,
         "use_vwap_filter": False, "use_ema_slope_filter": False,
         "use_fixed_point_stop": True, "use_recovery_entry": True,
         "use_consolidation_entry": True}),
    "mean_reversion": StrategySpec("mean_reversion", "Choppy Market Mean Reversion",
        "5-minute range sweeps and VWAP-band reversions gated by choppy-market conditions.",
        _mean_reversion,
        {"setup": "both", "adx_period": 14, "choppiness_period": 14, "rolling_range_bars": 30,
         "adx_max": 22.0, "choppiness_min": 50.0, "vwap_slope_lookback": 6,
         "vwap_flat_max_points": 2.0, "deviation": 2.0, "swing_lookback": 5,
         "stop_buffer_ticks": 1, "tick_size": 0.25, "fixed_stop_points": 7.0,
         "fixed_stop_r_multiple": 1.5, "session_start": "09:30",
         "session_end": "16:00", "entry_cutoff": "15:30", "force_flat_time": "15:55",
         "max_entries_per_day": 4, "trade_long": True, "trade_short": True, "quantity": None},
        MEAN_REVERSION_FILTERS, required_data_interval="5min"),
    "vwap_sweep": StrategySpec("vwap_sweep", "VWAP Sweep & Pullback",
        "15-minute opening liquidity sweep or VWAP/EMA trend pullback on one-minute MES bars.",
        _vwap_sweep,
        {"opening_range_minutes": 15, "session_start": "09:30", "session_end": "16:00",
         "morning_cutoff": "11:30", "afternoon_start": "14:00",
         "afternoon_cutoff": "15:30", "force_flat_time": "15:50",
         "sweep_min_points": 3.0, "sweep_max_points": 8.0,
         "sweep_stop_buffer_points": 2.0, "sweep_risk_reward_multiple": 2.5,
         "ema_period": 21, "adx_period": 14, "adx_threshold": 25.0,
         "vwap_slope_bars": 3, "trend_stop_points": 9.0,
         "trend_risk_reward_multiple": 3.5, "max_risk_dollars": 100.0,
         "point_value": 5.0, "max_stop_points": 20.0, "min_stop_ticks": 4,
         "max_entries_per_day": 2, "trade_long": True, "trade_short": True,
         "tick_size": 0.25, "quantity": None,
         "breakeven_trigger_mode": "initial_r", "breakeven_trigger_value": 1.25,
         "speed_milestone_mode": "initial_r", "speed_milestone_value": 1.25,
         "speed_window_minutes": 60, "slow_exit_fraction": 0.5,
         "trailing_activation_r": 1.5, "trailing_atr_period": 14,
         "trailing_atr_multiple": 2.0, "runner_exit_mode": "target_or_trail"},
        VWAP_SWEEP_FILTERS, required_data_interval="1min"),
    "regime_analyzer": StrategySpec("regime_analyzer", "Opening Market Regime Analyzer",
        "Reports all completed 09:30-10:00 regime factors without placing any trades.",
        _regime_analyzer,
        {"session_start": "09:30", "classification_time": "10:00", "session_end": "16:00",
         "history_sessions": 20,
         "or_expansion_threshold": 1.10, "exceptional_or_threshold": 1.20,
         "directional_efficiency_threshold": 0.55, "choppy_efficiency_threshold": 0.30,
         "rvol_threshold": 1.10, "vwap_slope_trend_threshold": 0.25,
         "vwap_slope_flat_threshold": 0.10, "close_location_high": 0.80,
         "close_location_low": 0.20, "directional_crossings_max": 1,
         "choppy_crossings_min": 3, "directional_score_min": 4, "atr_period": 14},
        REGIME_ANALYZER_FILTERS, required_data_interval="1min"),
}


def list_strategy_specs(project_dir: str | Path | None = None) -> dict[str, StrategySpec]:
    combined = dict(STRATEGIES)
    for key, payload in load_custom_specs_raw(project_dir).items():
        if key in combined:
            continue
        combined[key] = StrategySpec(**payload)
    return combined


def get_strategy_spec(strategy_key: str, project_dir: str | Path | None = None) -> StrategySpec:
    if strategy_key in STRATEGIES:
        return STRATEGIES[strategy_key]
    all_specs = list_strategy_specs(project_dir)
    try:
        return all_specs[strategy_key]
    except KeyError as exc:
        raise ValueError(f"Unknown strategy '{strategy_key}'. Available: {', '.join(sorted(all_specs))}") from exc
