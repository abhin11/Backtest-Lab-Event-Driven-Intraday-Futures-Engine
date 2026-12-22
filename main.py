from __future__ import annotations

import argparse
from pathlib import Path

from backtester.configuration import load_config
from backtester.experiments import ExperimentStore
from backtester.runner import run_backtest, run_config_files

PROJECT_DIR = Path(__file__).resolve().parent


def main() -> None:
    parser = argparse.ArgumentParser(description="Configuration-driven backtester")
    parser.add_argument("--config", default="configs/default.yaml")
    parser.add_argument("--batch", nargs="*", help="Run several YAML files")
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--no-save", action="store_true")
    args = parser.parse_args()

    if args.batch:
        runs = run_config_files(args.batch, args.workers)
    else:
        config_path = PROJECT_DIR / args.config
        runs = [run_backtest(load_config(config_path), project_dir=PROJECT_DIR)]

    for run in runs:
        print(f"\n{run.config['experiment']['name']} | {run.config['strategy']['name']} | {run.source}")
        if run.config["strategy"]["name"] == "regime_analyzer" and not run.result.regime_log.empty:
            latest = run.result.regime_log.iloc[-1]
            fields = [
                "analysis_time", "regime", "interpretation", "directional_score",
                "or_high", "or_low", "or_size", "median_prior_or", "or_expansion",
                "opening_displacement", "opening_path_travel", "efficiency",
                "opening_volume", "median_prior_volume", "opening_rvol",
                "vwap_0945", "vwap_1000", "atr_5m_14", "vwap_slope_score",
                "close_location", "vwap_crossings", "or_expansion_pass",
                "efficiency_pass", "rvol_pass", "vwap_slope_pass",
                "close_location_pass", "vwap_crossings_pass",
                "volatile_chop_flag", "mean_reversion_flag",
            ]
            print(latest[fields].to_string())
            print(f"\nAnalysis rows: {len(run.result.regime_log)} | Trades created: {len(run.result.trades)}")
        else:
            print(run.result.summary())
        if not args.no_save:
            output = run.config["output"]
            path = ExperimentStore(PROJECT_DIR, output["latest_dir"], output["experiments_dir"]).save(run)
            print(f"Saved experiment: {path}")


if __name__ == "__main__":
    main()
