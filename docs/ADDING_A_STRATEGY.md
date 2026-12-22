# Adding a strategy to Backtest Lab

The app and CLI share one strategy catalog. A new Python file does not register
itself. The `vwap_sweep` integration is a working example.

1. Add a class extending `Strategy` in `backtester/strategies/`. Implement
   `on_start(data)` for preparation and `on_bar(data, i)` for signals. Return
   `NONE`, `CLOSE`, or an `OrderIntent`. Indicators used on a bar must be known
   by that bar's close; the engine fills a new signal at the **next bar open**.
   Prefer a lowercase filename, for example `my_strategy.py`.
2. Export the class from `backtester/strategies/__init__.py`.
3. Import it in `backtester/strategy_catalog.py`. Add a `StrategySpec` to
   `STRATEGIES` with a unique key, a readable label, a builder, parameter
   defaults, filter defaults, and any required data interval. The builder
   converts YAML time strings to `datetime.time` if the class needs that type.
   Every independent ON/OFF condition belongs in `filter_defaults` and must
   be passed to the constructor. The strategy class implements the condition;
   the catalog only exposes its switch.
4. Add a YAML preset in `configs/` with `strategy.name` set to the unique key.
   Include the intended data source, timestamp convention, execution settings,
   and risk settings. The UI lists this preset automatically. A preset can
   override only the parameters that differ from the catalog defaults.
5. Copy `docs/STRATEGY_TEMPLATE.md` into a strategy guide and add its path to
   `GUIDES` in `tests/test_strategy_docs.py`. Name every parameter and switch
   from the catalog in that guide. Update `docs/STRATEGY_GUIDES.md`.
6. Test validation and a run on representative one-minute or five-minute data,
   including a day that should signal and one that should not. Run the existing
   suite with `.venv\Scripts\python.exe -m pytest -q`. For a CLI run, use
   `.venv\Scripts\python.exe main.py --config configs\my_strategy.yaml`.
   Restart the open app after editing Python files so the API imports the new
   catalog.

The existing engine owns fills, stop/target execution, commission, slippage,
and the final risk cap. If the strategy sends `OrderIntent(quantity=...)`, that
requested size takes precedence over `risk.fixed_quantity`; the engine can
still reduce or reject it under its per-trade risk limit. Keep the strategy's
`tick_size` and `point_value` consistent with `execution.tick_size` and
`execution.point_multiplier`. Review any strategy-specific risk rules as well:
for example, `VWAPSweepPullbackStrategy` uses `max_risk_dollars` and
`max_stop_points` when computing its own quantity, but an explicitly set
strategy `quantity` skips that calculation.

To use `vwap_sweep` now: open Backtest Lab, click **New backtest**, choose
`vwap_sweep.yaml`, review its data and risk settings, and run. It needs one-minute
candles. The preset enables both sweep and pullback setups, breakeven, speed
exit, and trailing stop. Its engine per-trade cap is $100, with up to two MES
contracts requested by the strategy. Change any of those switches in the app
and save a new YAML when you want to keep a variant.
