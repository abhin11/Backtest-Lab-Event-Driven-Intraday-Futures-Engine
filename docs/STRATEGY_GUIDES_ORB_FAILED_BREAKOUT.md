# ORB VWAP Failed Breakout

Select `orb_failed_breakout` in the dashboard or use `configs/orb_failed_breakout.yaml`. This is a separate version of `orb_vwap`. Until a breakout fails, it calls the existing ORB VWAP strategy and uses the same OR construction, filters, retest, stop, target, time window and daily limits.

## Baseline configuration

- 1-minute MES data, New York time; opening range 09:30–09:45 ET.
- Two fixed contracts, maximum one entry per day, 10-point fixed stop, 2R target. The target distance remains `2 × max(10 points, algorithmic stop distance)`. Stops and targets are calculated from the next candle's actual entry fill. Retest tolerance is four ticks (1 point), matching the latest tested ORB variant.
- VWAP, adaptive OR and EMA-slope filters off. EMA, breakout buffer and directional retest-close filters on. Zero commission and slippage for research comparison.

## After a failed breakout

A long OR breakout fails when a later completed 1-minute candle closes below OR high. A short OR breakout fails when a later candle closes above OR low. The pending OR retest is cancelled. OR high and low remain fixed and both directions remain available.

1. **Immediate recovery:** On the first completed candle after failure, a close above the failed long breakout's highest high (or below the failed short breakout's lowest low) signals a same-direction entry at the next candle's open. The usual enabled directional filters still apply.
2. **Consolidation:** The first `consolidation_bars` completed candles after the failure define a small range (default three). From the following candle onward, a close above both its high and OR high signals a long; a close below both its low and OR low signals a short. Enter at the next candle's open. The range is fixed after those three candles.
3. **Early opposite OR breakout:** If price closes beyond the opposite OR boundary before the consolidation range is ready, the existing ORB breakout and retest path handles it.

For consolidation entries, the structural stop is one tick beyond the consolidation range. When fixed-point stops are enabled, a next-open fill is rejected if the structural stop would lie beyond the fixed stop. This prevents a 10-point stop sitting inside the consolidation range. The fixed stop remains the actual stop. OR low/high and the RTH day low/high at signal time are recorded for analysis; they do not automatically block trades or move targets.

The trade record contains `entry_setup` (`orb_retest`, `failed_breakout_recovery`, or `failed_breakout_consolidation`) and, for consolidation entries, the range and OR/day levels. Signed distances from the entry to the relevant OR boundary and day extreme are recorded. Positive distances mean the level lies ahead of the entry; `*_before_target` flags whether it lies between the entry and target. These fields are observational and never veto an entry. The entry log also contains these levels and any rejected entry appears in the halt log.

**Example:** OR high 5,000, OR low 4,976. Price closes above 5,000, then below it. The next three candles span 4,977–4,980. A later candle closes below 4,976 and 4,977; a short is signalled for the next open. OR low is recorded as a possible support level, but does not disqualify the trade. A 10-point fixed stop and 2R target imply at least 20 target points. The actual target can be farther if the algorithmic stop is farther away.

Changing `use_recovery_entry` or `use_consolidation_entry` in `strategy.filters` switches either new entry path independently. The original ORB filter switches remain available. No regime classification or monthly winner selection is used for entry decisions.

## Configuration reference

The inherited ORB VWAP settings have the same meaning as in the [original guide](STRATEGY_GUIDES_ORB_VWAP.md). Parameters: `opening_range_minutes`, `session_start`, `session_end`, `entry_cutoff`, `force_flat_time`, `ema_period`, `ema_slope_bars`, `or_lookback_sessions`, `min_or_percentile`, `max_or_percentile`, `breakout_buffer_ticks`, `retest_tolerance_ticks`, `breakout_expiry_minutes`, `stop_buffer_ticks`, `min_stop_ticks`, `risk_reward_multiple`, `fixed_stop_points`, `max_entries_per_day`, `trade_long`, `trade_short`, `tick_size`. The new `consolidation_bars` parameter sets the number of completed candles in the frozen range.

Independent filters: `use_adaptive_or_filter`, `use_vwap_filter`, `use_ema_filter`, `use_ema_slope_filter`, `use_breakout_buffer_filter`, `use_retest_filter`, `use_directional_retest_close_filter`, `use_breakout_expiry_filter`, `use_midpoint_invalidation_filter`, `use_fixed_point_stop`, `use_recovery_entry`, `use_consolidation_entry`.
# Optional inherited ORB VWAP controls

This strategy also inherits the optional ORB VWAP controls: `signal_timeframe_minutes`, `breakeven_trigger_mode`, `breakeven_trigger_value`, `speed_milestone_mode`, `speed_milestone_value`, `speed_window_minutes`, `slow_exit_fraction`, `trailing_activation_r`, `trailing_atr_period`, `trailing_atr_multiple`, and `runner_exit_mode`. The independent switches are `use_breakeven`, `use_speed_exit`, and `use_trailing_stop`; all default OFF. See [the ORB VWAP guide](STRATEGY_GUIDES_ORB_VWAP.md) for precise examples and execution timing. The inherited signal timeframe applies to normal ORB signals. Failed-breakout recovery and consolidation signals retain their original one-minute logic.
