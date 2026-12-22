"""ORB VWAP variant with recovery and consolidation entries after a failed breakout."""

from __future__ import annotations

from dataclasses import dataclass, field, replace

from backtester.strategy import BUY, NONE, SELL

from .orb_vwap import ORBVWAPStrategy


@dataclass
class _Failure:
    date: object
    side: str
    extreme: float
    failure_time: object
    bars: list[tuple[float, float]] = field(default_factory=list)


class ORBFailedBreakoutStrategy(ORBVWAPStrategy):
    """Keep the original ORB path until a close back inside invalidates its breakout."""

    name = "ORB VWAP Failed Breakout"

    def __init__(self, *, consolidation_bars: int = 3,
                 use_recovery_entry: bool = True,
                 use_consolidation_entry: bool = True, **kwargs):
        if consolidation_bars < 2:
            raise ValueError("consolidation_bars must be at least 2")
        super().__init__(**kwargs)
        self.consolidation_bars = consolidation_bars
        self.use_recovery_entry = use_recovery_entry
        self.use_consolidation_entry = use_consolidation_entry
        self._failure: _Failure | None = None
        self._breakout_extreme: float | None = None
        self._setup_info: dict = {}
        self._day_date = None
        self._day_high = None
        self._day_low = None

    def on_start(self, data):
        super().on_start(data)
        self._failure = None
        self._breakout_extreme = None
        self._setup_info = {}
        self._day_date = None
        self._day_high = None
        self._day_low = None

    def _entry_intent(self, session, row, direction, stop, vwap, ema, ema_slope):
        intent = super()._entry_intent(session, row, direction, stop, vwap, ema, ema_slope)
        info = self._setup_info or {"entry_setup": "orb_retest" if self.use_retest_filter else "orb_breakout"}
        intent = replace(intent, metadata={**(intent.metadata or {}), **info})
        if self._setup_info:
            self._setup_info = {}
            self._failure = None
        return intent

    def on_entry_rejected(self, timestamp, reason: str):
        if self._session is not None and self._session.date == timestamp.date():
            self._session.entries = max(0, self._session.entries - 1)
            self._reset_breakout(self._session)

    def on_bar(self, data, i):
        row = data.iloc[i]
        ts = row["timestamp"]
        if self._day_date != ts.date():
            self._day_date, self._day_high, self._day_low = ts.date(), None, None
        if self._is_regular_session(ts):
            high_now, low_now = float(row["high"]), float(row["low"])
            self._day_high = high_now if self._day_high is None else max(self._day_high, high_now)
            self._day_low = low_now if self._day_low is None else min(self._day_low, low_now)
        if self._failure is not None and self._failure.date != ts.date():
            self._failure = None
            self._breakout_extreme = None

        session = self._session
        if self._failure is None:
            previous_phase = session.phase if session is not None and session.date == ts.date() else None
            previous_side = session.breakout_side if previous_phase == "waiting_retest" else None
            signal = super().on_bar(data, i)
            session = self._session
            if session is None or session.date != ts.date():
                return signal
            if previous_phase != "waiting_retest" and session.phase == "waiting_retest":
                self._breakout_extreme = (float(row["high"]) if session.breakout_side == "LONG"
                                          else float(row["low"]))
            elif previous_side and signal == NONE and session.phase != "closed":
                if self._breakout_extreme is not None:
                    self._breakout_extreme = (max(self._breakout_extreme, float(row["high"]))
                                              if previous_side == "LONG" else
                                              min(self._breakout_extreme, float(row["low"])))
                close = float(row["close"])
                failed = (close < float(session.high) if previous_side == "LONG"
                          else close > float(session.low))
                if failed:
                    extreme = self._breakout_extreme
                    if extreme is None:
                        extreme = float(row["high"] if previous_side == "LONG" else row["low"])
                    self._failure = _Failure(ts.date(), previous_side, extreme, ts)
                    self._reset_breakout(session)
            return signal

        # A previous breakout failed. Existing time and force-flat rules still apply.
        if self._should_force_flat(data, i):
            return super().on_bar(data, i)
        if not self._is_regular_session(ts) or ts.time() >= self.entry_cutoff:
            return NONE
        if session is None or session.date != ts.date() or session.phase == "closed":
            return NONE
        if session.entries >= self.max_entries_per_day:
            session.phase = "closed"
            return NONE

        close = float(row["close"])
        high, low = float(row["high"]), float(row["low"])
        vwap = self._value(self._vwap, ts)
        ema = self._value(self._ema, ts)
        slope = self._value(self._ema_slope, ts)
        if ((self.use_vwap_filter and close <= vwap) or
            (self.use_ema_filter and close <= ema) or
            (self.use_ema_slope_filter and slope <= 0)):
            long_bias = False
        else:
            long_bias = True
        if ((self.use_vwap_filter and close >= vwap) or
            (self.use_ema_filter and close >= ema) or
            (self.use_ema_slope_filter and slope >= 0)):
            short_bias = False
        else:
            short_bias = True
        if ((self.use_vwap_filter and vwap != vwap) or
            (self.use_ema_filter and ema != ema) or
            (self.use_ema_slope_filter and slope != slope)):
            return NONE

        failure = self._failure
        assert failure is not None
        # Immediate recovery is available on the first candle after failure.
        if self.use_recovery_entry and not failure.bars:
            recovery = (failure.side == "LONG" and self.trade_long and long_bias
                        and close > failure.extreme)
            recovery |= (failure.side == "SHORT" and self.trade_short and short_bias
                         and close < failure.extreme)
            if recovery:
                direction = BUY if failure.side == "LONG" else SELL
                midpoint = (float(session.high) + float(session.low)) / 2
                stop = (self._floor_to_tick(min(midpoint, close - self.min_stop_ticks * self.tick_size))
                        if direction == BUY else
                        self._ceil_to_tick(max(midpoint, close + self.min_stop_ticks * self.tick_size)))
                self._setup_info = {"entry_setup": "failed_breakout_recovery",
                                    "failed_breakout_side": failure.side,
                                    "failed_breakout_extreme": failure.extreme,
                                    "failure_time": failure.failure_time}
                return self._entry_intent(session, row, direction, stop, vwap, ema, slope)

        if self.use_consolidation_entry and len(failure.bars) >= self.consolidation_bars:
            zone = failure.bars[:self.consolidation_bars]
            zone_high = max(bar[0] for bar in zone)
            zone_low = min(bar[1] for bar in zone)
            long_break = self.trade_long and long_bias and close > max(zone_high, float(session.high))
            short_break = self.trade_short and short_bias and close < min(zone_low, float(session.low))
            if long_break or short_break:
                direction = BUY if long_break else SELL
                structural_stop = (self._floor_to_tick(zone_low - self.stop_buffer_ticks * self.tick_size)
                                   if long_break else
                                   self._ceil_to_tick(zone_high + self.stop_buffer_ticks * self.tick_size))
                structural_stop = (min(structural_stop, close - self.min_stop_ticks * self.tick_size)
                                   if long_break else
                                   max(structural_stop, close + self.min_stop_ticks * self.tick_size))
                self._setup_info = {
                    "entry_setup": "failed_breakout_consolidation",
                    "failed_breakout_side": failure.side,
                    "failed_breakout_extreme": failure.extreme,
                    "failure_time": failure.failure_time,
                    "consolidation_high": zone_high,
                    "consolidation_low": zone_low,
                    "or_boundary_in_trade_direction": float(session.high if long_break else session.low),
                    "or_high_at_signal": float(session.high),
                    "or_low_at_signal": float(session.low),
                    "day_low_at_signal": self._day_low,
                    "day_high_at_signal": self._day_high,
                    "max_structural_stop_distance": self.fixed_stop_points if self.use_fixed_point_stop else None,
                    "structural_stop_price": structural_stop,
                }
                return self._entry_intent(session, row, direction, structural_stop, vwap, ema, slope)

        # Before the zone is ready, an opposite OR breakout follows the normal ORB path.
        opposite = (failure.side == "LONG" and close < float(session.low) and self.trade_short) or (
            failure.side == "SHORT" and close > float(session.high) and self.trade_long)
        if opposite and len(failure.bars) < self.consolidation_bars:
            self._failure = None
            return super().on_bar(data, i)
        failure.bars.append((high, low))
        return NONE
