import json
import socket

from fastapi.testclient import TestClient
import pandas as pd
import backtester.api as api_module

from backtester.api import _window, create_app
from backtester.experiments import ExperimentStore
from backtester.runner import run_backtest
from backtester.launch import choose_port


def _sample_project(tmp_path):
    (tmp_path / "input").mkdir()
    timestamps = pd.date_range("2026-01-05 09:30", periods=65,
                               freq="min", tz="America/New_York")
    bars = pd.DataFrame({
        "timestamp": timestamps,
        "open": 5000.0, "high": 5001.0, "low": 4999.0,
        "close": 5000.0, "volume": 100,
    })
    bars.to_csv(tmp_path / "input" / "sample.csv", index=False)
    config = {
        "experiment": {"name": "API parity test"},
        "strategy": {"name": "orb_retest"},
        "data": {"source": "file", "path": "input/sample.csv",
                 "interval": "1min", "target_timezone": "America/New_York"},
        "output": {"save_chart": False},
    }
    return config, bars


def test_config_picker_excludes_daily_log_settings(tmp_path):
    folder = tmp_path / "configs"
    folder.mkdir()
    (folder / "default.yaml").write_text("strategy:\n  name: orb_vwap\ndata:\n  source: file\n")
    (folder / "daily_research.yaml").write_text("export_folder: input/daily_exports\n")
    names = TestClient(create_app(tmp_path)).get("/api/v1/configs").json()["names"]
    assert names == ["default.yaml"]


def test_data_picker_lists_existing_files_without_loading_bars(tmp_path):
    input_dir = tmp_path / "input"
    (input_dir / "mes_monthly").mkdir(parents=True)
    (input_dir / "MES 12-26.Last.txt").write_text("sample")
    (input_dir / "mes_monthly" / "MES_DEC_26.txt").write_text("sample")
    (input_dir / "notes.md").write_text("not market data")
    payload = TestClient(create_app(tmp_path)).get("/api/v1/data-files").json()
    assert payload["has_continuous_mes"] is True
    assert {(item["path"], item["category"]) for item in payload["files"]} == {
        ("input/MES 12-26.Last.txt", "Quarterly MES"),
        ("input/mes_monthly/MES_DEC_26.txt", "Monthly MES"),
    }


def test_vwap_sweep_is_selectable_and_its_setup_switches_are_independent(tmp_path):
    config, _ = _sample_project(tmp_path)
    config["strategy"] = {"name": "vwap_sweep", "parameters": {},
                          "filters": {"use_sweep_setup": False,
                                      "use_trend_pullback_setup": True}}
    client = TestClient(create_app(tmp_path))
    catalog = client.get("/api/v1/strategies").json()["strategies"]
    assert any(item["key"] == "vwap_sweep" for item in catalog)
    validated = client.post("/api/v1/configs/validate", json={"config": config})
    assert validated.status_code == 200, validated.text
    filters = validated.json()["config"]["strategy"]["filters"]
    assert filters["use_sweep_setup"] is False
    assert filters["use_trend_pullback_setup"] is True
    result = client.post("/api/v1/runs", json={"config": config})
    assert result.status_code == 201, result.text


def test_api_uses_engine_results_and_saves_exact_chart_data(tmp_path):
    config, _ = _sample_project(tmp_path)
    expected = run_backtest(config, project_dir=tmp_path).result
    client = TestClient(create_app(tmp_path))

    response = client.post("/api/v1/runs", json={"config": config})
    assert response.status_code == 201, response.text
    created = response.json()
    run_id = created["run_id"]
    assert created["metrics"]["net_profit"] == expected.metrics["net_profit"]
    assert created["metrics"]["number_of_trades"] == len(expected.trades)

    summary = client.get(f"/api/v1/experiments/{run_id}").json()
    assert summary["has_market_data"] and summary["has_equity"]
    assert summary["config"]["data"]["path"] == "input/sample.csv"
    assert client.get("/api/v1/experiments").json()["total"] == 1
    assert client.get(f"/api/v1/experiments/{run_id}/trades").json()["total"] == len(expected.trades)

    chart = client.get(f"/api/v1/experiments/{run_id}/chart?limit=10").json()
    assert chart["total_bars"] == 65
    assert chart["truncated"] is True
    assert [bar["bar_index"] for bar in chart["bars"]] == list(range(55, 65))
    assert chart["bars"][-1]["close"] == 5000.0
    equity = client.get(f"/api/v1/experiments/{run_id}/equity?limit=10").json()
    assert equity["total_points"] == len(expected.equity_curve)
    assert equity["points"][-1]["equity"] == expected.equity_curve.iloc[-1]


