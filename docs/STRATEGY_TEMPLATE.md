# Strategy name

Registry key: `strategy_key`  
Required timeframe: state the exact source/decision timeframe and timezone.  
Purpose: one sentence describing the market behavior being tested.

## Signal sequence

Describe each completed-bar condition in evaluation order. State when a setup resets, expires, or becomes invalid. Include one long and one short example with prices and timestamps.

## Entry and execution

State the signal bar, fill bar, order type, trading window, direction controls, and daily entry cap. Explain any difference between signal close and next-bar fill.

## Stop and target

Give exact formulas, tick rounding, and one complete numeric example. Explain same-bar stop/target priority, forced exits, commissions, slippage, and point multiplier.

## Parameter reference

List every key in the strategy catalog's `parameter_defaults` with its default, units, and tuning effect.

## Independent filter switches

List every key in `filter_defaults`. State exactly what OFF bypasses and confirm it does not alter unrelated rules.

## Causality and known limitations

State which completed data is visible at each decision. Document warm-up requirements, data assumptions, and OHLC ambiguity.

## Validation example

Record a reproducible YAML path, input period, expected trade count, and key metric snapshot. Update this section only when a deliberate rule or validated bug fix changes the baseline.
