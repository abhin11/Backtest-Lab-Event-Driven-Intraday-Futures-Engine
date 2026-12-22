# ORB breakout retest

This guide describes `orb_retest`. It builds an opening range (OR), detects a close beyond the range, optionally confirms that breakout, waits for a pullback and reclaim/rejection, then signals an entry for the next candle's open.

## 1. Opening range

The strategy records the highest high and lowest low from `session_start` for `opening_range_minutes`. With a 09:30 start and 30-minute range, the 09:30–09:59 bars make the range; it is complete at 10:00.

Example: OR high = 5,010, OR low = 5,000, so OR size is 10 points.

## 2. Breakout and confirmation

A long breakout is a completed close above OR high; a short breakout closes below OR low. With `use_confirmation_filter` on, the configured number of subsequent bars must close beyond the boundary. A failed confirmation resets the setup.

Example: close 5,010.25 breaks above 5,010. With one confirmation bar, the next close at 5,011 confirms. If that next close is 5,009.75, the setup fails.

## 3. Retest

With `use_retest_filter` on, after confirmation, the strategy waits up to `retest_timeout_minutes` for price to revisit the OR boundary and close back through it:

- Long: candle low <= OR high + `retest_tolerance`, and close > OR high.
- Short: candle high >= OR low − `retest_tolerance`, and close < OR low.

Example: OR high 5,010 and tolerance 0.25. A later candle low of 5,010.25 and close of 5,010.50 touched the allowed zone and reclaimed the boundary. A close at 5,009.75 does not qualify. Turning off confirmation bypasses confirmation; turning off retest bypasses the retest wait. The switches are separate.

## 4. Stop and target

- Long stop = OR low − `stop_buffer`.
- Short stop = OR high + `stop_buffer`.

Example: OR is 5,000–5,010 and buffer is 0.25. Long stop = 4,999.75; short stop = 5,010.25.

If `target_range_multiple` is set, target is based on OR size. Otherwise, the engine uses actual filled entry and stop distance:

- Long target = entry + (entry − stop) × R.
- Short target = entry − (stop − entry) × R.

Example: long fill 5,010.50, stop 4,999.75, R=1.5: distance = 10.75; target = 5,026.625 before tick rounding. Because this stop uses the far edge of the OR, risk can be much wider than the pullback itself.

## 5. Execution and sizing

Signals use completed bars and enter at the next bar's open. Configured spread and slippage change fill prices. The engine sizes from risk budget divided by stop distance × point multiplier, then floors fractional quantity when whole contracts are required. A strategy-provided or fixed quantity takes precedence in the current engine.

Example: with 1 contract, a $5/point multiplier, and the example trade's 10.75-point stop distance, initial risk is 10.75 × $5 = $53.75 before costs. At the target, gross profit is (16.125 points × $5) = $80.625 before costs.

If one candle touches both stop and target, bar OHLC cannot identify which came first. The engine's default conservative assumption is stop-first. Fees are charged at entry and exit.

## 6. Metrics at a glance

Net P&L = gross P&L − fees. Win rate = winning trades / completed trades. Profit factor = total winning P&L / absolute total losing P&L. Expectancy = mean net P&L per trade. Maximum drawdown is the largest equity peak-to-trough fall.

Example: five trades win $40 each and five lose $45 each. Win rate is 50%, but total is −$25 and profit factor is 200/225 = 0.89. Win rate alone does not say whether the strategy is profitable.

## 7. Configuration reference

| Parameter | Default | Meaning and tuning effect |
|---|---:|---|
| `session_start` / `session_end` | `09:30` / `16:00` | Exchange-local session boundaries. |
| `opening_range_minutes` | `30` | OR duration. A shorter range reacts sooner but is usually noisier. |
| `confirmation_bars` | `1` | Consecutive closes beyond the OR required after breakout. |
| `retest_timeout_minutes` | `90` | Maximum wait from confirmed breakout to retest. |
| `retest_tolerance` | `0.03` | Price-unit allowance around the OR boundary; this is not a percentage. |
| `stop_buffer` | `0.02` | Price-unit padding beyond the opposite OR edge. |
| `target_range_multiple` | `null` | Optional target based on OR size; `null` uses stop-distance R. |
| `risk_reward_multiple` | `1.5` | Target distance divided by actual entry-to-stop distance when no range target is supplied. |
| `min_opening_range` / `max_opening_range` | `null` / `null` | Optional absolute OR-size bounds. |
| `max_entries_per_day` | `2` | Strategy-level daily signal cap. Engine risk limits can stop earlier. |
| `trade_long` / `trade_short` | `true` / `true` | Direction switches. At least one must remain enabled. |
| `entry_cutoff` | `15:30` | No new entries at or after this exchange-local time. |
| `force_flat_time` | `15:55` | Requests a close, filled according to the engine's next-bar model. |

### Independent switches

- `use_confirmation_filter`: require `confirmation_bars`; OFF advances directly from breakout.
- `use_retest_filter`: require the boundary touch/reclaim; OFF signals after confirmation/breakout.
- `use_entry_cutoff_filter`: enforce `entry_cutoff` only.
- `use_opening_range_filter`: enforce `min_opening_range` and `max_opening_range` only.

Example tuning: raising `confirmation_bars` from 1 to 2 changes only confirmation. It does not change the OR, retest tolerance, stop, target, or direction switches.
