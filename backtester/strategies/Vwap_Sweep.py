from __future__ import annotations

"""Session VWAP + Opening Liquidity Sweep & Trend Pullback strategy for MES."""

from dataclasses import dataclass
from datetime import time
from math import ceil, floor

import numpy as np
import pandas as pd

from backtester.strategy import BUY, CLOSE, NONE, SELL, OrderIntent, Strategy


@dataclass
class _Session:
    date: object
    opening_range_end: pd.Timestamp
    high: float | None = None
    low: float | None = None
    globex_high: float | None = None
    globex_low: float | None = None
    opening_bars: int = 0
    phase: str = "building"
    entries: int = 0
    pending_sweep_high: float | None = None
    pending_sweep_low: float | None = None
    consec_closes_above_orb: int = 0
    consec_closes_below_orb: int = 0


class VWAPSweepPullbackStrategy(Strategy):
    name = "VWAP Sweep & Pullback"

    def __init__(
        self,
        opening_range_minutes: int = 15,
        session_start: time = time(9, 30),
        session_end: time = time(16, 0),
        morning_cutoff: time = time(11, 30),
        afternoon_start: time = time(14, 0),
        afternoon_cutoff: time = time(15, 30),
        force_flat_time: time = time(15, 50),
        # Setup A: Liquidity Sweep & Reclaim
        use_sweep_setup: bool = True,
        sweep_min_points: float = 3.0,
        sweep_max_points: float = 8.0,
        sweep_stop_buffer_points: float = 2.0,
        sweep_risk_reward_multiple: float = 2.5,
        # Setup B: VWAP + 21 EMA Trend Pullback
        use_trend_pullback_setup: bool = True,
        ema_period: int = 21,
        adx_period: int = 14,
        adx_threshold: float = 25.0,
        vwap_slope_bars: int = 3,
        trend_stop_points: float = 9.0,
        trend_risk_reward_multiple: float = 3.5,
        # Prop Risk & Dynamic Sizing
        max_risk_dollars: float = 100.0,
        point_value: float = 5.0,
        max_stop_points: float = 20.0,
        min_stop_ticks: int = 4,
        max_entries_per_day: int = 2,
        trade_long: bool = True,
        trade_short: bool = True,
        tick_size: float = 0.25,
        quantity: float | None = None,
        # Exit Controls (Compatible with your backtester's orb_exit_controls)
        use_breakeven: bool = True,
        breakeven_trigger_mode: str = "initial_r",
        breakeven_trigger_value: float = 1.25,
        use_speed_exit: bool = True,
        speed_milestone_mode: str = "initial_r",
        speed_milestone_value: float = 1.25,
        speed_window_minutes: int = 60,
        slow_exit_fraction: float = 0.5,
        use_trailing_stop: bool = True,
        trailing_activation_r: float = 1.5,
        trailing_atr_period: int = 14,
        trailing_atr_multiple: float = 2.0,
        runner_exit_mode: str = "target_or_trail",
    ):
        if opening_range_minutes <= 0:
            raise ValueError("opening_range_minutes must be positive")
        if not session_start < morning_cutoff <= afternoon_start < afternoon_cutoff < force_flat_time <= session_end:
            raise ValueError("Session windows must be ordered inside [session_start, session_end]")
        if not use_sweep_setup and not use_trend_pullback_setup:
            raise ValueError("At least one setup (sweep or trend pullback) must be enabled")
        if not trade_long and not trade_short:
            raise ValueError("At least one trade direction must be enabled")
        if tick_size <= 0 or min_stop_ticks <= 0 or point_value <= 0:
            raise ValueError("Tick and point value settings must be positive")

        self.opening_range_minutes = opening_range_minutes
        self.session_start = session_start
        self.session_end = session_end
        self.morning_cutoff = morning_cutoff
        self.afternoon_start = afternoon_start
        self.afternoon_cutoff = afternoon_cutoff
        self.force_flat_time = force_flat_time

        self.use_sweep_setup = use_sweep_setup
        self.sweep_min_points = sweep_min_points
        self.sweep_max_points = sweep_max_points
        self.sweep_stop_buffer_points = sweep_stop_buffer_points
        self.sweep_risk_reward_multiple = sweep_risk_reward_multiple

        self.use_trend_pullback_setup = use_trend_pullback_setup
        self.ema_period = ema_period
        self.adx_period = adx_period
        self.adx_threshold = adx_threshold
        self.vwap_slope_bars = vwap_slope_bars
        self.trend_stop_points = trend_stop_points
        self.trend_risk_reward_multiple = trend_risk_reward_multiple

        self.max_risk_dollars = max_risk_dollars
        self.point_value = point_value
        self.max_stop_points = max_stop_points
        self.min_stop_ticks = min_stop_ticks
        self.max_entries_per_day = max_entries_per_day
        self.trade_long = trade_long
        self.trade_short = trade_short
        self.tick_size = tick_size
        self.quantity = quantity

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

        self._session: _Session | None = None
        self._vwap: pd.Series | None = None
        self._vwap_slope: pd.Series | None = None
        self._ema5m: pd.Series | None = None
        self._adx5m: pd.Series | None = None
        self._signal_candles: pd.DataFrame | None = None
        self._trailing_atr: pd.Series | None = None

    def on_start(self, data: pd.DataFrame):
        self._session = None
        indexed = data.set_index("timestamp")
        if len(indexed) > 1:
            steps = indexed.index.to_series().diff().dropna()
            if not (steps == pd.Timedelta(minutes=1)).any():
                raise ValueError("VWAPSweepPullbackStrategy requires 1-minute input candles")

        # 1. Calculate Session VWAP (resets at 18:00 ET futures session rollover)
        self._vwap, self._vwap_slope = self._calculate_session_vwap(indexed)

        # 2. Resample completed 5-minute bars (available on the 5th 1-min bar)
        grouped = indexed.resample("5min", label="left", closed="left", origin="start_day")
        bars = grouped.agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"})
        count = grouped["close"].count()
        bars = bars.loc[count.eq(5)].dropna()
        bars.index += pd.Timedelta(minutes=4)
        self._signal_candles = bars

        # 3. 5-Minute 21 EMA
        ema = bars["close"].ewm(span=self.ema_period, adjust=False, min_periods=self.ema_period).mean()
        self._ema5m = ema

        # 4. 5-Minute Wilder's ADX(14) & ATR(14)
        high, low, close = bars["high"], bars["low"], bars["close"]
        prev_close = close.shift(1)
        tr = pd.concat(
            [high - low, (high - prev_close).abs(), (low - prev_close).abs()],
            axis=1,
        ).max(axis=1)
        atr = tr.ewm(alpha=1.0 / self.adx_period, adjust=False, min_periods=self.adx_period).mean()

        plus_dm = high.diff()
        minus_dm = -low.diff()
        plus_dm = pd.Series(np.where((plus_dm > minus_dm) & (plus_dm > 0), plus_dm, 0.0), index=bars.index)
        minus_dm = pd.Series(np.where((minus_dm > plus_dm) & (minus_dm > 0), minus_dm, 0.0), index=bars.index)

        plus_di = 100.0 * (plus_dm.ewm(alpha=1.0 / self.adx_period, adjust=False).mean() / atr)
        minus_di = 100.0 * (minus_dm.ewm(alpha=1.0 / self.adx_period, adjust=False).mean() / atr)
        dx = (100.0 * (plus_di - minus_di).abs() / (plus_di + minus_di)).replace([np.inf, -np.inf], 0.0).fillna(0.0)
        self._adx5m = dx.ewm(alpha=1.0 / self.adx_period, adjust=False, min_periods=self.adx_period).mean()

        if self.use_trailing_stop:
            trail_atr = tr.ewm(
                alpha=1.0 / self.trailing_atr_period,
                adjust=False,
                min_periods=self.trailing_atr_period,
            ).mean()
            self._trailing_atr = trail_atr.reindex(indexed.index, method="ffill")

    def on_bar(self, data: pd.DataFrame, i: int):
        row = data.iloc[i]
        ts = row["timestamp"]

        if self._should_force_flat(data, i):
            return CLOSE

        session = self._get_session(ts)

        # Track Globex Overnight High/Low prior to 09:30 ET
        if not self._is_regular_session(ts):
            if ts.time() >= time(18, 0) or ts.time() < self.session_start:
                h, l = float(row["high"]), float(row["low"])
                session.globex_high = h if session.globex_high is None else max(session.globex_high, h)
                session.globex_low = l if session.globex_low is None else min(session.globex_low, l)
            return NONE

        # Build Opening Range (09:30 -> 09:45 ET)
        if session.phase == "building":
            if ts < session.opening_range_end:
                self._extend_opening_range(session, row)
                return NONE
            self._finalize_opening_range(session)

        if session.phase == "closed" or session.entries >= self.max_entries_per_day:
            session.phase = "closed"
            return NONE

        # Evaluate signals only on completed 5-minute candle closes
        if self._signal_candles is None or ts not in self._signal_candles.index:
            return NONE

        sig_row = self._signal_candles.loc[ts].to_dict()
        sig_row["timestamp"] = ts

        close = float(sig_row["close"])
        open_price = float(sig_row["open"])
        high = float(sig_row["high"])
        low = float(sig_row["low"])

        vwap = self._value(self._vwap, ts)
        vwap_slope = self._value(self._vwap_slope, ts)
        ema = self._value(self._ema5m, ts)
        adx = self._value(self._adx5m, ts)

        if pd.isna(vwap) or pd.isna(ema) or pd.isna(adx):
            return NONE

        # Update consecutive 5-min closes outside ORB (used by Setup B)
        if close > float(session.high):
            session.consec_closes_above_orb += 1
            session.consec_closes_below_orb = 0
        elif close < float(session.low):
            session.consec_closes_below_orb += 1
            session.consec_closes_above_orb = 0
        else:
            session.consec_closes_above_orb = 0
            session.consec_closes_below_orb = 0

        # Track sweep extremes even slightly outside entry windows, but only enter inside windows
        ref_high = max(float(session.high), float(session.globex_high)) if session.globex_high is not None else float(session.high)
        ref_low = min(float(session.low), float(session.globex_low)) if session.globex_low is not None else float(session.low)

        if self.use_sweep_setup:
            up_excess = high - ref_high
            if self.sweep_min_points <= up_excess <= self.sweep_max_points:
                session.pending_sweep_high = high if session.pending_sweep_high is None else max(session.pending_sweep_high, high)
            elif up_excess > self.sweep_max_points:
                # Over-extended breakout invalidates a fade sweep
                session.pending_sweep_high = None

            dn_excess = ref_low - low
            if self.sweep_min_points <= dn_excess <= self.sweep_max_points:
                session.pending_sweep_low = low if session.pending_sweep_low is None else min(session.pending_sweep_low, low)
            elif dn_excess > self.sweep_max_points:
                session.pending_sweep_low = None

        if not self._in_entry_window(ts.time()):
            return NONE

        # ----------------------------------------------------------------------
        # SETUP A: OPENING / GLOBEX LIQUIDITY SWEEP & RECLAIM
        # ----------------------------------------------------------------------
        if self.use_sweep_setup:
            if self.trade_short and session.pending_sweep_high is not None and close < ref_high:
                raw_stop = session.pending_sweep_high + self.sweep_stop_buffer_points
                stop = self._ceil_to_tick(raw_stop)
                stop = max(stop, close + self.min_stop_ticks * self.tick_size)
                session.pending_sweep_high = None
                qty = self._dynamic_quantity(stop - close)
                if qty > 0:
                    return self._entry_intent(
                        session=session,
                        row=sig_row,
                        setup_name="SETUP_A_SWEEP",
                        direction=SELL,
                        stop=stop,
                        rr=self.sweep_risk_reward_multiple,
                        qty=qty,
                        vwap=vwap,
                        ema=ema,
                        adx=adx,
                    )

            if self.trade_long and session.pending_sweep_low is not None and close > ref_low:
                raw_stop = session.pending_sweep_low - self.sweep_stop_buffer_points
                stop = self._floor_to_tick(raw_stop)
                stop = min(stop, close - self.min_stop_ticks * self.tick_size)
                session.pending_sweep_low = None
                qty = self._dynamic_quantity(close - stop)
                if qty > 0:
                    return self._entry_intent(
                        session=session,
                        row=sig_row,
                        setup_name="SETUP_A_SWEEP",
                        direction=BUY,
                        stop=stop,
                        rr=self.sweep_risk_reward_multiple,
                        qty=qty,
                        vwap=vwap,
                        ema=ema,
                        adx=adx,
                    )

        # ----------------------------------------------------------------------
        # SETUP B: INSTITUTIONAL VWAP + 21 EMA TREND PULLBACK
        # ----------------------------------------------------------------------
        if self.use_trend_pullback_setup and adx > self.adx_threshold:
            if self.trade_long and session.consec_closes_above_orb >= 2 and vwap_slope > 0:
                touched_zone = low <= max(vwap, ema)
                bullish_reject = (close > open_price) and (close > ema)
                if touched_zone and bullish_reject:
                    stop = self._floor_to_tick(close - self.trend_stop_points)
                    stop = min(stop, close - self.min_stop_ticks * self.tick_size)
                    qty = self._dynamic_quantity(close - stop)
                    if qty > 0:
                        return self._entry_intent(
                            session=session,
                            row=sig_row,
                            setup_name="SETUP_B_TREND_PULLBACK",
                            direction=BUY,
                            stop=stop,
                            rr=self.trend_risk_reward_multiple,
                            qty=qty,
                            vwap=vwap,
                            ema=ema,
                            adx=adx,
                        )

            if self.trade_short and session.consec_closes_below_orb >= 2 and vwap_slope < 0:
                touched_zone = high >= min(vwap, ema)
                bearish_reject = (close < open_price) and (close < ema)
                if touched_zone and bearish_reject:
                    stop = self._ceil_to_tick(close + self.trend_stop_points)
                    stop = max(stop, close + self.min_stop_ticks * self.tick_size)
                    qty = self._dynamic_quantity(stop - close)
                    if qty > 0:
                        return self._entry_intent(
                            session=session,
                            row=sig_row,
                            setup_name="SETUP_B_TREND_PULLBACK",
                            direction=SELL,
                            stop=stop,
                            rr=self.trend_risk_reward_multiple,
                            qty=qty,
                            vwap=vwap,
                            ema=ema,
                            adx=adx,
                        )

        return NONE

    def _get_session(self, ts: pd.Timestamp) -> _Session:
        # Futures session date rolls over at 18:00 ET
        session_date = (ts + pd.Timedelta(hours=6)).date()
        if self._session is not None and self._session.date == session_date:
            return self._session
        start = pd.Timestamp.combine(session_date, self.session_start)
        if ts.tzinfo is not None:
            start = start.tz_localize(ts.tzinfo)
        self._session = _Session(
            date=session_date,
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
        if session.high is None or session.low is None or session.opening_bars < self.opening_range_minutes:
            session.phase = "closed"
            return
        if float(session.high) - float(session.low) <= 0:
            session.phase = "closed"
            return
        session.phase = "active"

    def _dynamic_quantity(self, stop_distance: float) -> float:
        if self.quantity is not None:
            return float(self.quantity)
        if stop_distance <= 0 or stop_distance > self.max_stop_points:
            return 0.0
        risk_per_contract = stop_distance * self.point_value
        if risk_per_contract * 2 <= self.max_risk_dollars:
            return 2.0
        if risk_per_contract <= self.max_risk_dollars:
            return 1.0
        return 0.0

    def _entry_intent(self, session: _Session, row, setup_name: str, direction, stop: float, rr: float, qty: float, vwap: float, ema: float, adx: float):
        session.entries += 1
        if session.entries >= self.max_entries_per_day:
            session.phase = "closed"

        metadata = {
            "setup": setup_name,
            "signal_time": row["timestamp"],
            "or_high": float(session.high),
            "or_low": float(session.low),
            "globex_high": float(session.globex_high) if session.globex_high is not None else None,
            "globex_low": float(session.globex_low) if session.globex_low is not None else None,
            "vwap": float(vwap),
            "ema21_5m": float(ema),
            "adx14_5m": float(adx),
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

        return OrderIntent(
            direction,
            stop_loss=float(stop),
            risk_reward=float(rr),
            quantity=float(qty),
            metadata=metadata,
        )

    def _calculate_session_vwap(self, data: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
        index = data.index
        session_dates = (index + pd.Timedelta(hours=6)).date
        typical = (data["high"] + data["low"] + data["close"]) / 3.0
        pv = typical * data["volume"]
        cumulative_pv = pv.groupby(session_dates).cumsum()
        cumulative_volume = data["volume"].groupby(session_dates).cumsum()
        vwap = cumulative_pv / cumulative_volume.replace(0, pd.NA)
        vwap_slope = vwap.diff(self.vwap_slope_bars * 5)
        return vwap, vwap_slope

    def _in_entry_window(self, t: time) -> bool:
        morning = self.morning_cutoff > t >= (
            pd.Timestamp.combine(pd.Timestamp.today().date(), self.session_start)
            + pd.Timedelta(minutes=self.opening_range_minutes)
        ).time()
        afternoon = self.afternoon_start <= t < self.afternoon_cutoff
        return morning or afternoon

    def _should_force_flat(self, data: pd.DataFrame, i: int) -> bool:
        ts = data.iloc[i]["timestamp"]
        if self.force_flat_time <= ts.time() < self.session_end:
            return True
        if i + 1 >= len(data):
            return False
        next_ts = data.iloc[i + 1]["timestamp"]
        return next_ts.date() == ts.date() and ts.time() < self.force_flat_time <= next_ts.time()

    def _is_regular_session(self, ts: pd.Timestamp) -> bool:
        return self.session_start <= ts.time() < self.session_end

    @staticmethod
    def _value(series: pd.Series | None, ts: pd.Timestamp) -> float:
        if series is None or ts not in series.index:
            return float("nan")
        return float(series.loc[ts])

    def _floor_to_tick(self, price: float) -> float:
        return floor(price / self.tick_size) * self.tick_size

    def _ceil_to_tick(self, price: float) -> float:
        return ceil(price / self.tick_size) * self.tick_size
