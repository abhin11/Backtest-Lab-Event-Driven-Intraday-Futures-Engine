from __future__ import annotations

import pandas as pd

from research import daily_research_log as daily


def _session(count: int) -> pd.DataFrame:
    return pd.DataFrame({"timestamp": pd.date_range(
        "2026-11-05 09:30", periods=count, freq="1min", tz="America/New_York")})


def test_opening_is_logged_before_outcome_and_missing_bars_never_become_zero_pnl():
    opening = _session(30)
    assert not daily._complete_opening(opening.iloc[:-1])
    assert daily._complete_opening(opening)
    row = daily._record("2026-11-05", opening, {"regime": "mixed", "efficiency": 0.2},
                        source="ninjatrader_export")
    assert row["data_status"] == "opening_ready"
    assert row["regime"] == "mixed"
    assert row["orb7_net_pnl"] is None
    assert row["mr7_net_pnl"] is None

    full = _session(390)
    empty = pd.DataFrame(columns=["entry_time", "net_pnl", "r_multiple", "exit_reason"])
    row = daily._record("2026-11-05", full, {"regime": "mixed"},
                        source="ninjatrader_export", orb_trades=empty, mr_trades=empty)
    assert row["data_status"] == "session_complete"
    assert row["orb7_trades"] == 0
    assert row["orb7_net_pnl"] == 0
    assert row["better_after_close"] == "tie"


def test_shadow_configs_are_the_saved_seven_point_cases():
    orb = daily._strategy_config("orb7")
    mr = daily._strategy_config("mr7")
    assert orb["strategy"]["parameters"]["risk_reward_multiple"] == 2.5
    assert mr["strategy"]["parameters"]["fixed_stop_r_multiple"] == 2.5
    assert mr["strategy"]["filters"]["use_fixed_point_target"] is True
    for cfg in (orb, mr):
        assert cfg["strategy"]["filters"]["use_fixed_point_stop"] is True
        assert cfg["strategy"]["parameters"]["fixed_stop_points"] == 7
        assert cfg["risk"]["fixed_quantity"] == 3
        assert cfg["risk"]["max_daily_loss"] == 250
        assert cfg["risk"]["max_risk_per_trade"] == 250
        assert cfg["execution"]["slippage"] == 0


def test_repeated_backfill_does_not_overwrite_a_newer_export(tmp_path, monkeypatch):
    monkeypatch.setattr(daily, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(daily, "LOG_PATH", tmp_path / "daily_research_log.csv")
    old = dict.fromkeys(daily.LOG_COLUMNS)
    old.update(date="2026-11-05", source="monthly_backfill", data_status="session_complete",
               orb7_net_pnl=10)
    new = dict(old, source="ninjatrader_export", orb7_net_pnl=20)
    daily._save_rows([old])
    daily._save_rows([new])
    daily._save_rows([old])
    stored = pd.read_csv(daily.LOG_PATH)
    assert len(stored) == 1
    assert stored.loc[0, "source"] == "ninjatrader_export"
    assert stored.loc[0, "orb7_net_pnl"] == 20
