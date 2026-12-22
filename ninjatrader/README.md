# NinjaTrader ORB VWAP optional controls

`BacktestLabOrbVwap.cs` is the project copy of the strategy installed at `Documents/NinjaTrader 8/bin/Custom/Strategies/BacktestLabOrbVwap.cs`. The prior NinjaScript is backed up as `BacktestLabOrbVwap.original.bak`. Use a **1-minute MES primary series**. All new exits default OFF; `SignalTimeframeMinutes` defaults to 1.

**Installation status:** the updated source is installed and included in `NinjaTrader.Custom.csproj`. NinjaTrader still needs to compile its full custom library to display the new settings. In NinjaTrader, open **New → NinjaScript Editor**, open **Strategies → BacktestLabOrbVwap**, and press **F5** (or right-click → **Compile**). Resolve any errors shown in the editor, then reopen the strategy settings or Strategy Analyzer. A separate C# compile check does not update NinjaTrader's `NinjaTrader.Custom.dll`.

In Strategy Analyzer or the strategy settings:

| Group | Control | Default | Effect |
|---|---|---:|---|
| Optional entry | Signal candle minutes | 1 | Set to 5 to evaluate breakout and retest on completed 5-minute candles. Execution stays on the 1-minute primary series. The OR clock window does not change. |
| Optional breakeven | Move stop to breakeven | Off | Tightens the stop on the whole remaining position after the trigger. `target_fraction` at 0.5 means half the original target distance; `initial_r` uses original entry-to-stop distance. |
| Optional speed | Speed based exit | Off | The first 15-point favorable move within 30 minutes is fast. If first reached later, exit 50% at the next bar's market fill. The fraction rounds down to whole contracts. |
| Optional trail | ATR trailing stop | Off | After 2 initial R, tighten the stop behind the best favorable price by 2 times completed 5-minute ATR(14). |
| Optional trail | Runner exit | target_or_trail | `target_or_trail` retains the target. `trail_only` removes it when ATR trailing is enabled. The existing session force-flat still applies. |

For example, with a long entry at 5,000, a 15-point initial stop and a 45-point target, the default breakeven trigger is 5,022.50. With two contracts and speed exit enabled, first reaching 5,015 after 30 minutes submits a one-contract market exit; the other contract keeps its protective orders. A trail activated at 5,030 with a highest price of 5,040 and ATR 6 proposes a 5,028 stop.

NinjaTrader calculates these features on completed 1-minute bars. Protective orders already active during a bar can fill before a new trigger is evaluated. A new stop change or partial market exit then takes effect on subsequent processing. NinjaTrader's managed order handling adjusts protective order quantities after a partial exit, but real-time order states and historical intrabar fill assumptions can differ from the Python backtester. The trailing stop is kept below the current close for longs (above for shorts) so NinjaTrader accepts the stop order. This can yield a different stop price from the Python model when a candle closes back through the proposed trail.

If the breakeven trigger was touched but the candle closed back through entry, NinjaTrader cannot accept a breakeven stop on the wrong side of the current market. The strategy requests a market exit for the next bar instead. This may realize a loss or gain depending on the next fill.

The source passed a separate compile check against the installed NinjaTrader assemblies. It has not been compiled inside NinjaTrader or run inside Strategy Analyzer; compare a single identical MES month, session template, commissions, slippage and fill resolution before relying on performance parity. NinjaTrader may list a partial exit as a separate execution; the strategy's consecutive-loss guard combines leg profits until the whole position closes.
