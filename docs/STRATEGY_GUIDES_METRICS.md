# Trade fields and performance metrics

## Trade table fields

- **Entry/exit time:** engine fill timestamps. A `Z` suffix means UTC; convert to exchange time before judging session eligibility.
- **Entry/exit price:** execution prices after configured spread and slippage.
- **Quantity:** contracts/units after sizing.
- **Stop/target:** prices recorded for the position. R-based target uses filled entry and entry-to-stop distance.
- **Gross P&L:** long `(exit − entry) × quantity × point multiplier`; short reverses the price difference.
- **Fees:** entry plus exit commissions. Spread and slippage are reflected in fills rather than the fee field.
- **Net P&L:** gross P&L minus fees.
- **R multiple:** net P&L divided by initial stop risk in account currency. Fees in the numerator can make a gross 1R winner display below 1R.
- **Holding time:** elapsed timestamp difference. Zero can mean entry and exit occurred on the same bar timestamp, not that there was no intrabar movement.
- **Exit reason:** stop, target, strategy close, or another engine exit.

Example: one MES, $5/point, long 5,000 to 5,003, fees $2.50: gross = 3 × $5 = $15, net = $12.50. If the initial stop was 2 points away, initial cash risk = 2 × $5 = $10, so net R = 1.25.

## Summary metrics

- **Net profit:** sum of completed trade net P&L.
- **Total return:** net profit / initial balance.
- **Number of trades:** completed trades in the ledger.
- **Win rate:** positive-net trades / completed trades.
- **Average win/loss:** mean net P&L among wins / losses.
- **Profit factor:** sum of winning net P&L / absolute sum of losing net P&L. Above 1 means wins exceed losses in this sample.
- **Expectancy:** average net P&L per trade; also `win_rate × average_win + loss_rate × average_loss` when every trade is classified.
- **Average R:** mean trade R.
- **Maximum drawdown:** greatest peak-to-later-trough equity decline; percentage drawdown expresses it relative to equity peak per the implementation.
- **Sharpe/Sortino:** annualized return-to-variability summaries based on equity returns. They depend on sampling/annualization and are unreliable as proof of edge on small samples.
- **Losing streak:** maximum consecutive losing trades.
- **Daily P&L:** sum of trades grouped by exit date; not necessarily a full mark-to-market daily return series.

## Why win rate and 1.5R do not guarantee profit

With exactly 1.5R gross wins and 1R losses and no costs, breakeven win rate is `1 / (1 + 1.5) = 40%`. Realized trades differ because entries fill next bar, stops can gap, fees/slippage reduce outcomes, bars can touch both stop and target, and some exits can happen for other reasons.

Example: five +$40 winners and five −$45 losers have 50% win rate but total −$25, expectancy −$2.50/trade, and profit factor `200/225 = 0.89`. Judge the net distribution and out-of-sample sample size, not win rate alone.
