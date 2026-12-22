from __future__ import annotations

"""Opening-range breakout, confirmation, and retest strategy."""

from dataclasses import dataclass
from datetime import time
from typing import Literal

import pandas as pd

from backtester.strategy import BUY, CLOSE, NONE, SELL, OrderIntent, Strategy


Side = Literal["long", "short"]


@dataclass
class _SessionState:
    date: object
    start: pd.Timestamp
    opening_range_end: pd.Timestamp
    high: float | None = None
    low: float | None = None
    phase: str = "building"
    breakout_side: Side | None = None
    confirmation_count: int = 0
    retest_deadline: pd.Timestamp | None = None
    entries: int = 0


class OpeningRangeBreakoutRetestStrategy(Strategy):
    """
    Opening range breakout strategy with confirmation and retest entry.

    The strategy uses only completed bars through the current index. A detected
    setup on bar i is submitted to the engine for execution at bar i+1 open.
    """

    name = "ORB 30m Breakout Retest"

    def __init__(
        self,
        opening_range_minutes: int = 30,
        session_start: time = time(9, 30),
        session_end: time = time(16, 0),
        confirmation_bars: int = 1,
        retest_timeout_minutes: int = 90,
        retest_tolerance: float = 0.0,
        stop_buffer: float = 0.0,
        target_range_multiple: float | None = None,
        risk_reward_multiple: float | None = 2.0,
        min_opening_range: float | None = None,
        max_opening_range: float | None = None,
        max_entries_per_day: int = 1,
        trade_long: bool = False,
        trade_short: bool = True,
        no_new_entries_after: time | None = time(15, 30),
        close_time: time | None = time(15, 55),
        quantity: float | None = None,
        use_confirmation_filter: bool = True,
        use_retest_filter: bool = True,
        use_entry_cutoff_filter: bool = True,
        use_opening_range_filter: bool = True,
    ):
        if opening_range_minutes <= 0:
            raise ValueError("opening_range_minutes must be positive")
        if confirmation_bars < 0:
            raise ValueError("confirmation_bars cannot be negative")
        if retest_timeout_minutes <= 0:
            raise ValueError("retest_timeout_minutes must be positive")
        if target_range_multiple is not None and target_range_multiple <= 0:
            raise ValueError("target_range_multiple must be positive")
        if risk_reward_multiple is not None and risk_reward_multiple <= 0:
            raise ValueError("risk_reward_multiple must be positive")
        if target_range_multiple is None and risk_reward_multiple is None:
            raise ValueError("Provide target_range_multiple or risk_reward_multiple")
        if max_entries_per_day <= 0:
            raise ValueError("max_entries_per_day must be positive")
        if min_opening_range is not None and min_opening_range <= 0:
            raise ValueError("min_opening_range must be positive")
        if max_opening_range is not None and max_opening_range <= 0:
            raise ValueError("max_opening_range must be positive")
        if not trade_long and not trade_short:
            raise ValueError("At least one of trade_long or trade_short must be enabled")
        if session_start >= session_end:
            raise ValueError("session_start must be before session_end")
        if no_new_entries_after is not None and not (session_start <= no_new_entries_after <= session_end):
            raise ValueError("no_new_entries_after must be inside the trading session")
        if close_time is not None and not (session_start <= close_time <= session_end):
            raise ValueError("close_time must be inside the trading session")

        self.opening_range_minutes = opening_range_minutes
        self.session_start = session_start
        self.session_end = session_end
        self.confirmation_bars = confirmation_bars
        self.retest_timeout_minutes = retest_timeout_minutes
        self.retest_tolerance = retest_tolerance
        self.stop_buffer = stop_buffer
        self.target_range_multiple = target_range_multiple
        self.risk_reward_multiple = risk_reward_multiple
        self.min_opening_range = min_opening_range
        self.max_opening_range = max_opening_range
        self.max_entries_per_day = max_entries_per_day
        self.trade_long = trade_long
        self.trade_short = trade_short
        self.no_new_entries_after = no_new_entries_after
        self.close_time = close_time
        self.quantity = quantity
        self.use_confirmation_filter = use_confirmation_filter
        self.use_retest_filter = use_retest_filter
        self.use_entry_cutoff_filter = use_entry_cutoff_filter
        self.use_opening_range_filter = use_opening_range_filter
        self._session: _SessionState | None = None

    def on_start(self, data):
        self._session = None

    def on_bar(self, data, i):
        row = data.iloc[i]
        ts = row["timestamp"]

        if not self._is_regular_session(ts):
            return CLOSE

        session = self._get_session(ts)

        if self.close_time is not None and ts.time() >= self.close_time:
            session.phase = "closed"
            return CLOSE

        if self.use_entry_cutoff_filter and self.no_new_entries_after is not None and ts.time() >= self.no_new_entries_after:
            return NONE

        if session.phase == "building":
            if ts < session.opening_range_end:
                self._extend_opening_range(session, row)
                return NONE
            if session.high is None or session.low is None:
                return NONE
            session.phase = "waiting_breakout"

        if session.phase == "waiting_breakout":
            if self.use_opening_range_filter and not self._opening_range_is_tradeable(session):
                session.phase = "closed"
                return NONE

            close = float(row["close"])
            if self.trade_long and close > session.high:
                self._start_confirmation(session, "long", ts)
                if not self.use_confirmation_filter and not self.use_retest_filter:
                    return self._retest_signal(session, row)
            elif self.trade_short and close < session.low:
                self._start_confirmation(session, "short", ts)
                if not self.use_confirmation_filter and not self.use_retest_filter:
                    return self._retest_signal(session, row)
            return NONE

        if session.phase == "confirming":
            if self._confirmation_still_valid(session, row):
                session.confirmation_count += 1
                if session.confirmation_count >= self.confirmation_bars:
                    session.phase = "waiting_retest"
                    session.retest_deadline = ts + pd.Timedelta(
                        minutes=self.retest_timeout_minutes
                    )
                    if not self.use_retest_filter:
                        return self._retest_signal(session, row)
            else:
                session.phase = "waiting_breakout"
                session.breakout_side = None
                session.confirmation_count = 0
            return NONE

        if session.phase == "waiting_retest":
            if session.retest_deadline is not None and ts > session.retest_deadline:
                session.phase = "closed"
                return NONE
            return self._retest_signal(session, row)

        return NONE

    def _get_session(self, ts: pd.Timestamp) -> _SessionState:
        session_date = ts.date()
        if self._session is not None and self._session.date == session_date:
            return self._session

        session_start = self._session_start_timestamp(ts)

        self._session = _SessionState(
            date=session_date,
            start=session_start,
            opening_range_end=session_start + pd.Timedelta(minutes=self.opening_range_minutes),
        )
        return self._session

    def _is_regular_session(self, ts: pd.Timestamp) -> bool:
        current_time = ts.time()
        return self.session_start <= current_time < self.session_end

    def _session_start_timestamp(self, ts: pd.Timestamp) -> pd.Timestamp:
        session_start = pd.Timestamp.combine(ts.date(), self.session_start)
        if ts.tzinfo is not None:
            session_start = session_start.tz_localize(ts.tzinfo)
        return session_start

    def _extend_opening_range(self, session: _SessionState, row: pd.Series) -> None:
        high = float(row["high"])
        low = float(row["low"])
        session.high = high if session.high is None else max(session.high, high)
        session.low = low if session.low is None else min(session.low, low)

    def _opening_range_is_tradeable(self, session: _SessionState) -> bool:
        opening_range = self._range(session)
        if self.min_opening_range is not None and opening_range < self.min_opening_range:
            return False
        if self.max_opening_range is not None and opening_range > self.max_opening_range:
            return False
        return True

    def _start_confirmation(
        self, session: _SessionState, side: Side, ts: pd.Timestamp
    ) -> None:
        session.breakout_side = side
        session.confirmation_count = 0
        if not self.use_confirmation_filter or self.confirmation_bars == 0:
            session.phase = "waiting_retest"
            session.retest_deadline = ts + pd.Timedelta(minutes=self.retest_timeout_minutes)
        else:
            session.phase = "confirming"

    def _confirmation_still_valid(
        self, session: _SessionState, row: pd.Series
    ) -> bool:
        close = float(row["close"])
        if session.breakout_side == "long":
            return close > float(session.high)
        if session.breakout_side == "short":
            return close < float(session.low)
        return False

    def _retest_signal(self, session: _SessionState, row: pd.Series):
        if session.entries >= self.max_entries_per_day:
            session.phase = "closed"
            return NONE

        opening_range = self._range(session)
        close = float(row["close"])
        high = float(row["high"])
        low = float(row["low"])

        if session.breakout_side == "long":
            retested = (not self.use_retest_filter) or low <= float(session.high) + self.retest_tolerance
            reclaimed = close > float(session.high)
            if retested and reclaimed:
                session.entries += 1
                session.phase = "entered"
                stop = float(session.low) - self.stop_buffer
                target = (
                    float(session.high) + opening_range * self.target_range_multiple
                    if self.target_range_multiple is not None
                    else None
                )
                risk_reward = self.risk_reward_multiple if target is None else None
                return OrderIntent(
                    BUY,
                    stop_loss=stop,
                    take_profit=target,
                    quantity=self.quantity,
                    risk_reward=risk_reward,
                    metadata={
                        "signal_time": row["timestamp"],
                        "or_high": float(session.high),
                        "or_low": float(session.low),
                        "or_range": opening_range,
                    },
                )

        if session.breakout_side == "short":
            retested = (not self.use_retest_filter) or high >= float(session.low) - self.retest_tolerance
            rejected = close < float(session.low)
            if retested and rejected:
                session.entries += 1
                session.phase = "entered"
                stop = float(session.high) + self.stop_buffer
                target = (
                    float(session.low) - opening_range * self.target_range_multiple
                    if self.target_range_multiple is not None
                    else None
                )
                risk_reward = self.risk_reward_multiple if target is None else None
                return OrderIntent(
                    SELL,
                    stop_loss=stop,
                    take_profit=target,
                    quantity=self.quantity,
                    risk_reward=risk_reward,
                    metadata={
                        "signal_time": row["timestamp"],
                        "or_high": float(session.high),
                        "or_low": float(session.low),
                        "or_range": opening_range,
                    },
                )

        return NONE

    def _range(self, session: _SessionState) -> float:
        if session.high is None or session.low is None:
            raise ValueError("Opening range is not complete")
        return float(session.high) - float(session.low)
