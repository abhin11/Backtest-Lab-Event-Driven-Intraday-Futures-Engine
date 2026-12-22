import time

from fastapi.testclient import TestClient
import numpy as np
import pandas as pd

from backtester.api import create_app
from backtester.studies import run_cost_sensitivity, run_walk_forward
from backtester.validation import (
    bootstrap_sharpe_ci,
    compute_drawdown_episodes,
    compute_monthly_heatmap,
    monte_carlo_permutation,
)


def test_monte_carlo_and_bootstrap_sharpe_ci():
    trades = pd.DataFrame({"net_pnl": [150.0, -75.0, 200.0, 120.0, -50.0, 180.0]})
    mc = monte_carlo_permutation(trades, 25_000.0, n_simulations=50, max_drawdown_limit=500.0)
    assert mc["available"] is True
    assert mc["n_trades"] == 6
    assert mc["n_simulations"] == 50
    assert len(mc["fan"]["actual"]) == 6
    assert 0.0 <= mc["prob_breach_drawdown_limit"] <= 1.0

    days = pd.date_range("2026-01-05 15:55", periods=15, freq="B", tz="America/New_York")
    equity = pd.DataFrame({
        "timestamp": days,
        "equity": 25_000.0 + np.cumsum([100, -40, 80, 50, -20, 110, 60, -30, 90, 40, 75, -15, 85, 55, 65]),
    })
    ci = bootstrap_sharpe_ci(equity, n_bootstrap=100)
    assert ci["available"] is True
    assert ci["ci_lower"] <= ci["median_sharpe"] <= ci["ci_upper"]
    assert 0.0 <= ci["prob_positive"] <= 1.0


def test_drawdown_episodes_and_monthly_heatmap():
    stamps = pd.date_range("2026-01-05 09:30", periods=7, freq="min", tz="America/New_York")
    eq_df = pd.DataFrame({
        "timestamp": stamps,
        "equity": [10000.0, 10200.0, 9900.0, 10250.0, 10100.0, 10050.0, 10150.0],
    })
    dd = compute_drawdown_episodes(eq_df, limit=5)
    assert dd["available"] is True
    assert dd["total"] == 2
    assert dd["items"][0]["depth_dollars"] == 300.0
    assert dd["items"][0]["recovered"] is True
    assert dd["current"] is not None
    assert dd["current"]["recovered"] is False

    daily = pd.DataFrame({
        "date": ["2026-01-05", "2026-01-12", "2026-02-02"],
        "net_pnl": [200.0, -50.0, 300.0],
    })
    monthly = pd.DataFrame({
        "month": ["2026-01", "2026-02"],
        "return_pct": [0.6, 1.2],
    })
    heatmap = compute_monthly_heatmap(daily, monthly)
    assert heatmap["years"] == [2026]
    assert len(heatmap["cells"]) == 2
    assert heatmap["annual"][0]["net_pnl"] == 450.0


