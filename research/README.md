# Optional research scripts

Run these from the project root with `python -m research.<module>`.
They use the same registered strategies and engine as the app and do not place
orders. The main app does not import these scripts.

| Module | Purpose |
| --- | --- |
| `create_monthly_mes` | Regenerate `input/mes_monthly/` from raw quarterly MES files. |
| `backtest_monthly_mes`, `backtest_monthly_scenarios`, `backtest_orb_variant_monthly` | Reproduce historical monthly MES experiments. |
| `backtest_mnq_monthly` | Reproduce the separate MNQ monthly experiment. |
| `backtest_vwap_sweep_continuous` | Reproduce the full continuous MES VWAP sweep run. |
| `analyze_datasets` | Inspect quarterly MES sources individually. |
| `daily_research_log`, `compare_regime_months` | Maintain and compare the daily market-regime log. |

The original quarterly MES files remain in `input/`; the generated months live
in `input/mes_monthly/`. The one-click daily log launcher calls
`research.daily_research_log` directly.
