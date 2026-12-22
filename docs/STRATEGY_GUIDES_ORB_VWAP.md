# ORB VWAP Trend

This guide describes `orb_vwap`, the opening-range strategy with independently switchable adaptive-range, VWAP, EMA, slope, breakout-buffer, retest, expiry and midpoint conditions. The current defaults match the validated NinjaTrader run: EMA slope, breakout expiry and midpoint invalidation are OFF; the remaining signal filters are ON.

NinjaTrader text exports are treated as bar-close stamped. The loader subtracts one source interval before session grouping, so a raw 09:31 timestamp becomes the 09:30–09:31 bar. This timestamp conversion was required to reproduce NinjaTrader's opening range and trade sequence exactly.

## 1. Opening range and adaptive size check

From `session_start` for `opening_range_minutes`, the strategy records OR high and low. With 09:30 and 30 minutes, the 09:30–09:59 bars build the range, finalized at 10:00. Example: high 5,010, low 5,000, midpoint 5,005, size 10 points.

When adaptive OR filtering is on, today's range is compared with quantiles of prior sessions and the code waits until the configured lookback is available. If the historical allowed band is 5–18 points, today's 10-point range passes; 3 and 20 points fail. Turning this filter off does not disable other rules.

## 2. VWAP, EMA and slope filters

RTH VWAP accumulates typical price `(high + low + close)/3` weighted by volume from the regular-session start. The trend EMA uses completed 15-minute bars. A long bias requires price above each enabled VWAP/EMA check; shorts require price below both. EMA slope remains available as an optional filter but defaults OFF for Ninja parity.

Example: close 5,012, VWAP 5,008, EMA 5,009, and rising EMA passes the long bias. Turning off only the slope filter still requires the close to remain above VWAP and EMA.

## 3. Breakout and retest

A completed close must break the OR boundary, plus/minus `breakout_buffer_ticks × tick_size` if that filter is enabled. Then the strategy waits for a retest within `retest_tolerance_ticks × tick_size`.

- Long: low <= OR high + tolerance, then close > OR high.
- Short: high >= OR low − tolerance, then close < OR low.
- Directional-close filter: long candle closes above its open; short closes below its open.
- Midpoint invalidation is optional and defaults OFF for Ninja parity.
- Breakout expiry is optional and defaults OFF, allowing the setup to wait for a later retest until the 15:30 entry cutoff.

Example: MES tick size 0.25, tolerance 1 tick, OR high 5,010. After breakout, a candle low at 5,010.25 and close 5,010.75 qualifies as a boundary touch/reclaim. If it opened at 5,011, the directional-close rule fails. If retest is disabled, the strategy may signal on the breakout instead.

## 4. Stop and target

For a long, raw stop is the lower of OR midpoint and signal candle low minus stop buffer; it is rounded down to tick, then compared with the minimum-distance constraint. For a short, use the higher of midpoint and signal high plus buffer, round up, then apply the corresponding minimum-distance constraint. Target is calculated from the actual engine fill and stop using `risk_reward_multiple`.

Example long: OR 5,000–5,010, midpoint 5,005; tick 0.25; buffer 1 tick; signal low 5,010.25 and close 5,010.75.

1. Candle-based candidate = 5,010.25 − 0.25 = 5,010.00.
2. Lower of 5,010.00 and midpoint 5,005 is 5,005.
3. Rounded down to a 0.25 tick, stop remains 5,005.
4. Minimum distance is 4 ticks = 1 point. Close minus 1 is 5,009.75; the code keeps the lower stop, 5,005.
5. If next-bar fill is 5,011, risk distance = 6 points. At R=1.5 target = 5,020.

The midpoint can therefore make the stop much wider than the minimum. The minimum is not a fixed stop size.

### Optional fixed-point stop

`use_fixed_point_stop` adds a second stop mode without removing the original calculation. When disabled, the strategy behaves as before. When enabled, the actual stop is exactly `fixed_stop_points` from the next-bar fill. The original midpoint/retest stop is still calculated and is used to protect the intended target distance.

