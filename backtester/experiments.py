from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import json

import pandas as pd

from .configuration import config_hash, dump_config


class ExperimentStore:
    def __init__(self, project_dir: str | Path, latest_dir="output", experiments_dir="experiments"):
        self.project_dir = Path(project_dir)
        self.latest_dir = self.project_dir / latest_dir
        self.experiments_dir = self.project_dir / experiments_dir

    def save(self, run, *, snapshot_data: bool = False) -> Path:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        strategy = run.config["strategy"]["name"]
        base_id = f"{stamp}-{strategy}-{config_hash(run.config, project_dir=self.project_dir)}"
        run_id = base_id
        self.experiments_dir.mkdir(parents=True, exist_ok=True)
        suffix = 1
        while True:
            destination = self.experiments_dir / run_id
            try:
                destination.mkdir(exist_ok=False)
                break
            except FileExistsError:
                suffix += 1
                run_id = f"{base_id}-{suffix}"
        self._write(destination, run, include_chart=run.config["output"]["save_chart"],
                    snapshot_data=snapshot_data)
        self.latest_dir.mkdir(parents=True, exist_ok=True)
        for name in ("config.yaml", "metrics.json", "metrics.csv", "trades.csv",
                     "daily_pnl.csv", "entry_log.csv", "regime_log.csv",
                     "market_data.parquet", "market_data.csv",
                     "equity.parquet", "chart_layers.parquet", "monthly_returns.csv",
                     "prop_firm_check.csv", "chart.html"):
            path = self.latest_dir / name
            if path.exists():
                path.unlink()
        self._write(self.latest_dir, run, include_chart=run.config["output"]["save_chart"],
                    snapshot_data=snapshot_data)

        row = {"run_id": run_id, "created_utc": stamp,
               "name": run.config["experiment"]["name"], "strategy": strategy,
               "source": run.source, "config_hash": config_hash(run.config, project_dir=self.project_dir),
               **{k: run.result.metrics.get(k) for k in
                  ["net_profit", "total_return", "number_of_trades", "win_rate", "profit_factor",
                   "expectancy", "max_drawdown", "sharpe", "sortino"]}}
        index_path = self.experiments_dir / "index.csv"
        old = pd.read_csv(index_path) if index_path.exists() else pd.DataFrame()
        pd.concat([old, pd.DataFrame([row])], ignore_index=True).to_csv(index_path, index=False)
        return destination

    def _write(self, folder: Path, run, include_chart: bool,
               snapshot_data: bool = False) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "config.yaml").write_text(dump_config(run.config, project_dir=self.project_dir), encoding="utf-8")
        (folder / "metrics.json").write_text(json.dumps(run.result.metrics, indent=2, default=str), encoding="utf-8")
        run.result.summary().rename("value").to_csv(folder / "metrics.csv")
        run.result.trades.to_csv(folder / "trades.csv", index=False)
        run.result.daily_pnl().to_csv(folder / "daily_pnl.csv")
        run.result.entry_log.to_csv(folder / "entry_log.csv", index=False)
        if not run.result.regime_log.empty:
            run.result.regime_log.to_csv(folder / "regime_log.csv", index=False)
        if snapshot_data or run.config["output"].get("save_market_data"):
            run.data.to_parquet(folder / "market_data.parquet", index=False,
                                row_group_size=8192)
        if snapshot_data:
            pd.DataFrame({
                "timestamp": run.result.equity_curve.index,
                "equity": run.result.equity_curve.to_numpy(),
                "drawdown": run.result.drawdown.to_numpy(),
            }).to_parquet(folder / "equity.parquet", index=False,
                          row_group_size=8192)
            equity = run.result.equity_curve
            local_months = equity.index.tz_localize(None).to_period("M") if equity.index.tz is not None else equity.index.to_period("M")
            month_ends = equity.groupby(local_months).last()
            if not month_ends.empty:
                previous = month_ends.shift(1).fillna(float(run.config["risk"]["initial_balance"]))
                pd.DataFrame({"month": month_ends.index.astype(str),
                              "return_pct": (month_ends.to_numpy() / previous.to_numpy() - 1) * 100,
                              "ending_equity": month_ends.to_numpy()}).to_csv(
                                  folder / "monthly_returns.csv", index=False)
            layers = getattr(run.result, "chart_layers", None)
            if isinstance(layers, pd.DataFrame) and len(layers.columns) > 1:
                layers.to_parquet(folder / "chart_layers.parquet", index=False,
                                  row_group_size=8192)
        if include_chart:
            run.result.plot_interactive(save_path=folder / "chart.html")

    def list(self) -> pd.DataFrame:
        path = self.experiments_dir / "index.csv"
        return pd.read_csv(path) if path.exists() else pd.DataFrame()
