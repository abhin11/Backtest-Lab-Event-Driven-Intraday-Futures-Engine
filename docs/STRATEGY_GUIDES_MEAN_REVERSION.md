# Choppy market mean reversion

The `mean_reversion` strategy runs on 5-minute bars. Select `setup: both`, `range_boundary`, or `vwap_deviation` in YAML. Each regime gate and setup family has its own switch under `strategy.filters`.

## Choppy regime

The current catalog defaults require ADX(14) < 22, Choppiness(14) > 50, and absolute change in RTH VWAP over six bars <= 2 points. ADX approximates trend strength; Choppiness compares summed true range with the high-low span; VWAP slope screens out sessions where VWAP is moving too far to call the market flat. A YAML preset can override these values.

Example: ADX 17, Choppiness 61, and VWAP 5,005.00 now versus 5,006.00 six bars ago pass. ADX 23 fails the regime when the ADX filter is enabled. Regime filters gate both entry setups.

## Range boundary sweep/reclaim

The range high/low use the previous 30 bars; current candle is excluded to avoid using its own sweep in the boundary. Long triggers when the candle low pierces the rolling low and closes back above it. Short triggers when the high pierces the rolling high and closes back below it.

Example: prior range low 5,000; candle low 4,999.75 and close 5,000.50 gives a long sweep/reclaim. Prior range high 5,010; candle high 5,010.25 and close 5,009.50 gives a short sweep/rejection.

## VWAP deviation rejection

The bands are session VWAP plus/minus `deviation` times the cumulative volume-weighted standard deviation of typical price. At 2.0, that is VWAP ± 2σ. A short requires the candle to reach/touch the upper band, close back below it, and close red (below open). A long mirrors this at the lower band with a green close.

Example: VWAP 5,000, weighted σ 4, upper band 5,008. A candle high 5,009, open 5,007, close 5,006 confirms an upper-band rejection; the intended short target is VWAP 5,000.

## Stops, targets, and execution

Stops use the signal candle plus the most adverse low/high over `swing_lookback` bars, padded by `stop_buffer_ticks × tick_size` and rounded outward to a tick. Long target is VWAP above entry; short target is VWAP below entry. If the next-bar fill opens beyond the VWAP target, the engine rejects the entry instead of creating an invalid target.

Example: one MES contract, tick 0.25, stop 5 points away, point multiplier $5 gives $25 initial price risk before fees. If the long fills at 5,002 and VWAP is 5,008, target distance is 6 points and gross target P&L is $30. Signals execute at the next 5-minute bar open, so fills can differ from signal closes. If a candle touches both stop and VWAP target, the engine's default stop-first rule applies.

### Optional fixed-point stop and target floor

`use_fixed_point_stop` replaces the actual swing stop with a stop exactly `fixed_stop_points` from the next-bar fill. The original swing stop is still calculated and logged. With `use_fixed_point_target` off, VWAP remains the target.

When both switches are on, target distance is the larger of the distance to VWAP and `fixed_stop_points × fixed_stop_r_multiple`.

Example: long fill 5,000, fixed stop 7 points, VWAP 5,012, and R 2.5. Actual stop is 4,993. VWAP is 12 points away; fixed-R target is 17.5 points away. The target becomes 5,017.50. If VWAP were 5,025, its 25-point distance would be larger, so target remains 5,025.

```yaml
strategy:
  name: mean_reversion
  parameters:
    fixed_stop_points: 7
    fixed_stop_r_multiple: 2.5
  filters:
    use_fixed_point_stop: true
    use_fixed_point_target: true
```

You may enable only `use_fixed_point_stop` to keep VWAP as the sole target. `use_fixed_point_target` has an effect only when the fixed stop is enabled.

## Risk controls and interpretation

The YAML preset uses 25,000 starting balance, 0.25% risk ($62.50), a $62.50 per-trade cap, four strategy signals/day maximum, and the normal engine's daily limits. Whole-contract sizing can skip a trade if one MES contract exceeds the risk budget. Adjust commissions, slippage and point multiplier to match the instrument and broker.

Expectancy is average net P&L per completed trade; profit factor is winning net P&L divided by absolute losing net P&L; drawdown is peak-to-trough equity decline. A positive backtest over a small sample is not evidence of a robust edge. Validate on separate dates and inspect trade logs, especially same-bar stop/target ambiguity.

## Configuration reference

| Parameter | Default | Meaning and tuning effect |
|---|---:|---|
| `setup` | `both` | `both`, `range_boundary`, or `vwap_deviation`. |
| `adx_period` / `adx_max` | `14` / `22` | ADX length and maximum permitted trend strength. |
| `choppiness_period` / `choppiness_min` | `14` / `50` | Choppiness length and minimum permitted rotational reading. |
| `rolling_range_bars` | `30` | Prior 5-minute bars used for sweep boundaries; the signal bar is excluded. |
| `vwap_slope_lookback` | `6` | 5-minute bars used to measure VWAP movement. |
| `vwap_flat_max_points` | `2.0` | Maximum absolute VWAP change allowed by the flatness gate. |
| `deviation` | `2.0` | Standard deviations from VWAP for rejection bands. |
| `swing_lookback` | `5` | Bars searched for the original swing stop. |
| `stop_buffer_ticks` | `1` | Outward stop padding. |
| `tick_size` | `0.25` | Minimum price increment for padding and rounding. |
| `fixed_stop_points` | `7.0` | Actual stop distance when fixed-stop mode is enabled. |
| `fixed_stop_r_multiple` | `1.5` | Minimum target distance in fixed-stop R units when the target floor is enabled. |
| `session_start` / `session_end` | `09:30` / `16:00` | Exchange-local analysis and trading session. |
| `entry_cutoff` / `force_flat_time` | `15:30` / `15:55` | Last entry time and close request time. |
| `max_entries_per_day` | `4` | Strategy-level signal cap. |
| `trade_long` / `trade_short` | `true` / `true` | Direction switches. |
| `quantity` | `null` | Optional strategy-requested quantity; `null` delegates sizing to engine risk settings. |

### Independent switches

- `use_adx_filter`, `use_choppiness_filter`, and `use_flat_vwap_filter` gate regime conditions separately.
- `use_range_boundary_setup` and `use_vwap_deviation_setup` enable the two setup families separately; `setup` also selects the family.
- `use_fixed_point_stop` replaces the actual swing stop with `fixed_stop_points`.
- `use_fixed_point_target` adds the fixed-R target floor and has an effect only with fixed-stop mode.

Example tuning: raising `choppiness_min` from 50 to 55 makes only the Choppiness gate stricter. It does not alter ADX, VWAP flatness, bands, range boundaries, stops, targets, or sizing.