def test_old_experiment_without_snapshot_remains_readable(tmp_path):
    config, _ = _sample_project(tmp_path)
    run = run_backtest(config, project_dir=tmp_path)
    saved = ExperimentStore(tmp_path).save(run)
    client = TestClient(create_app(tmp_path))

    assert client.get(f"/api/v1/experiments/{saved.name}").status_code == 200
    assert client.get(f"/api/v1/experiments/{saved.name}/trades").status_code == 200
    missing_chart = client.get(f"/api/v1/experiments/{saved.name}/chart")
    assert missing_chart.status_code == 409
    assert "not saved" in missing_chart.json()["detail"]
    assert client.get("/api/v1/experiments/invalid/path").status_code == 404


def test_repeated_save_preserves_both_experiments(tmp_path):
    config, _ = _sample_project(tmp_path)
    run = run_backtest(config, project_dir=tmp_path)
    store = ExperimentStore(tmp_path)
    first = store.save(run)
    second = store.save(run)
    assert first != second
    assert first.exists() and second.exists()
    assert len(store.list()) == 2


def test_upload_reuses_normal_data_loader_and_catalog(tmp_path):
    config, bars = _sample_project(tmp_path)
    client = TestClient(create_app(tmp_path))
    response = client.post("/api/v1/runs/upload", data={"config_json": json.dumps(config)},
                           files={"file": ("sample.csv", bars.to_csv(index=False), "text/csv")})
    assert response.status_code == 201, response.text
    saved = client.get(f"/api/v1/experiments/{response.json()['run_id']}").json()
    assert saved["config"]["data"]["source"] == "upload"
    assert any(item["key"] == "orb_vwap" for item in client.get("/api/v1/strategies").json()["strategies"])


def test_parquet_window_keeps_original_bar_indices(tmp_path):
    timestamps = pd.date_range("2026-01-01", periods=20000, freq="min", tz="UTC")
    path = tmp_path / "bars.parquet"
    pd.DataFrame({"timestamp": timestamps, "open": 1.0, "high": 2.0,
                  "low": 0.0, "close": 1.0, "volume": 1}).to_parquet(
        path, index=False, row_group_size=8192)
    frame, truncated, total = _window(
        path, columns=["timestamp", "open", "high", "low", "close", "volume"],
        start=timestamps[12000], end=timestamps[12010], limit=3)
    assert total == 20000
    assert truncated is True
    assert frame["bar_index"].tolist() == [12000, 12001, 12002]


def test_built_frontend_is_served_without_masking_api(tmp_path):
    frontend = tmp_path / "frontend" / "dist"
    frontend.mkdir(parents=True)
    (frontend / "index.html").write_text("<html>Research Studio</html>", encoding="utf-8")
    client = TestClient(create_app(tmp_path))
    assert client.get("/").status_code == 200
    assert "Research Studio" in client.get("/").text
    assert client.get("/api/v1/health").json()["status"] == "ok"


def test_monthly_pnl_aggregates_saved_daily_engine_artifact(tmp_path):
    config, _ = _sample_project(tmp_path)
    saved = ExperimentStore(tmp_path).save(run_backtest(config, project_dir=tmp_path))
    pd.DataFrame({"date": ["2026-01-05", "2026-01-06", "2026-02-02"],
                  "net_pnl": [12.5, -2.0, 7.0]}).to_csv(saved / "daily_pnl.csv", index=False)
    client = TestClient(create_app(tmp_path))
    response = client.get(f"/api/v1/experiments/{saved.name}/monthly-pnl")
    assert response.status_code == 200
    assert response.json()["months"] == [
        {"month": "2026-01", "net_pnl": 10.5},
        {"month": "2026-02", "net_pnl": 7.0},
    ]


def test_config_validation_and_save_keep_independent_filters(tmp_path):
    config, _ = _sample_project(tmp_path)
    config["strategy"] = {"name": "orb_vwap", "parameters": {"fixed_stop_points": 7},
                          "filters": {"use_ema_slope_filter": False, "use_vwap_filter": True}}
    client = TestClient(create_app(tmp_path))
    validated = client.post("/api/v1/configs/validate", json={"config": config})
    assert validated.status_code == 200, validated.text
    filters = validated.json()["config"]["strategy"]["filters"]
    assert filters["use_ema_slope_filter"] is False
    assert filters["use_vwap_filter"] is True
    saved = client.post("/api/v1/configs", json={"name": "my_variant.yaml", "config": config})
    assert saved.status_code == 201, saved.text
    assert client.get("/api/v1/configs/my_variant.yaml").json()["config"]["strategy"]["filters"] == filters
    assert client.post("/api/v1/configs", json={"name": "my_variant.yaml", "config": config}).status_code == 409