The target distance is:

`max(fixed_stop_points, distance from fill to original stop) × risk_reward_multiple`

Example: long fill is 5,000, fixed stop is 7 points, original calculated stop is 4,995 (5 points away), and R is 2.5. Actual stop = 4,993. Fixed target distance = 7 × 2.5 = 17.5; original target distance = 5 × 2.5 = 12.5. The larger distance is 17.5, so target = 5,017.50.

If the original stop is 4,990 (10 points away), the actual stop remains 4,993, but target uses `max(7, 10) × 2.5 = 25` points, giving a target of 5,025. This deliberately makes the target at least as ambitious as both methods. It can create a realized target reward larger than 2.5 times the actual fixed-stop risk.

YAML example:

```yaml
strategy:
  name: orb_vwap
  parameters:
    fixed_stop_points: 7
    risk_reward_multiple: 2.5
  filters:
    use_fixed_point_stop: true
```

## 5. Entry, costs and sizing

The signal is formed after a completed bar and filled at the following bar open. Ninja-parity defaults allow up to two entries per session, block new entries at 15:30 ET, and request a close at 15:55 ET. The engine executes that close on the next available open. End-of-data liquidation is a separate engine setting.

MES example: tick = 0.25 index points and point multiplier = $5, so one tick is $1.25/contract. With a 6-point stop, one MES contract risks $30 before costs. A $62.50 budget permits 2 whole contracts after flooring. If the allowed risk is less than one contract's stop risk, the engine can skip the trade.

## 6. Short trade example

OR is 5,000–5,010. Price breaks below the buffered OR low with bearish enabled filters. A later candle has high 5,000.25 and closes at 4,999.25, confirming the retest. Suppose the stop is 5,005 and next-bar fill is 4,999. At R=1.5, distance is 6 and target is 4,990. One MES contract earns gross `(4,999 − 4,990) × $5 = $45` before costs. A different next-bar open changes the distance and target.

## 7. Metrics

Net profit sums net trade P&L; win rate is positive trades / completed trades; profit factor is winning P&L / absolute losing P&L; expectancy is average net P&L per trade; drawdown is peak-to-trough decline. Sharpe and Sortino are unstable on short samples. A frictionless 1.5R winner / 1R loser has a 40% breakeven win rate, but gaps, fees, slippage, stop/target ordering and early exits change realized R. A configured target multiple is not a guarantee of realized profit per winner.

## 8. Configuration reference

