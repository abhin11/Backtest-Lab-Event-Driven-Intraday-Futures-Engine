from __future__ import annotations

"""Opening-range breakout strategy with VWAP and optional trend filters."""

from dataclasses import dataclass
from datetime import time
from math import ceil, floor

import pandas as pd

from backtester.strategy import BUY, CLOSE, NONE, SELL, OrderIntent, Strategy


@dataclass
class _Session:
    date: object
    opening_range_end: pd.Timestamp
    high: float | None = None
    low: float | None = None
    opening_bars: int = 0
    phase: str = "building"
    breakout_side: str | None = None
    breakout_time: pd.Timestamp | None = None
    retest_deadline: pd.Timestamp | None = None
    entries: int = 0
    filter_low: float | None = None
    filter_high: float | None = None


class ORBVWAPStrategy(Strategy):
    name = "ORB VWAP Trend"

    def __init__(
        self,
        opening_range_minutes: int = 30,
        session_start: time = time(9, 30),
        session_end: time = time(16, 0),
        entry_cutoff: time = time(15, 30),
        force_flat_time: time = time(15, 55),
        ema_period: int = 50,
        ema_slope_bars: int = 4,
        require_ema_slope: bool | None = None,
        or_lookback_sessions: int = 20,
        min_or_percentile: float = 0.20,
        max_or_percentile: float = 0.95,
        breakout_buffer_ticks: int = 1,
        retest_tolerance_ticks: int = 1,
        breakout_expiry_minutes: int = 45,
        stop_buffer_ticks: int = 1,
        min_stop_ticks: int = 4,
        risk_reward_multiple: float = 1.0,
        fixed_stop_points: float = 7.0,
        max_entries_per_day: int = 2,
        trade_long: bool = True,
        trade_short: bool = True,
        tick_size: float = 0.25,
        quantity: float | None = None,
        use_adaptive_or_filter: bool = True,
        use_vwap_filter: bool = True,
        use_ema_filter: bool = True,
        use_ema_slope_filter: bool = False,
        use_breakout_buffer_filter: bool = True,
        use_retest_filter: bool = True,
        use_directional_retest_close_filter: bool = True,
        use_breakout_expiry_filter: bool = False,
        use_midpoint_invalidation_filter: bool = False,
        use_fixed_point_stop: bool = False,
        signal_timeframe_minutes: int = 1,
        use_breakeven: bool = False,
        breakeven_trigger_mode: str = "target_fraction",
        breakeven_trigger_value: float = 0.5,
        use_speed_exit: bool = False,
        speed_milestone_mode: str = "points",
        speed_milestone_value: float = 15.0,
        speed_window_minutes: int = 30,
        slow_exit_fraction: float = 0.5,
        use_trailing_stop: bool = False,
        trailing_activation_r: float = 2.0,
        trailing_atr_period: int = 14,
        trailing_atr_multiple: float = 2.0,
        runner_exit_mode: str = "target_or_trail",
    ):
        if opening_range_minutes <= 0:
            raise ValueError("opening_range_minutes must be positive")
        if not session_start < entry_cutoff < force_flat_time <= session_end:
            raise ValueError("entry and close times must be inside the session")
        if ema_period <= 0 or ema_slope_bars <= 0:
            raise ValueError("EMA settings must be positive")
        if or_lookback_sessions < 5:
            raise ValueError("or_lookback_sessions must be at least 5")
        if not 0 <= min_or_percentile < max_or_percentile <= 1:
            raise ValueError("OR percentiles must satisfy 0 <= min < max <= 1")
        if breakout_expiry_minutes <= 0:
            raise ValueError("breakout_expiry_minutes must be positive")
        if risk_reward_multiple <= 0:
            raise ValueError("risk_reward_multiple must be positive")
        if fixed_stop_points <= 0:
            raise ValueError("fixed_stop_points must be positive")
        if max_entries_per_day <= 0:
            raise ValueError("max_entries_per_day must be positive")
        if tick_size <= 0 or min_stop_ticks <= 0:
            raise ValueError("tick settings must be positive")
        if not trade_long and not trade_short:
            raise ValueError("At least one trade direction must be enabled")
        if signal_timeframe_minutes not in (1, 5):
            raise ValueError("signal_timeframe_minutes must be 1 or 5")
        if breakeven_trigger_mode not in ("target_fraction", "initial_r") or breakeven_trigger_value <= 0:
            raise ValueError("Invalid breakeven trigger")
        if speed_milestone_mode not in ("points", "initial_r") or speed_milestone_value <= 0:
            raise ValueError("Invalid speed milestone")
        if speed_window_minutes <= 0 or not 0 < slow_exit_fraction <= 1:
            raise ValueError("Invalid speed exit settings")
        if trailing_activation_r <= 0 or trailing_atr_period <= 0 or trailing_atr_multiple <= 0:
            raise ValueError("Invalid trailing stop settings")
        if runner_exit_mode not in ("target_or_trail", "trail_only"):
            raise ValueError("Invalid runner exit mode")

        self.opening_range_minutes = opening_range_minutes
        self.session_start = session_start
        self.session_end = session_end
        self.entry_cutoff = entry_cutoff
        self.force_flat_time = force_flat_time
        self.ema_period = ema_period
        self.ema_slope_bars = ema_slope_bars
        self.use_ema_slope_filter = (
            use_ema_slope_filter if require_ema_slope is None else require_ema_slope
        )
        self.require_ema_slope = self.use_ema_slope_filter
        self.use_adaptive_or_filter = use_adaptive_or_filter
        self.use_vwap_filter = use_vwap_filter
        self.use_ema_filter = use_ema_filter
        self.use_breakout_buffer_filter = use_breakout_buffer_filter
        self.use_retest_filter = use_retest_filter
        self.use_directional_retest_close_filter = use_directional_retest_close_filter
        self.use_breakout_expiry_filter = use_breakout_expiry_filter
        self.use_midpoint_invalidation_filter = use_midpoint_invalidation_filter
        self.use_fixed_point_stop = use_fixed_point_stop
        self.or_lookback_sessions = or_lookback_sessions
        self.min_or_percentile = min_or_percentile
        self.max_or_percentile = max_or_percentile
        self.breakout_buffer_ticks = breakout_buffer_ticks
        self.retest_tolerance_ticks = retest_tolerance_ticks
        self.breakout_expiry_minutes = breakout_expiry_minutes
        self.stop_buffer_ticks = stop_buffer_ticks
        self.min_stop_ticks = min_stop_ticks
        self.risk_reward_multiple = risk_reward_multiple
        self.fixed_stop_points = fixed_stop_points
        self.max_entries_per_day = max_entries_per_day
        self.trade_long = trade_long
        self.trade_short = trade_short
        self.tick_size = tick_size
        self.quantity = quantity
        self.signal_timeframe_minutes = signal_timeframe_minutes
        self.use_breakeven = use_breakeven
        self.breakeven_trigger_mode = breakeven_trigger_mode
        self.breakeven_trigger_value = breakeven_trigger_value
        self.use_speed_exit = use_speed_exit
        self.speed_milestone_mode = speed_milestone_mode
        self.speed_milestone_value = speed_milestone_value
        self.speed_window_minutes = speed_window_minutes
        self.slow_exit_fraction = slow_exit_fraction
        self.use_trailing_stop = use_trailing_stop
        self.trailing_activation_r = trailing_activation_r
        self.trailing_atr_period = trailing_atr_period
        self.trailing_atr_multiple = trailing_atr_multiple
        self.runner_exit_mode = runner_exit_mode
        self._session = None
        self._or_history: list[float] = []
        self._vwap = None
        self._ema = None
        self._ema_slope = None

    def on_start(self, data):
        self._session = None
        self._or_history = []
        indexed = data.set_index("timestamp")
        if (self.signal_timeframe_minutes == 5 or self.use_trailing_stop) and len(indexed) > 1:
            steps = indexed.index.to_series().diff().dropna()
            if not (steps == pd.Timedelta(minutes=1)).any():
                raise ValueError("Five-minute ORB signals and ATR trailing require one-minute input candles")
        self._vwap = self._calculate_rth_vwap(indexed)
        self._ema, self._ema_slope = self._calculate_completed_ema(indexed)
        self._signal_candles = None
        if self.signal_timeframe_minutes == 5:
            grouped = indexed.resample("5min", label="left", closed="left", origin="start_day")
            bars = grouped.agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"})
            count = grouped["close"].count()
            bars = bars.loc[count.eq(5)].dropna()
            # A five-minute signal becomes available on its fifth completed one-minute bar.
            bars.index += pd.Timedelta(minutes=4)
            self._signal_candles = bars
        self._trailing_atr = None
        if self.use_trailing_stop:
            grouped = indexed.resample("5min", label="left", closed="left", origin="start_day")
            bars = grouped.agg({"high": "max", "low": "min", "close": "last"})
            bars = bars.loc[grouped["close"].count().eq(5)].dropna()
            previous = bars["close"].shift(1)
            tr = pd.concat([bars["high"] - bars["low"], (bars["high"] - previous).abs(),
                            (bars["low"] - previous).abs()], axis=1).max(axis=1)
            atr = tr.ewm(alpha=1 / self.trailing_atr_period, adjust=False,
                         min_periods=self.trailing_atr_period).mean()
            atr.index += pd.Timedelta(minutes=4)
            self._trailing_atr = atr.reindex(indexed.index, method="ffill")

    def on_bar(self, data, i):
        row = data.iloc[i]
        ts = row["timestamp"]
        if self._should_force_flat(data, i):
            return CLOSE
        if not self._is_regular_session(ts):
            return NONE

        session = self._get_session(ts)
        if session.phase == "building":
            if ts < session.opening_range_end:
                self._extend_opening_range(session, row)
                return NONE
            self._finalize_opening_range(session)

        if session.phase == "closed" or ts.time() >= self.entry_cutoff:
            return NONE
        if session.entries >= self.max_entries_per_day:
            session.phase = "closed"
            return NONE

        if self.signal_timeframe_minutes == 5:
            ts = row["timestamp"]
            if ts not in self._signal_candles.index:
                return NONE
            row = self._signal_candles.loc[ts].copy()
            row["timestamp"] = ts

        close = float(row["close"])
        open_price = float(row["open"])
        high = float(row["high"])
        low = float(row["low"])
        vwap = self._value(self._vwap, ts)
        ema = self._value(self._ema, ts)
        ema_slope = self._value(self._ema_slope, ts)
        if ((self.use_vwap_filter and pd.isna(vwap))
                or (self.use_ema_filter and pd.isna(ema))
                or (self.use_ema_slope_filter and pd.isna(ema_slope))):
            return NONE

        long_bias = (not self.use_vwap_filter or close > vwap) and (
            not self.use_ema_filter or close > ema
        )
        short_bias = (not self.use_vwap_filter or close < vwap) and (
            not self.use_ema_filter or close < ema
        )
        if self.use_ema_slope_filter:
            long_bias = long_bias and ema_slope > 0
            short_bias = short_bias and ema_slope < 0

        if session.phase == "waiting_breakout":
            buffer = self.breakout_buffer_ticks * self.tick_size if self.use_breakout_buffer_filter else 0.0
            if self.trade_long and long_bias and close >= float(session.high) + buffer:
                if not self.use_retest_filter:
                    stop = self._floor_to_tick((float(session.high) + float(session.low)) / 2.0)
                    stop = min(stop, close - self.min_stop_ticks * self.tick_size)
                    return self._entry_intent(session, row, BUY, stop, vwap, ema, ema_slope)
                self._start_retest(session, "LONG", ts)
            elif self.trade_short and short_bias and close <= float(session.low) - buffer:
                if not self.use_retest_filter:
                    stop = self._ceil_to_tick((float(session.high) + float(session.low)) / 2.0)
                    stop = max(stop, close + self.min_stop_ticks * self.tick_size)
                    return self._entry_intent(session, row, SELL, stop, vwap, ema, ema_slope)
                self._start_retest(session, "SHORT", ts)
            return NONE

        if session.phase != "waiting_retest":
            return NONE

        midpoint = (float(session.high) + float(session.low)) / 2.0
        if (self.use_breakout_expiry_filter and session.retest_deadline is not None
                and ts > session.retest_deadline):
            self._reset_breakout(session)
            return NONE

        if session.breakout_side == "LONG":
            if not long_bias or (self.use_midpoint_invalidation_filter and close < midpoint):
                self._reset_breakout(session)
                return NONE
            tolerance = self.retest_tolerance_ticks * self.tick_size
            touched = low <= float(session.high) + tolerance
            confirmed = close > float(session.high) and (
                not self.use_directional_retest_close_filter or close > open_price
            )
            if touched and confirmed:
                raw_stop = max(midpoint, low - self.stop_buffer_ticks * self.tick_size)
                stop = self._floor_to_tick(raw_stop)
                stop = min(stop, close - self.min_stop_ticks * self.tick_size)
                return self._entry_intent(session, row, BUY, stop, vwap, ema, ema_slope)

        if session.breakout_side == "SHORT":
            if not short_bias or (self.use_midpoint_invalidation_filter and close > midpoint):
                self._reset_breakout(session)
                return NONE
            tolerance = self.retest_tolerance_ticks * self.tick_size
            touched = high >= float(session.low) - tolerance
            confirmed = close < float(session.low) and (
                not self.use_directional_retest_close_filter or close < open_price
            )
            if touched and confirmed:
                raw_stop = min(midpoint, high + self.stop_buffer_ticks * self.tick_size)
                stop = self._ceil_to_tick(raw_stop)
                stop = max(stop, close + self.min_stop_ticks * self.tick_size)
                return self._entry_intent(session, row, SELL, stop, vwap, ema, ema_slope)
        return NONE

    def _get_session(self, ts: pd.Timestamp) -> _Session:
        if self._session is not None and self._session.date == ts.date():
            return self._session
        start = pd.Timestamp.combine(ts.date(), self.session_start)
        if ts.tzinfo is not None:
            start = start.tz_localize(ts.tzinfo)
        self._session = _Session(
            date=ts.date(),
            opening_range_end=start + pd.Timedelta(minutes=self.opening_range_minutes),
        )
        return self._session

    @staticmethod
    def _extend_opening_range(session: _Session, row):
        high = float(row["high"])
        low = float(row["low"])
        session.high = high if session.high is None else max(session.high, high)
        session.low = low if session.low is None else min(session.low, low)
        session.opening_bars += 1

    def _finalize_opening_range(self, session: _Session):
        minimum_bars = self.opening_range_minutes
        if session.high is None or session.low is None or session.opening_bars < minimum_bars:
            session.phase = "closed"
            return
        opening_range = float(session.high) - float(session.low)
        if opening_range <= 0:
            session.phase = "closed"
            return

        history = self._or_history[-self.or_lookback_sessions:]
        if not self.use_adaptive_or_filter:
            session.phase = "waiting_breakout"
        elif len(history) < self.or_lookback_sessions:
            session.phase = "closed"
        else:
            values = pd.Series(history, dtype=float)
            session.filter_low = float(values.quantile(self.min_or_percentile))
            session.filter_high = float(values.quantile(self.max_or_percentile))
            session.phase = (
                "waiting_breakout"
                if session.filter_low <= opening_range <= session.filter_high
                else "closed"
            )
        self._or_history.append(opening_range)

    def _start_retest(self, session: _Session, side: str, ts: pd.Timestamp):
        session.phase = "waiting_retest"
        session.breakout_side = side
        session.breakout_time = ts
        session.retest_deadline = ts + pd.Timedelta(minutes=self.breakout_expiry_minutes)

    @staticmethod
    def _reset_breakout(session: _Session):
        session.phase = "waiting_breakout"
        session.breakout_side = None
        session.breakout_time = None
        session.retest_deadline = None

    def _entry_intent(self, session, row, direction, stop, vwap, ema, ema_slope):
        session.entries += 1
        session.phase = "closed" if session.entries >= self.max_entries_per_day else "waiting_breakout"
        opening_range = float(session.high) - float(session.low)
        metadata = {
            "signal_time": row["timestamp"],
            "or_high": float(session.high),
            "or_low": float(session.low),
            "or_range": opening_range,
            "or_filter_low": session.filter_low,
            "or_filter_high": session.filter_high,
            "vwap": float(vwap),
            "ema15": float(ema),
            "ema_slope": float(ema_slope),
            "breakout_time": session.breakout_time,
            "original_stop_loss": float(stop),
        }
        if self.use_breakeven or self.use_speed_exit or self.use_trailing_stop:
            metadata["orb_exit_controls"] = {
                "use_breakeven": self.use_breakeven,
                "breakeven_trigger_mode": self.breakeven_trigger_mode,
                "breakeven_trigger_value": self.breakeven_trigger_value,
                "use_speed_exit": self.use_speed_exit,
                "speed_milestone_mode": self.speed_milestone_mode,
                "speed_milestone_value": self.speed_milestone_value,
                "speed_window_minutes": self.speed_window_minutes,
                "slow_exit_fraction": self.slow_exit_fraction,
                "use_trailing_stop": self.use_trailing_stop,
                "trailing_activation_r": self.trailing_activation_r,
                "trailing_atr_multiple": self.trailing_atr_multiple,
                "runner_exit_mode": self.runner_exit_mode,
                "tick_size": self.tick_size,
            }
        if self.use_fixed_point_stop:
            metadata["target_reference_stop_loss"] = float(stop)
            metadata["target_uses_max_stop_distance"] = True
            return OrderIntent(
                direction,
                stop_distance=self.fixed_stop_points,
                risk_reward=self.risk_reward_multiple,
                quantity=self.quantity,
                metadata=metadata,
            )
        return OrderIntent(
            direction,
            stop_loss=float(stop),
            risk_reward=self.risk_reward_multiple,
            quantity=self.quantity,
            metadata=metadata,
        )

    def _calculate_rth_vwap(self, data: pd.DataFrame) -> pd.Series:
        index = data.index
        local_dates = index.date
        in_session = pd.Series(
            [self.session_start <= ts.time() < self.session_end for ts in index],
            index=index,
        )
        typical = (data["high"] + data["low"] + data["close"]) / 3.0
        pv = (typical * data["volume"]).where(in_session, 0.0)
        volume = data["volume"].where(in_session, 0.0)
        cumulative_pv = pv.groupby(local_dates).cumsum()
        cumulative_volume = volume.groupby(local_dates).cumsum()
        return (cumulative_pv / cumulative_volume.replace(0, pd.NA)).where(in_session)

    def _calculate_completed_ema(self, data: pd.DataFrame):
        close_15m = (
            data["close"]
            .resample("15min", label="left", closed="left", origin="start_day")
            .last()
            .dropna()
        )
        ema = close_15m.ewm(span=self.ema_period, adjust=False, min_periods=self.ema_period).mean()
        visible_ema = ema.shift(1).reindex(data.index, method="ffill")
        slope = ema.diff(self.ema_slope_bars)
        visible_slope = slope.shift(1).reindex(data.index, method="ffill")
        return visible_ema, visible_slope

    def _should_force_flat(self, data, i: int) -> bool:
        ts = data.iloc[i]["timestamp"]
        if ts.time() >= self.force_flat_time:
            return True
        if i + 1 >= len(data):
            return False
        next_ts = data.iloc[i + 1]["timestamp"]
        return next_ts.date() == ts.date() and ts.time() < self.force_flat_time <= next_ts.time()

    def _is_regular_session(self, ts: pd.Timestamp) -> bool:
        return self.session_start <= ts.time() < self.session_end

    @staticmethod
    def _value(series, ts) -> float:
        if series is None or ts not in series.index:
            return float("nan")
        val = series.loc[ts]
        return float("nan") if pd.isna(val) else float(val)

    def _floor_to_tick(self, price: float) -> float:
        return floor(price / self.tick_size) * self.tick_size

    def _ceil_to_tick(self, price: float) -> float:
        return ceil(price / self.tick_size) * self.tick_size
