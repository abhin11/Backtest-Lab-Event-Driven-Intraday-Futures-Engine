from __future__ import annotations

from datetime import time

import numpy as np
import pandas as pd

from backtester.strategy import BUY, SELL, NONE, OrderIntent, Strategy


class ChoppyMarketMeanReversionStrategy(Strategy):
    """5-minute range-boundary and VWAP-deviation mean reversion."""

    name = "Choppy Market Mean Reversion"

    def __init__(self, setup: str = "both", adx_period: int = 14,
                 choppiness_period: int = 14, rolling_range_bars: int = 30,
                 adx_max: float = 20.0, choppiness_min: float = 55.0,
                 vwap_slope_lookback: int = 6, vwap_flat_max_points: float = 2.0,
                 deviation: float = 2.0, swing_lookback: int = 5,
                 stop_buffer_ticks: int = 1, tick_size: float = 0.25,
                 fixed_stop_points: float = 7.0, fixed_stop_r_multiple: float = 2.5,
                 session_start: time = time(9, 30), session_end: time = time(16, 0),
                 entry_cutoff: time = time(15, 30), force_flat_time: time = time(15, 55),
                 max_entries_per_day: int = 4, trade_long: bool = True,
                 trade_short: bool = True, quantity: float | None = None,
                 use_adx_filter: bool = True, use_choppiness_filter: bool = True,
                 use_flat_vwap_filter: bool = True, use_range_boundary_setup: bool = True,
                 use_vwap_deviation_setup: bool = True,
                 use_fixed_point_stop: bool = False,
                 use_fixed_point_target: bool = False):
        if setup not in {"both", "range_boundary", "vwap_deviation"}:
            raise ValueError("setup must be both, range_boundary, or vwap_deviation")
        if min(adx_period, rolling_range_bars, swing_lookback, tick_size) <= 0:
            raise ValueError("Indicator, range, swing and tick settings must be positive")
        if choppiness_period < 2:
            raise ValueError("choppiness_period must be at least 2")
        if fixed_stop_points <= 0 or fixed_stop_r_multiple <= 0:
            raise ValueError("Fixed stop points and R multiple must be positive")
        if not session_start < entry_cutoff < force_flat_time <= session_end:
            raise ValueError("Entry and force-flat times must fall inside the session")
        self.setup = setup
        self.adx_period = adx_period
        self.choppiness_period = choppiness_period
        self.rolling_range_bars = rolling_range_bars
        self.adx_max = adx_max
        self.choppiness_min = choppiness_min
        self.vwap_slope_lookback = vwap_slope_lookback
        self.vwap_flat_max_points = vwap_flat_max_points
        self.deviation = deviation
        self.swing_lookback = swing_lookback
        self.stop_buffer_ticks = stop_buffer_ticks
        self.tick_size = tick_size
        self.fixed_stop_points = fixed_stop_points
        self.fixed_stop_r_multiple = fixed_stop_r_multiple
        self.session_start, self.session_end = session_start, session_end
        self.entry_cutoff, self.force_flat_time = entry_cutoff, force_flat_time
        self.max_entries_per_day = max_entries_per_day
        self.trade_long, self.trade_short, self.quantity = trade_long, trade_short, quantity
        self.use_adx_filter, self.use_choppiness_filter = use_adx_filter, use_choppiness_filter
        self.use_flat_vwap_filter = use_flat_vwap_filter
        self.use_range_boundary_setup = use_range_boundary_setup
        self.use_vwap_deviation_setup = use_vwap_deviation_setup
        self.use_fixed_point_stop = use_fixed_point_stop
        self.use_fixed_point_target = use_fixed_point_target
        self._indicators: pd.DataFrame | None = None
        self._session_date = None
        self._entries_today = 0
        self._pending_entry = False
        self._position_active = False

    def on_start(self, data: pd.DataFrame):
        self._session_date = None
        self._entries_today = 0
        self._pending_entry = False
        self._position_active = False
        frame = data.copy().set_index("timestamp")
        dates = frame.index.date
        in_session = pd.Series([self.session_start <= ts.time() < self.session_end for ts in frame.index], index=frame.index)
        typical = (frame.high + frame.low + frame.close) / 3.0
        pv = (typical * frame.volume).where(in_session, 0.0)
        vol = frame.volume.where(in_session, 0.0)
        cum_pv = pv.groupby(dates).cumsum()
        cum_vol = vol.groupby(dates).cumsum().replace(0, np.nan)
        vwap = cum_pv / cum_vol
        frame["vwap"] = vwap
        weighted_sq = (typical.pow(2) * frame.volume).where(in_session, 0.0).groupby(dates).cumsum()
        variance = (weighted_sq / cum_vol - vwap.pow(2)).clip(lower=0)
        frame["vwap_std"] = np.sqrt(variance)
        frame["upper_band"] = vwap + self.deviation * frame.vwap_std
        frame["lower_band"] = vwap - self.deviation * frame.vwap_std

        previous_close = frame.close.shift(1)
        tr = pd.concat([frame.high - frame.low, (frame.high - previous_close).abs(),
                        (frame.low - previous_close).abs()], axis=1).max(axis=1)
        up_move = frame.high.diff()
        down_move = -frame.low.diff()
        plus_dm = up_move.where((up_move > down_move) & (up_move > 0), 0.0)
        minus_dm = down_move.where((down_move > up_move) & (down_move > 0), 0.0)
        atr = tr.ewm(alpha=1 / self.adx_period, min_periods=self.adx_period, adjust=False).mean()
        plus_di = 100 * plus_dm.ewm(alpha=1 / self.adx_period, min_periods=self.adx_period, adjust=False).mean() / atr
        minus_di = 100 * minus_dm.ewm(alpha=1 / self.adx_period, min_periods=self.adx_period, adjust=False).mean() / atr
        dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
        frame["adx"] = dx.ewm(alpha=1 / self.adx_period, min_periods=self.adx_period, adjust=False).mean()

        high_low_sum = tr.rolling(self.choppiness_period, min_periods=self.choppiness_period).sum()
        rolling_high = frame.high.rolling(self.choppiness_period, min_periods=self.choppiness_period).max()
        rolling_low = frame.low.rolling(self.choppiness_period, min_periods=self.choppiness_period).min()
        span = (rolling_high - rolling_low).replace(0, np.nan)
        frame["choppiness"] = 100 * np.log10(high_low_sum / span) / np.log10(self.choppiness_period)
        frame["range_high"] = frame.high.shift(1).rolling(self.rolling_range_bars,
                                                          min_periods=self.rolling_range_bars).max()
        frame["range_low"] = frame.low.shift(1).rolling(self.rolling_range_bars,
                                                        min_periods=self.rolling_range_bars).min()
        frame["vwap_slope"] = vwap.groupby(dates).diff(self.vwap_slope_lookback)
        frame["vwap_upper_previous"] = frame.upper_band.shift(1)
        frame["vwap_lower_previous"] = frame.lower_band.shift(1)
        self._indicators = frame

    def on_bar(self, data: pd.DataFrame, i: int):
        row = data.iloc[i]
        ts = row.timestamp
        if self._session_date != ts.date():
            self._session_date, self._entries_today = ts.date(), 0
        if ts.time() >= self.force_flat_time:
            return "CLOSE" if self._position_active else NONE
        if not (self.session_start <= ts.time() < self.session_end):
            return NONE
        if ts.time() >= self.entry_cutoff or self._entries_today >= self.max_entries_per_day:
            return NONE
        if self._indicators is None or ts not in self._indicators.index:
            return NONE
        x = self._indicators.loc[ts]
        if not self._regime_ok(x):
            return NONE
        if self._pending_entry or self._position_active:
            return NONE

        close, op, high, low = map(float, (row.close, row.open, row.high, row.low))
        upper, lower = x.upper_band, x.lower_band
        range_high, range_low = x.range_high, x.range_low
        direction = None
        swing = None
        reason = None
        if self.setup in {"both", "range_boundary"} and self.use_range_boundary_setup:
            if self.trade_long and pd.notna(range_low) and low < range_low and close > range_low:
                direction, swing, reason = BUY, low, "range_low_sweep_reclaim"
            elif self.trade_short and pd.notna(range_high) and high > range_high and close < range_high:
                direction, swing, reason = SELL, high, "range_high_sweep_rejection"
        if direction is None and self.setup in {"both", "vwap_deviation"} and self.use_vwap_deviation_setup:
            if self.trade_short and pd.notna(upper) and pd.notna(x.vwap_upper_previous):
                if high >= upper and close < upper and close < op:
                    direction, swing, reason = SELL, high, "upper_band_rejection"
            if direction is None and self.trade_long and pd.notna(lower) and pd.notna(x.vwap_lower_previous):
                if low <= lower and close > lower and close > op:
                    direction, swing, reason = BUY, low, "lower_band_reclaim"
        if direction is None:
            return NONE

        prior = self._indicators.loc[:ts].iloc[-self.swing_lookback:]
        buffer = self.stop_buffer_ticks * self.tick_size
        if direction == BUY:
            stop = min(float(swing), float(prior.low.min())) - buffer
            stop = np.floor(stop / self.tick_size) * self.tick_size
            target = float(x.vwap)
            if target <= close:
                return NONE
        else:
            stop = max(float(swing), float(prior.high.max())) + buffer
            stop = np.ceil(stop / self.tick_size) * self.tick_size
            target = float(x.vwap)
            if target >= close:
                return NONE
        self._pending_entry = True
        self._entries_today += 1
        metadata = {"signal_time": ts, "setup": reason, "vwap": float(x.vwap),
                                     "upper_band": float(upper), "lower_band": float(lower),
                                     "adx": float(x.adx), "choppiness": float(x.choppiness),
                                     "range_high": float(range_high) if pd.notna(range_high) else np.nan,
                                     "range_low": float(range_low) if pd.notna(range_low) else np.nan,
                                     "vwap_target": target, "original_stop_loss": float(stop)}
        if self.use_fixed_point_stop:
            if self.use_fixed_point_target:
                metadata["minimum_target_r_multiple"] = self.fixed_stop_r_multiple
                metadata["allow_target_extension"] = True
                metadata["target_distance_rule"] = "max(VWAP distance, fixed stop * R)"
            return OrderIntent(direction, stop_distance=self.fixed_stop_points,
                               take_profit=target, quantity=self.quantity, metadata=metadata)
        return OrderIntent(direction, stop_loss=stop, take_profit=target,
                           quantity=self.quantity, metadata=metadata)

    def on_entry_filled(self, intent: OrderIntent, timestamp):
        self._pending_entry = False
        self._position_active = True

    def on_position_closed(self, timestamp, reason: str):
        self._position_active = False

    def on_entry_rejected(self, timestamp, reason: str):
        self._pending_entry = False

    def _regime_ok(self, x) -> bool:
        if self.use_adx_filter and (pd.isna(x.adx) or x.adx >= self.adx_max):
            return False
        if self.use_choppiness_filter and (pd.isna(x.choppiness) or x.choppiness <= self.choppiness_min):
            return False
        if self.use_flat_vwap_filter:
            slope = x.vwap_slope
            if pd.isna(slope) or abs(float(slope)) > self.vwap_flat_max_points:
                return False
        return True
