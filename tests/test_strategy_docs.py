from pathlib import Path

from backtester.strategy_catalog import STRATEGIES


ROOT = Path(__file__).resolve().parents[1]
GUIDES = {
    "orb_retest": ROOT / "docs" / "STRATEGY_GUIDES_ORB_RETEST.md",
    "orb_vwap": ROOT / "docs" / "STRATEGY_GUIDES_ORB_VWAP.md",
    "orb_failed_breakout": ROOT / "docs" / "STRATEGY_GUIDES_ORB_FAILED_BREAKOUT.md",
    "mean_reversion": ROOT / "docs" / "STRATEGY_GUIDES_MEAN_REVERSION.md",
    "regime_analyzer": ROOT / "docs" / "STRATEGY_GUIDES_REGIME_ANALYZER.md",
    "vwap_sweep": ROOT / "docs" / "STRATEGY_GUIDES_VWAP_SWEEP.md",
}


def test_every_registered_strategy_has_a_guide():
    assert set(GUIDES) == set(STRATEGIES)
    assert all(path.is_file() for path in GUIDES.values())


def test_guides_name_every_configurable_parameter_and_filter():
    missing = {}
    for key, spec in STRATEGIES.items():
        text = GUIDES[key].read_text(encoding="utf-8")
        names = [*spec.parameter_defaults, *spec.filter_defaults]
        absent = [name for name in names if f"`{name}`" not in text]
        if absent:
            missing[key] = absent
    assert not missing, f"Undocumented strategy configuration: {missing}"
