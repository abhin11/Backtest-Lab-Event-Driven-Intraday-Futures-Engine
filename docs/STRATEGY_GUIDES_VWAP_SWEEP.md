# VWAP Sweep & Pullback

Registry key: `vwap_sweep`. The strategy uses one-minute MES candles in New York
time, builds a 15-minute opening range, and makes decisions only when a complete
five-minute candle has closed. The engine executes a signal at the next
one-minute bar open. This guide describes the existing strategy code; the active
YAML and Python implementation are authoritative.

## Signal sequence

The futures session resets at 18:00 ET. VWAP accumulates typical price times
volume from that reset. The strategy also tracks overnight Globex high and low
before 09:30. It builds the opening range from 09:30 through 09:44 ET and fixes
its high and low at 09:45. A five-minute signal candle ending at 09:49 can
therefore be evaluated; its data is unavailable before that close. The five-minute
EMA and ADX require warm-up bars. If VWAP, EMA, or ADX is missing, neither setup
can signal.

**Setup A, liquidity sweep:** the upper reference is the larger of opening-range
high and available Globex high; the lower reference is the smaller of the two
lows. A five-minute high that extends 3–8 points above the upper reference
records a pending short sweep. A later completed five-minute close below the
reference triggers a short in an entry window. The long mirrors this below the
lower reference and requires a close back above it. A move beyond the maximum
sweep distance clears that pending side. The pending sweep otherwise persists
until a reclaim/rejection occurs. This setup does not require ADX above the
trend threshold.

Example: opening high 5,000 and Globex high 5,002 give upper reference 5,002.
A five-minute candle reaches 5,006 (four-point sweep), then a candle closes at
5,001, below 5,002. That close requests a short at the next one-minute open.
For a long, opening low 4,990 and Globex low 4,988 give reference 4,988; a low
of 4,984 followed by a close at 4,989 requests a long.

**Setup B, VWAP/EMA trend pullback:** two consecutive completed five-minute
closes must be beyond the opening range in the trade direction. ADX must be
strictly above the threshold and the VWAP change over the configured lookback
must point the same way. A long also needs the five-minute low to touch or cross
the higher of VWAP and EMA, with a green candle closing above EMA. A short
needs its high to touch or cross the lower of VWAP and EMA, with a red candle
closing below EMA. Setup A is evaluated first if both are enabled.

Example: OR high 5,000, five-minute closes 5,003 then 5,004, ADX 27, rising
VWAP, VWAP 5,001 and EMA 5,002. A green candle that trades down to 5,002 and
closes 5,004 passes the long pullback conditions. A short requires two closes
below OR low, falling VWAP, a touch of the lower VWAP/EMA level, and a red
close below EMA.

## Entry, stop, target, and risk

Entries are allowed from the completed opening range until before 11:30 ET,
and again from 14:00 until before 15:30 ET. The strategy requests a close at
15:50 ET. The engine may also close or reject under its independent risk limits.

For a sweep short, stop = sweep high + buffer, rounded up to a tick and at
least the configured minimum ticks beyond the signal close. A long uses sweep
low minus buffer, rounded down. The trend setup places the stop a fixed number
of points from the signal close, rounded outward. The engine calculates the
target from the **actual next-bar fill** and the stop distance using the
setup's R multiple; gaps can therefore change the exact target and risk.

Example: short signal close 5,001, sweep high 5,006, two-point buffer, and
next-bar fill 5,001. Stop is 5,008: seven points of initial risk. At 2.5R,
target is 4,983.50. One MES contract risks $35 before costs at $5 per point;
two risk $70. Commission and slippage reduce net P&L. If one OHLC candle
touches both stop and target, the engine preset's intrabar priority applies
(stop first in `configs/vwap_sweep.yaml`).

Without an explicit `quantity`, the strategy requests two contracts when its
signal-close stop distance times `point_value` times two is within
`max_risk_dollars`; otherwise it requests one if affordable, or skips the
signal. It also skips stop distances above `max_stop_points`. The engine then
checks risk from the actual entry fill, including configured costs, and can
reduce or reject the requested quantity. An explicit strategy `quantity`
bypasses that strategy-side quantity calculation, though the engine risk cap
still applies. Strategy and engine daily trade limits both matter.