def test_studies_and_api_endpoints(tmp_path):
    (tmp_path / "input").mkdir()
    sessions = []
    for day_offset in range(16):
        day = pd.Timestamp("2026-01-05", tz="America/New_York") + pd.Timedelta(days=day_offset)
        if day.weekday() >= 5:
            continue
        bars = pd.date_range(day + pd.Timedelta(hours=9, minutes=30), periods=35, freq="min")
        for idx, ts in enumerate(bars):
            base = 5000.0 + (idx - 15) * 0.5
            sessions.append({
                "timestamp": ts,
                "open": base,
                "high": base + 1.0,
                "low": base - 1.0,
                "close": base + 0.25,
                "volume": 100,
            })
    pd.DataFrame(sessions).to_csv(tmp_path / "input" / "sample.csv", index=False)

    config = {
        "experiment": {"name": "Validation & Study Test"},
        "strategy": {
            "name": "orb_retest",
            "parameters": {"opening_range_minutes": 10, "confirmation_bars": 1},
            "filters": {"use_retest_filter": False, "use_opening_range_filter": False},
        },
        "data": {"source": "file", "path": "input/sample.csv", "interval": "1min", "target_timezone": "America/New_York"},
        "execution": {"commission_per_contract": 0.5, "slippage": 0.25},
        "risk": {"initial_balance": 25_000, "sizing_mode": "fixed", "fixed_quantity": 1},
        "output": {"save_chart": False},
    }

    client = TestClient(create_app(tmp_path))
    run_res = client.post("/api/v1/runs", json={"config": config})
    assert run_res.status_code == 201, run_res.text
    run_id = run_res.json()["run_id"]

    analytics = client.get(f"/api/v1/experiments/{run_id}/analytics").json()
    assert "monthly_heatmap" in analytics
    assert "drawdown_episodes" in analytics

    validation = client.get(f"/api/v1/experiments/{run_id}/validation?n_simulations=20&n_bootstrap=20")
    assert validation.status_code == 200, validation.text
    assert "monte_carlo" in validation.json()
    assert "bootstrap_sharpe" in validation.json()

    exp_dir = tmp_path / "experiments" / run_id
    cost = run_cost_sensitivity(
        exp_dir, project_dir=tmp_path, commission_values=[0.0, 1.0], slippage_values=[0.0, 0.25]
    )
    assert len(cost["rows"]) == 4

    wf = run_walk_forward(
        exp_dir,
        project_dir=tmp_path,
        candidates=[
            {"name": "OR10", "parameters": {"opening_range_minutes": 10}},
            {"name": "OR15", "parameters": {"opening_range_minutes": 15}},
        ],
        train_sessions=5,
        test_sessions=5,
        max_folds=2,
    )
    assert len(wf["folds"]) >= 1
    assert "aggregate_oos" in wf

    job_res = client.post(
        f"/api/v1/experiments/{run_id}/studies/cost-sensitivity",
        json={"commission_values": [0.0, 0.5], "slippage_values": [0.0]},
    )
    assert job_res.status_code == 202
    job_id = job_res.json()["job"]["job_id"]
    for _ in range(40):
        poll = client.get(f"/api/v1/studies/{job_id}").json()["job"]
        if poll["status"] in {"completed", "failed"}:
            break
        time.sleep(0.05)
    assert poll["status"] == "completed"
    assert len(client.get(f"/api/v1/experiments/{run_id}/studies").json()["jobs"]) >= 1

    # Async run queue + compare equity + exports
    async_res = client.post("/api/v1/runs/async", json={"config": config})
    assert async_res.status_code == 202
    async_job_id = async_res.json()["job"]["job_id"]
    for _ in range(40):
        run_poll = client.get(f"/api/v1/run-jobs/{async_job_id}").json()["job"]
        if run_poll["status"] in {"completed", "failed"}:
            break
        time.sleep(0.05)
    assert run_poll["status"] == "completed"
    run_id_2 = run_poll["run_id"]

    compared = client.post("/api/v1/compare", json={"run_ids": [run_id, run_id_2]})
    assert compared.status_code == 200
    runs_payload = compared.json()["runs"]
    assert len(runs_payload) == 2
    assert len(runs_payload[0]["equity"]) > 0
    assert runs_payload[0]["name"] == "Validation & Study Test"

    assert client.get(f"/api/v1/experiments/{run_id}/export/trades").status_code == 200
    assert client.get(f"/api/v1/experiments/{run_id}/export/metrics").status_code == 200
    assert client.get(f"/api/v1/experiments/{run_id}/export/config").status_code == 200

    eq_full = client.get(f"/api/v1/experiments/{run_id}/equity?view=full&limit=50")
    assert eq_full.status_code == 200
    assert eq_full.json()["view"] == "full"
    assert eq_full.json()["points"][0]["timestamp"] <= eq_full.json()["points"][-1]["timestamp"]

    # Zero-trade strategy (regime_analyzer) with save_chart=True must succeed
    regime_cfg = {
        "experiment": {"name": "Regime Analyzer Chart Test"},
        "strategy": {"name": "regime_analyzer", "parameters": {}, "filters": {}},
        "data": {"source": "file", "path": "input/sample.csv", "interval": "1min", "target_timezone": "America/New_York"},
        "output": {"save_chart": True},
    }
    regime_res = client.post("/api/v1/runs", json={"config": regime_cfg})
    assert regime_res.status_code == 201, regime_res.text
    regime_id = regime_res.json()["run_id"]
    regime_analytics = client.get(f"/api/v1/experiments/{regime_id}/analytics").json()
    assert regime_analytics["regime_total"] > 0
    perf_res = client.get(f"/api/v1/experiments/{run_id}/regime-performance?analyzer_id={regime_id}")
    assert perf_res.status_code == 200, perf_res.text
    perf_payload = perf_res.json()
    assert perf_payload["source_match"] is True
    assert "analyzer_start" in perf_payload
    assert "analyzer_end" in perf_payload
