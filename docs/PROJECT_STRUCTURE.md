# Project structure and ownership

The repository separates hand-written source, configuration, input data, and generated results. Generated folders can be cleared without deleting strategy logic.

```text
backtester/
├── backtester/                 Python package
│   ├── strategies/             One active implementation per strategy
│   ├── engine.py               Fills, positions, costs, sizing, limits
│   ├── strategy_catalog.py     Registry, defaults, and independent switches
│   ├── data_sources.py         File/upload/Yahoo data interface
│   ├── configuration.py        YAML loading and validation
│   ├── runner.py               Single and parallel backtest orchestration
│   ├── api.py                   Local FastAPI adapter over engine results
│   ├── chart_layers.py          Display-only indicator snapshot exporter
│   ├── launch.py                One-window local launcher
│   ├── metrics.py              Performance calculations
│   └── results.py              Result and chart output
├── configs/                    Reproducible YAML run configurations
├── docs/                       Strategy logic and maintenance guides
├── input/                      Original quarterly MES and other local data
│   └── mes_monthly/            Generated month files and SHA-256 manifest
├── output/                     Replaceable latest run; ignored by Git
├── experiments/                Immutable run history; ignored by Git
├── research/                   Optional historical analyses and data preparation
├── tests/                      Configuration and execution regression tests
├── frontend/                   React source and built research interface
└── main.py                     CLI entry point
```

## What to edit

- To switch strategy, data, execution, risk, or filters: use **New backtest** in
  the app or edit/copy a YAML in `configs/`.
- To change a strategy rule: edit only its file in `backtester/strategies/`, update its registry entry, guide, and tests.
- To change fills, costs, or sizing for every strategy: edit `engine.py` and add an execution regression test.
- Do not add a second implementation of an existing strategy. Extend the registered implementation or create a distinctly named strategy.

## Generated versus permanent files

`__pycache__`, `.pytest_cache`, `.artifact-runtime`, and
`frontend/node_modules` are rebuildable caches. `frontend/dist` is the built
interface required by the one-click launcher. `.venv` is the installed Python
environment. `output` and `experiments` contain research results and should be
preserved. Original input files must be retained. The generated MES month files
can be reproduced from the quarterly originals but are retained for past reports.

## Adding a strategy

1. Add one implementation file under `backtester/strategies/`.
2. Export the class from `backtester/strategies/__init__.py`.
3. Add one `StrategySpec` to `backtester/strategy_catalog.py` with every parameter and filter default.
4. Add a YAML example under `configs/`.
5. Copy `docs/STRATEGY_TEMPLATE.md` and document every registry key.
6. Add filter-isolation and causality tests. Run `python -m pytest -q`.