Breakeven, speed exit, and trailing stop are separate optional exit controls
already implemented by the engine. A speed exit can close part of a trade;
the ledger records the combined trade and its exit legs. A positive P&L with
`stop_loss` as the exit reason can occur after a trailing stop moves above the
entry on a long (or below it on a short).

## Parameter reference

| Parameter | Default | Effect |
| --- | ---: | --- |
| `opening_range_minutes` | 15 | Minutes from session open used to fix OR high/low. |
| `session_start`, `session_end` | 09:30, 16:00 | Regular session boundaries, ET. |
| `morning_cutoff` | 11:30 | End of morning entry window, exclusive. |
| `afternoon_start`, `afternoon_cutoff` | 14:00, 15:30 | Afternoon entry window, start inclusive and end exclusive. |
| `force_flat_time` | 15:50 | Time to request a close. |
| `sweep_min_points`, `sweep_max_points` | 3, 8 | Permitted extension beyond the OR/Globex reference. |
| `sweep_stop_buffer_points` | 2 | Stop padding beyond sweep extreme. |
| `sweep_risk_reward_multiple` | 2.5 | Target R for Setup A. |
| `ema_period` | 21 | Completed five-minute EMA length. |
| `adx_period`, `adx_threshold` | 14, 25 | Completed five-minute ADX length and strict trend threshold for Setup B. |
| `vwap_slope_bars` | 3 | VWAP direction measured across this many five-minute lengths. |
| `trend_stop_points` | 9 | Setup B stop distance from signal close. |
| `trend_risk_reward_multiple` | 3.5 | Target R for Setup B. |
| `max_risk_dollars` | 100 | Strategy-side quantity budget when quantity is automatic. |
| `point_value` | 5 | Strategy-side dollars per MES point. Match engine multiplier. |
| `max_stop_points` | 20 | Maximum automatic-quantity stop distance. |
| `min_stop_ticks` | 4 | Minimum stop distance in ticks from signal close. |
| `max_entries_per_day` | 2 | Strategy signal cap for a session. |
| `trade_long`, `trade_short` | true, true | Direction controls. |
| `tick_size` | 0.25 | Price increment for strategy stop rounding. Match engine tick size. |
| `quantity` | null | Optional explicit requested contracts; null uses strategy sizing. |
| `breakeven_trigger_mode`, `breakeven_trigger_value` | initial_r, 1.25 | Move stop at 1.25 initial R when enabled. |
| `speed_milestone_mode`, `speed_milestone_value` | initial_r, 1.25 | Progress level used by speed classification. |
| `speed_window_minutes` | 60 | Minutes allowed to hit the speed milestone. |
| `slow_exit_fraction` | 0.5 | Fraction to close on a slow move, subject to whole contracts. |
| `trailing_activation_r` | 1.5 | R progress needed before ATR trailing. |
| `trailing_atr_period`, `trailing_atr_multiple` | 14, 2 | Five-minute ATR calculation and trailing distance. |
| `runner_exit_mode` | target_or_trail | Engine runner exit policy. |

## Independent switches

- `use_sweep_setup`: enables Setup A; OFF leaves Setup B unchanged.
- `use_trend_pullback_setup`: enables Setup B; OFF leaves Setup A unchanged.
- `use_breakeven`: enables the engine's break-even stop adjustment.
- `use_speed_exit`: enables the engine's speed-based partial/full exit.
- `use_trailing_stop`: enables ATR trailing. With it OFF, ATR trailing does
  not run, while other enabled exits continue.

At least one entry setup and one trade direction must remain enabled.

## Validation and limits

The initial read-only run on `input/MES 12-26.Last.txt` with
`configs/vwap_sweep.yaml` processed 77,251 one-minute bars and recorded 47
trades, $336.92 net P&L under that preset's costs and risk limits. This is a
smoke-test snapshot, not evidence of future profitability. The strategy's
Globex reference depends on overnight bars being present; a daytime-only
upload can therefore produce different signals. Incomplete five-minute groups
are ignored. The engine uses OHLC bars rather than tick replay, so the exact
order of stop and target touches within one minute is unknown.

For all historical quarterly MES files, select
`configs/vwap_sweep_continuous_mes.yaml` in the app. It stitches and back-adjusts
the quarterly contracts, excludes incomplete RTH sessions, and disables the
global drawdown halt so later years remain in the research sample. Its costs
remain enabled. This continuous run differs from the older monthly comparison
cases, which reset account state monthly and use zero costs.