| Parameter | Default | Meaning and tuning effect |
|---|---:|---|
| `session_start` / `session_end` | `09:30` / `16:00` | Exchange-local RTH boundaries used by OR and VWAP. |
| `opening_range_minutes` | `30` | OR duration. |
| `entry_cutoff` / `force_flat_time` | `15:30` / `15:55` | Last entry time and forced-close request time. |
| `ema_period` | `50` | Number of completed 15-minute closes in the EMA. |
| `ema_slope_bars` | `4` | Completed 15-minute EMA bars compared for slope. |
| `or_lookback_sessions` | `20` | Prior OR sizes used by adaptive quantiles. |
| `min_or_percentile` / `max_or_percentile` | `0.20` / `0.95` | Allowed adaptive OR-size band. |
| `breakout_buffer_ticks` | `1` | Ticks beyond OR required by breakout. |
| `retest_tolerance_ticks` | `1` | Boundary-touch allowance in ticks. |
| `breakout_expiry_minutes` | `45` | Retest deadline when its filter is enabled. |
| `stop_buffer_ticks` | `1` | Padding beyond the signal candle for the original stop. |
| `min_stop_ticks` | `4` | Minimum original stop distance from signal close. |
| `risk_reward_multiple` | `1.0` | Target multiple; experiment YAML commonly overrides this, for example to 2.5. |
| `fixed_stop_points` | `7.0` | Actual fixed stop distance when its switch is ON. Points are price units, not candles. |
| `signal_timeframe_minutes` | `1` | Completed 1- or 5-minute candle for both breakout and retest; the OR remains fixed by clock time and execution uses the next 1-minute open. Requires 1-minute input. |
| `breakeven_trigger_mode` / `breakeven_trigger_value` | `target_fraction` / `0.5` | Trigger at half the actual target distance, or choose `initial_r` and a multiple of original entry-to-stop distance. |
| `speed_milestone_mode` / `speed_milestone_value` | `points` / `15` | Favorable price milestone in points or original R. |
| `speed_window_minutes` / `slow_exit_fraction` | `30` / `0.5` | If the milestone is first reached after 30 minutes, exit the configured fraction at the next 1-minute open. With whole MES contracts, the fraction rounds down; one-contract positions cannot be split. A fraction of 1 closes the entire position. |
| `trailing_activation_r` / `trailing_atr_period` / `trailing_atr_multiple` | `2` / `14` / `2` | Activate after 2 initial R; trail behind the best price since entry by twice the ATR from completed 5-minute candles. Stops only tighten. |
| `runner_exit_mode` | `target_or_trail` | Retain target, or use `trail_only` to remove it while trailing is enabled. The latter can run past the old target. |
| `max_entries_per_day` | `2` | Strategy-level signal cap. |
| `trade_long` / `trade_short` | `true` / `true` | Direction switches. |
| `tick_size` | `0.25` | Minimum price increment used for buffers and rounding. |

### Independent switches

- `use_adaptive_or_filter`: require the OR to fall inside prior-session quantiles.
- `use_vwap_filter`: require price on the correct side of RTH VWAP.
- `use_ema_filter`: require price on the correct side of the completed 15-minute EMA.
- `use_ema_slope_filter`: additionally require EMA slope in trade direction; default OFF.
- `use_breakout_buffer_filter`: add the configured tick buffer to breakout thresholds.
- `use_retest_filter`: wait for boundary retest; OFF enters from the breakout signal path.
- `use_directional_retest_close_filter`: require bullish long / bearish short retest candles.
- `use_breakout_expiry_filter`: expire a waiting retest after the configured minutes; default OFF.
- `use_midpoint_invalidation_filter`: reset a setup when price closes through OR midpoint; default OFF.
- `use_fixed_point_stop`: replace the actual original stop with `fixed_stop_points` while retaining the original stop as the target-distance reference.
- `use_breakeven`: after the trigger, tighten the entire remaining stop to the entry price.
- `use_speed_exit`: classify a move as fast if the milestone occurs by the deadline; otherwise exit the configured fraction when it is finally reached.
- `use_trailing_stop`: use the completed 5-minute ATR trail after the activation threshold.

All three exit switches default OFF. They only affect ORB VWAP trades. Historical OHLC cannot determine the order of intrabar events: existing stop/target priority applies before new management triggers, and stop changes and partial market exits start on the next 1-minute bar. A gap through a managed stop exits at the worse opening price. One trade with partial exits remains one trade in metrics, with R based on original quantity and stop. Fees apply to each exit order. The trade log records exit legs, speed class and stop activations. Gross breakeven can still lose after costs or a gap.

Example: long two MES at 5,000, original stop 4,985, target 5,045. With `use_breakeven: true` and the default halfway trigger, a completed 1-minute bar reaching 5,022.50 moves the stop to 5,000 for the next bar. With `use_speed_exit: true`, if 5,015 is first touched after 30 minutes, one contract is sold at the next open; the remaining contract keeps its stop and target. With `use_trailing_stop: true`, a move to 5,030 activates the ATR trail. If the highest price is 5,040 and ATR is 6, the initial trail candidate is 5,028.

Example tuning: turning `use_ema_slope_filter` ON adds only the slope condition. VWAP, EMA level, adaptive OR, breakout, retest, stops, and target calculations retain their configured behavior.