def test_chart_layers_and_comparison_use_saved_python_results(tmp_path):
    config, _ = _sample_project(tmp_path)
    config["strategy"] = {"name": "orb_vwap", "filters": {"use_adaptive_or_filter": False}}
    config["output"] = {"save_chart": False}
    client = TestClient(create_app(tmp_path))
    ids = []
    for _ in range(2):
        response = client.post("/api/v1/runs", json={"config": config})
        assert response.status_code == 201, response.text
        ids.append(response.json()["run_id"])
    chart = client.get(f"/api/v1/experiments/{ids[0]}/chart?limit=65").json()
    assert len(chart["layers"]) == len(chart["bars"]) == 65
    assert chart["layers"][29]["or_high"] is None
    assert chart["layers"][30]["or_high"] == 5001.0
    assert chart["layers"][30]["or_low"] == 4999.0
    assert chart["layers"][30]["vwap"] == 5000.0
    comparison = client.post("/api/v1/compare", json={"run_ids": ids}).json()
    assert [row["run_id"] for row in comparison["runs"]] == ids
    assert comparison["runs"][0]["metrics"] == comparison["runs"][1]["metrics"]
    analytics = client.get(f"/api/v1/experiments/{ids[0]}/analytics").json()
    assert analytics["monthly_returns"][0]["month"] == "2026-01"
    assert analytics["monthly_returns"][0]["return_pct"] == 0.0


def test_mean_reversion_layers_are_extracted_without_orb_fields(tmp_path):
    config, _ = _sample_project(tmp_path)
    config["strategy"] = {"name": "mean_reversion"}
    client = TestClient(create_app(tmp_path))
    response = client.post("/api/v1/runs", json={"config": config})
    assert response.status_code == 201, response.text
    chart = client.get(f"/api/v1/experiments/{response.json()['run_id']}/chart?limit=65").json()
    assert "vwap" in chart["layers"][0]
    assert "upper_band" in chart["layers"][0]
    assert "or_high" not in chart["layers"][0]


def test_launcher_chooses_another_port_when_preferred_is_busy():
    with socket.socket() as occupied:
        occupied.bind(("127.0.0.1", 0))
        preferred = occupied.getsockname()[1]
        assert choose_port(preferred) != preferred


def test_local_data_cache_reuses_unchanged_file_and_invalidates_on_change(tmp_path, monkeypatch):
    config, bars = _sample_project(tmp_path)
    client = TestClient(create_app(tmp_path))
    calls = 0
    original = api_module.load_market_data

    def counted(*args, **kwargs):
        nonlocal calls
        calls += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(api_module, "load_market_data", counted)
    first = client.post("/api/v1/runs", json={"config": config})
    assert first.status_code == 201, first.text
    assert first.json()["source"].endswith("sample.csv")
    config["strategy"]["filters"] = {"use_confirmation_filter": False}
    second = client.post("/api/v1/runs", json={"config": config})
    assert second.status_code == 201, second.text
    assert calls == 1

    bars["close"] = 5000.25
    bars.to_csv(tmp_path / "input" / "sample.csv", index=False)
    third = client.post("/api/v1/runs", json={"config": config})
    assert third.status_code == 201, third.text
    assert calls == 2
    chart = client.get(f"/api/v1/experiments/{third.json()['run_id']}/chart?limit=1").json()
    assert chart["bars"][0]["close"] == 5000.25


def test_regime_performance_uses_only_labels_known_before_entry(tmp_path):
    config, _ = _sample_project(tmp_path)
    store = ExperimentStore(tmp_path)
    target = store.save(run_backtest(config, project_dir=tmp_path))
    analyzer_config = {**config, "strategy": {"name": "regime_analyzer"}}
    analyzer = store.save(run_backtest(analyzer_config, project_dir=tmp_path))
    pd.DataFrame([{"date": "2026-01-05", "analysis_time": "2026-01-05T10:00:00-05:00",
                   "regime": "directional_expansion"}]).to_csv(analyzer / "regime_log.csv", index=False)
    pd.DataFrame({"entry_time": ["2026-01-05T09:59:00-05:00",
                                 "2026-01-05T10:01:00-05:00",
                                 "2026-01-05T10:15:00-05:00"],
                  "net_pnl": [100.0, 20.0, -5.0]}).to_csv(target / "trades.csv", index=False)
    client = TestClient(create_app(tmp_path))
    result = client.get(f"/api/v1/experiments/{target.name}/regime-performance",
                        params={"analyzer_id": analyzer.name})
    assert result.status_code == 200, result.text
    body = result.json()
    assert body["source_match"] is True
    assert body["included_trades"] == 2
    assert body["excluded_pre_analysis"] == 1
    assert body["groups"] == [{"regime": "directional_expansion", "trades": 2,
                               "net_pnl": 15.0, "expectancy": 7.5, "win_rate": 0.5}]
