from __future__ import annotations

"""Analysis-only opening-session regime measurements."""

from datetime import time

import numpy as np
import pandas as pd

from backtester.strategy import NONE, Strategy


class OpeningRegimeAnalyzerStrategy(Strategy):
    """Measure the completed opening regime without ever placing an order."""

    name = "Opening Market Regime Analyzer"

    def __init__(
        self,
        session_start: time = time(9, 30),
        classification_time: time = time(10, 0),
        session_end: time = time(16, 0),
        history_sessions: int = 20,
        or_expansion_threshold: float = 1.10,
        exceptional_or_threshold: float = 1.20,
        directional_efficiency_threshold: float = 0.55,
        choppy_efficiency_threshold: float = 0.30,
        rvol_threshold: float = 1.10,
        vwap_slope_trend_threshold: float = 0.25,
        vwap_slope_flat_threshold: float = 0.10,
        close_location_high: float = 0.80,
        close_location_low: float = 0.20,
        directional_crossings_max: int = 1,
        choppy_crossings_min: int = 3,
        directional_score_min: int = 4,
        atr_period: int = 14,
        use_or_expansion_score: bool = True,
        use_efficiency_score: bool = True,
        use_rvol_score: bool = True,
        use_vwap_slope_score: bool = True,
        use_close_location_score: bool = True,
        use_vwap_crossings_score: bool = True,
        use_mean_efficiency_filter: bool = True,
        use_mean_vwap_slope_filter: bool = True,
        use_mean_crossings_filter: bool = True,
        use_volatile_chop_override: bool = True,
    ):
        if not session_start < classification_time < session_end:
            raise ValueError("Classification time must be inside the session")
        if history_sessions < 2 or atr_period < 2:
            raise ValueError("History and ATR periods must be at least 2")
        if not 0 <= close_location_low < close_location_high <= 1:
            raise ValueError("Close-location thresholds must satisfy 0 <= low < high <= 1")
        self.session_start = session_start
        self.classification_time = classification_time
        self.session_end = session_end
        self.history_sessions = history_sessions
        self.or_expansion_threshold = or_expansion_threshold
        self.exceptional_or_threshold = exceptional_or_threshold
        self.directional_efficiency_threshold = directional_efficiency_threshold
        self.choppy_efficiency_threshold = choppy_efficiency_threshold
        self.rvol_threshold = rvol_threshold
        self.vwap_slope_trend_threshold = vwap_slope_trend_threshold
        self.vwap_slope_flat_threshold = vwap_slope_flat_threshold
        self.close_location_high = close_location_high
        self.close_location_low = close_location_low
        self.directional_crossings_max = directional_crossings_max
        self.choppy_crossings_min = choppy_crossings_min
        self.directional_score_min = directional_score_min
        self.atr_period = atr_period
        self.use_or_expansion_score = use_or_expansion_score
        self.use_efficiency_score = use_efficiency_score
        self.use_rvol_score = use_rvol_score
        self.use_vwap_slope_score = use_vwap_slope_score
        self.use_close_location_score = use_close_location_score
        self.use_vwap_crossings_score = use_vwap_crossings_score
        self.use_mean_efficiency_filter = use_mean_efficiency_filter
        self.use_mean_vwap_slope_filter = use_mean_vwap_slope_filter
        self.use_mean_crossings_filter = use_mean_crossings_filter
        self.use_volatile_chop_override = use_volatile_chop_override
        self.regime_log: list[dict] = []

    def on_start(self, data: pd.DataFrame):
        interval = data["timestamp"].diff().dropna().mode()
        if interval.empty or interval.iloc[0] != pd.Timedelta(minutes=1):
            raise ValueError("Opening Market Regime Analyzer requires 1-minute input data")
        self.regime_log = list(self._calculate_regimes(data).values())

    def on_bar(self, data: pd.DataFrame, i: int):
        # Analysis only: this component can never create an order.
        return NONE

    def _calculate_regimes(self, data: pd.DataFrame) -> dict[object, dict]:
        frame = data.set_index("timestamp")
        atr = self._five_minute_atr(frame)
        or_history: list[float] = []
        volume_history: list[float] = []
        regimes: dict[object, dict] = {}

        # Group once instead of rebuilding a full-frame date mask for every
        # session. This preserves the chronological calculations while making
        # multi-year minute data scale linearly with the number of rows.
        for session_date, day in frame.groupby(frame.index.date, sort=True):
            opening = day[(day.index.time >= self.session_start) & (day.index.time < self.classification_time)]
            if len(opening) < 30:
                continue
            opening = opening.iloc[:30]
            or_high = float(opening["high"].max())
            or_low = float(opening["low"].min())
            or_size = or_high - or_low
            opening_volume = float(opening["volume"].sum())
            prior_or = or_history[-self.history_sessions:]
            prior_volume = volume_history[-self.history_sessions:]
            ready = len(prior_or) == self.history_sessions and len(prior_volume) == self.history_sessions
            median_or = float(np.median(prior_or)) if ready else np.nan
            median_volume = float(np.median(prior_volume)) if ready else np.nan
            or_expansion = or_size / median_or if ready and median_or > 0 else np.nan
            opening_rvol = opening_volume / median_volume if ready and median_volume > 0 else np.nan

            path = pd.concat([pd.Series([float(opening.iloc[0]["open"])]), opening["close"].reset_index(drop=True)])
            travelled = float(path.diff().abs().sum())
            displacement = abs(float(opening.iloc[-1]["close"]) - float(opening.iloc[0]["open"]))
            efficiency = displacement / travelled if travelled > 0 else 0.0
            close_location = ((float(opening.iloc[-1]["close"]) - or_low) / or_size) if or_size > 0 else 0.5
            vwap, crossings = self._opening_vwap_and_crossings(opening)
            vwap_0945 = float(vwap.iloc[14])
            vwap_1000 = float(vwap.iloc[-1])
            atr_value = atr.get(session_date, np.nan)
            slope_score = abs(vwap_1000 - vwap_0945) / atr_value if pd.notna(atr_value) and atr_value > 0 else np.nan

            raw_conditions = {
                "or_expansion_pass": pd.notna(or_expansion) and or_expansion >= self.or_expansion_threshold,
                "efficiency_pass": efficiency >= self.directional_efficiency_threshold,
                "rvol_pass": pd.notna(opening_rvol) and opening_rvol >= self.rvol_threshold,
                "vwap_slope_pass": pd.notna(slope_score) and slope_score >= self.vwap_slope_trend_threshold,
                "close_location_pass": close_location >= self.close_location_high or close_location <= self.close_location_low,
                "vwap_crossings_pass": crossings <= self.directional_crossings_max,
            }
            enabled = {
                "or_expansion_pass": self.use_or_expansion_score,
                "efficiency_pass": self.use_efficiency_score,
                "rvol_pass": self.use_rvol_score,
                "vwap_slope_pass": self.use_vwap_slope_score,
                "close_location_pass": self.use_close_location_score,
                "vwap_crossings_pass": self.use_vwap_crossings_score,
            }
            enabled_count = sum(enabled.values())
            directional_score = sum(raw_conditions[key] for key in raw_conditions if enabled[key])
            required_score = min(self.directional_score_min, enabled_count)
            volatile_chop = (
                self.use_volatile_chop_override
                and pd.notna(or_expansion)
                and or_expansion >= self.exceptional_or_threshold
                and efficiency <= self.choppy_efficiency_threshold
            )
            mean_reverting = (
                directional_score <= 2
                and (not self.use_mean_efficiency_filter or efficiency <= self.choppy_efficiency_threshold)
                and (not self.use_mean_vwap_slope_filter or (pd.notna(slope_score) and slope_score <= self.vwap_slope_flat_threshold))
                and (not self.use_mean_crossings_filter or crossings >= self.choppy_crossings_min)
            )

            if not ready:
                regime, interpretation = "history_warmup", "Insufficient prior sessions"
            elif volatile_chop:
                regime, interpretation = "high_volatility_chop", "High volatility, low directionality"
            elif enabled_count > 0 and directional_score >= required_score:
                regime, interpretation = "directional_expansion", "Strong directional opening"
            elif mean_reverting:
                regime, interpretation = "quiet_rotation", "Low directional efficiency and flat VWAP"
            elif pd.notna(or_expansion) and or_expansion < self.or_expansion_threshold and efficiency >= self.directional_efficiency_threshold:
                regime, interpretation = "low_volatility_directional", "Directional without volatility expansion"
            else:
                regime, interpretation = "mixed", "No clear regime"

            regimes[session_date] = {
                "analysis_time": opening.index[-1] + pd.Timedelta(minutes=1),
                "date": session_date,
                "regime": regime,
                "interpretation": interpretation,
                "directional_score": int(directional_score),
                "enabled_score_factors": int(enabled_count),
                "required_directional_score": int(required_score),
                "or_high": or_high,
                "or_low": or_low,
                "or_size": or_size,
                "median_prior_or": median_or,
                "or_expansion": or_expansion,
                "opening_displacement": displacement,
                "opening_path_travel": travelled,
                "efficiency": efficiency,
                "opening_volume": opening_volume,
                "median_prior_volume": median_volume,
                "opening_rvol": opening_rvol,
                "vwap_0945": vwap_0945,
                "vwap_1000": vwap_1000,
                "atr_5m_14": atr_value,
                "vwap_slope_score": slope_score,
                "close_location": close_location,
                "vwap_crossings": crossings,
                **raw_conditions,
                "volatile_chop_flag": bool(volatile_chop),
                "mean_reversion_flag": bool(mean_reverting),
            }
            or_history.append(or_size)
            volume_history.append(opening_volume)
        return regimes

    def _five_minute_atr(self, frame: pd.DataFrame) -> dict[object, float]:
        rth = frame[(frame.index.time >= self.session_start) & (frame.index.time < self.session_end)]
        bars = rth.resample("5min", label="left", closed="left").agg({
            "open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum",
        }).dropna()
        previous_close = bars["close"].shift(1)
        true_range = pd.concat([
            bars["high"] - bars["low"],
            (bars["high"] - previous_close).abs(),
            (bars["low"] - previous_close).abs(),
        ], axis=1).max(axis=1)
        atr = true_range.ewm(alpha=1 / self.atr_period, min_periods=self.atr_period, adjust=False).mean()
        opening_atr = atr[atr.index.time < self.classification_time]
        return opening_atr.groupby(opening_atr.index.date).last().to_dict()

    @staticmethod
    def _opening_vwap_and_crossings(opening: pd.DataFrame):
        typical = (opening["high"] + opening["low"] + opening["close"]) / 3.0
        cumulative_volume = opening["volume"].cumsum().replace(0, np.nan)
        vwap = (typical * opening["volume"]).cumsum() / cumulative_volume
        side = np.sign(opening["close"] - vwap).replace(0, np.nan).ffill().fillna(0)
        crossings = int((side.diff().abs() == 2).sum())
        return vwap, crossings
