"""AI Strategy Studio: generate, refine, validate, smoke-test, and register custom strategies."""

from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any

import numpy as np
import pandas as pd
import yaml

from .configuration import dump_config, normalize_config
from .custom_strategies import (
    CUSTOM_KEY_RE,
    custom_strategies_dir,
    extract_custom_spec_payload,
)
from .engine import BacktestConfig, Backtester
from .llm import generate_text
from .strategy_catalog import STRATEGIES, get_strategy_spec


SYSTEM_PROMPT = """You are an expert quantitative trading engineer building strategies for Backtest Lab.
Generate ONLY causal, leak-free Python trading strategies that work on 1-minute or 5-minute OHLCV DataFrames.

STRICT STRATEGY API CONTRACT:
1. Allowed imports ONLY:
   from __future__ import annotations
   from datetime import time
   import math
   import numpy as np
   import pandas as pd
   from backtester.strategy import BUY, CLOSE, NONE, OrderIntent, Strategy

2. Required exports in the Python file:
   - A Strategy subclass overriding:
     * on_start(self, data: pd.DataFrame) -> None  (precompute vectorized indicators cleanly on `data`)
     * on_bar(self, data: pd.DataFrame, i: int) -> OrderIntent | str
       CRITICAL: Never look ahead beyond bar `i`. Engine fills BUY/SELL/CLOSE at the OPEN of bar `i + 1`.
       CRITICAL: If an indicator is NaN/pd.NA or zero volume causes NaN VWAP, guard safely with pd.isna(...) and NEVER call float(pd.NA).
       CRITICAL: When setting fixed/structural stop_loss: for BUY stop_loss < bar close; for SELL stop_loss > bar close (or pass stop_distance > 0 instead).
   - `STRATEGY_SPEC = {`
       `"key": "custom_<snake_case>",`
       `"label": "Human Friendly Title",`
       `"description": "Concise 1-sentence summary",`
       `"required_data_interval": "1min",`  # "1min", "5min", or None
       `"parameters": { ... },`             # Flat dict of int/float/str/bool defaults
       `"filters": { ... },`                # Flat dict of bool toggle defaults
     `}`
   - `def build_strategy(values: dict) -> Strategy:` constructing the Strategy subclass from `values` (merged parameters + filters).

3. Required YAML configuration format (Backtest Lab v1):
   version: 1
   experiment:
     name: "<Strategy Name>"
     tags: [ai_generated]
   strategy:
     name: "<same custom_* key>"
     parameters: { ... }
     filters: { ... }
   data:
     source: file
     path: "<chosen dataset path>"
     format: auto
     timestamp_column: timestamp
     source_timezone: "<UTC or Asia/Kolkata>"
     target_timezone: "<America/New_York or Asia/Kolkata>"
     timestamps_are_bar_end: true/false
     source_bar_interval: 1min
     interval: 1min
   execution:
     fill_model: next_bar_open
     intrabar_priority: stop
     commission_per_order: 0.0
     commission_per_contract: 0.0
     spread: 0.0
     slippage: 0.0
     tick_size: 0.25  # or 0.05 for Nifty
     point_multiplier: 5.0  # or 1.0 for Nifty
     whole_contracts: true
     close_open_position_at_end: false
   risk:
     initial_balance: 25000
     sizing_mode: fixed
     risk_per_trade_pct: 0.25
     fixed_quantity: 1
     max_risk_per_trade: null
     max_daily_loss: null
     max_drawdown: null
     max_trades_per_day: 2
     max_consecutive_losses_per_day: 1
   output:
     latest_dir: output
     experiments_dir: experiments
     save_market_data: false
     save_chart: true

RESPONSE FORMAT:
Return a single valid JSON object (no markdown outside JSON, or inside ```json``` fence) with EXACT keys:
{
  "strategy_key": "custom_<snake_case>",
  "label": "Short Name",
  "description": "1-sentence description",
  "summary": "Clear bulleted English explanation of entry rules, stops/targets, and filters",
  "python_code": "<complete self-contained Python file string>",
  "yaml_config": "<complete YAML string>"
}
"""


MARKET_PRESETS: dict[str, str] = {
    "mes": (
        "Target market: US Micro E-mini S&P 500 (MES) on 1-min bars. "
        "Data file: `input/MES 12-26.Last.txt` (`source_timezone: UTC`, `target_timezone: America/New_York`, "
        "`timestamps_are_bar_end: true`, `tick_size: 0.25`, `point_multiplier: 5.0`, regular hours `09:30`–`16:00` ET)."
    ),
    "nifty": (
        "Target market: India NSE NIFTY 50 Index (spot, zero volume!) on 1-min bars. "
        "Data file: `input/nifty/NIFTY50_2023_2026_ist.parquet` (`source_timezone: Asia/Kolkata`, "
        "`target_timezone: Asia/Kolkata`, `timestamps_are_bar_end: false`, `tick_size: 0.05`, "
        "`point_multiplier: 1.0`, regular hours `09:15`–`15:30` IST). Do NOT require volume > 0."
    ),
}


def _slugify_key(raw: str) -> str:
    cleaned = re.sub(r"[^a-z0-9_]+", "_", (raw or "strategy").lower()).strip("_")
    if not cleaned.startswith("custom_"):
        cleaned = f"custom_{cleaned}"
    cleaned = re.sub(r"_+", "_", cleaned)[:48].rstrip("_")
    if not CUSTOM_KEY_RE.fullmatch(cleaned):
        cleaned = "custom_ai_strategy"
    if cleaned in STRATEGIES:
        cleaned = f"{cleaned}_v2"
    return cleaned


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    text = (raw_text or "").strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.DOTALL | re.IGNORECASE)
    if fence:
        text = fence.group(1).strip()
    else:
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end > start:
            text = text[start : end + 1]
    try:
        parsed = json.loads(text)
    except ValueError as exc:
        raise ValueError(f"Model did not return valid JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ValueError("Model JSON output must be an object.")
    return parsed


def build_starter_template(market: str = "mes", strategy_key: str = "custom_ema_rsi_orb") -> dict[str, Any]:
    """Return a ready-to-edit custom Strategy + YAML starter draft (works with zero API keys)."""
    key = _slugify_key(strategy_key)
    is_nifty = market == "nifty"
    session_start = "09:15" if is_nifty else "09:30"
    session_end = "15:30" if is_nifty else "16:00"
    flat_time = "15:20" if is_nifty else "15:50"
    data_path = "input/nifty/NIFTY50_2023_2026_ist.parquet" if is_nifty else "input/MES 12-26.Last.txt"
    src_tz = "Asia/Kolkata" if is_nifty else "UTC"
    tgt_tz = "Asia/Kolkata" if is_nifty else "America/New_York"
    tick = 0.05 if is_nifty else 0.25
    mult = 1.0 if is_nifty else 5.0
    bar_end = "false" if is_nifty else "true"
    stop_pts = 30.0 if is_nifty else 7.0

    python_code = f'''"""AI Starter Strategy: EMA Pullback Breakout."""

from __future__ import annotations

from datetime import time
import math
import numpy as np
import pandas as pd

from backtester.strategy import BUY, CLOSE, NONE, OrderIntent, Strategy


class CustomEmaBreakoutStrategy(Strategy):
    name = "AI EMA Trend Breakout"

    def __init__(
        self,
        session_start: str = "{session_start}",
        session_end: str = "{session_end}",
        force_flat_time: str = "{flat_time}",
        ema_period: int = 20,
        lookback_bars: int = 15,
        stop_points: float = {stop_pts},
        risk_reward_multiple: float = 2.0,
        use_ema_filter: bool = True,
        trade_long: bool = True,
        trade_short: bool = True,
    ):
        self.session_start = time.fromisoformat(str(session_start))
        self.session_end = time.fromisoformat(str(session_end))
        self.force_flat_time = time.fromisoformat(str(force_flat_time))
        self.ema_period = int(ema_period)
        self.lookback_bars = int(lookback_bars)
        self.stop_points = float(stop_points)
        self.risk_reward_multiple = float(risk_reward_multiple)
        self.use_ema_filter = bool(use_ema_filter)
        self.trade_long = bool(trade_long)
        self.trade_short = bool(trade_short)
        self._ema = None
        self._roll_high = None
        self._roll_low = None

    def on_start(self, data: pd.DataFrame) -> None:
        close = pd.to_numeric(data["close"], errors="coerce")
        high = pd.to_numeric(data["high"], errors="coerce")
        low = pd.to_numeric(data["low"], errors="coerce")
        self._ema = close.ewm(span=self.ema_period, adjust=False, min_periods=self.ema_period).mean()
        self._roll_high = high.shift(1).rolling(self.lookback_bars).max()
        self._roll_low = low.shift(1).rolling(self.lookback_bars).min()

    def on_bar(self, data: pd.DataFrame, i: int):
        ts = data.iloc[i]["timestamp"]
        bar_time = ts.time()
        if bar_time >= self.force_flat_time or bar_time >= self.session_end:
            return CLOSE
        if bar_time < self.session_start or i < self.lookback_bars:
            return NONE

        close = float(data.iloc[i]["close"])
        ema = self._ema.iloc[i]
        hi = self._roll_high.iloc[i]
        lo = self._roll_low.iloc[i]
        if pd.isna(hi) or pd.isna(lo) or (self.use_ema_filter and pd.isna(ema)):
            return NONE

        if self.trade_long and close > float(hi) and (not self.use_ema_filter or close > float(ema)):
            return OrderIntent(
                BUY,
                stop_distance=self.stop_points,
                risk_reward=self.risk_reward_multiple,
                metadata={{"ema": None if pd.isna(ema) else float(ema)}},
            )
        if self.trade_short and close < float(lo) and (not self.use_ema_filter or close < float(ema)):
            return OrderIntent(
                "SELL",
                stop_distance=self.stop_points,
                risk_reward=self.risk_reward_multiple,
                metadata={{"ema": None if pd.isna(ema) else float(ema)}},
            )
        return NONE


STRATEGY_SPEC = {{
    "key": "{key}",
    "label": "AI EMA Trend Breakout",
    "description": "Breaks above/below prior N-bar range aligned with EMA slope and fixed stop/RR target.",
    "required_data_interval": "1min",
    "parameters": {{
        "session_start": "{session_start}",
        "session_end": "{session_end}",
        "force_flat_time": "{flat_time}",
        "ema_period": 20,
        "lookback_bars": 15,
        "stop_points": {stop_pts},
        "risk_reward_multiple": 2.0,
        "trade_long": True,
        "trade_short": True,
    }},
    "filters": {{
        "use_ema_filter": True,
    }},
}}


def build_strategy(values: dict) -> Strategy:
    return CustomEmaBreakoutStrategy(**values)
'''

    yaml_config = f'''version: 1
experiment:
  name: AI EMA Trend Breakout
  tags: [ai_generated]
strategy:
  name: {key}
  parameters:
    session_start: "{session_start}"
    session_end: "{session_end}"
    force_flat_time: "{flat_time}"
    ema_period: 20
    lookback_bars: 15
    stop_points: {stop_pts}
    risk_reward_multiple: 2.0
    trade_long: true
    trade_short: true
  filters:
    use_ema_filter: true
data:
  source: file
  path: {data_path}
  format: auto
  timestamp_column: timestamp
  source_timezone: {src_tz}
  target_timezone: {tgt_tz}
  timestamps_are_bar_end: {bar_end}
  source_bar_interval: 1min
  interval: 1min
execution:
  fill_model: next_bar_open
  intrabar_priority: stop
  commission_per_order: 0.0
  commission_per_contract: 0.0
  spread: 0.0
  slippage: 0.0
  tick_size: {tick}
  point_multiplier: {mult}
  whole_contracts: true
  close_open_position_at_end: false
risk:
  initial_balance: 25000
  sizing_mode: fixed
  risk_per_trade_pct: 0.25
  fixed_quantity: 1
  max_risk_per_trade: null
  max_daily_loss: null
  max_drawdown: null
  max_trades_per_day: 2
  max_consecutive_losses_per_day: 1
output:
  latest_dir: output
  experiments_dir: experiments
  save_market_data: false
  save_chart: true
'''
    return {
        "strategy_key": key,
        "label": "AI EMA Trend Breakout",
        "description": "Breaks above/below prior N-bar range aligned with EMA and fixed stop/RR target.",
        "summary": (
            f"• Entries: Buys breakout above prior 15-bar high above EMA(20), shorts breakdown below prior 15-bar low below EMA(20).\n"
            f"• Risk: Fixed {stop_pts}-point stop with 2.0R profit target, max 2 trades/day.\n"
            f"• Session: {session_start}–{session_end} ({tgt_tz}), flattens at {flat_time}."
        ),
        "python_code": python_code,
        "yaml_config": yaml_config,
    }


def _smoke_bars(tz: str, zero_volume: bool = False) -> pd.DataFrame:
    ts = pd.date_range("2026-01-02 09:15", periods=150, freq="1min", tz=tz)
    t = np.arange(150, dtype=float)
    base = 1000.0 + np.sin(t / 7.0) * 8.0 + t * 0.12
    return pd.DataFrame({
        "timestamp": ts,
        "open": base,
        "high": base + 2.5,
        "low": base - 2.5,
        "close": base + np.cos(t / 5.0) * 1.5,
        "volume": np.zeros(150) if zero_volume else np.full(150, 1000.0),
    })


def verify_strategy_draft(
    python_code: str,
    yaml_config: str,
    *,
    root: Path | None = None,
) -> dict[str, Any]:
    """Validate Python AST, STRATEGY_SPEC, YAML schema, and run synthetic smoke backtests."""
    spec_payload = extract_custom_spec_payload(python_code)
    parsed_yaml = yaml.safe_load(yaml_config or "")
    if not isinstance(parsed_yaml, dict):
        raise ValueError("YAML configuration must be a mapping.")

    strategy_block = parsed_yaml.get("strategy") or {}
    if not isinstance(strategy_block, dict):
        raise ValueError("YAML must define a `strategy` mapping.")

    key = spec_payload["key"]
    if key in STRATEGIES:
        raise ValueError(f"Key '{key}' collides with a built-in strategy.")
    if strategy_block.get("name") != key:
        raise ValueError(
            f"YAML `strategy.name` ('{strategy_block.get('name')}') must match Python STRATEGY_SPEC['key'] ('{key}')."
        )

    params = {**spec_payload["parameter_defaults"], **dict(strategy_block.get("parameters") or {})}
    filters = {**spec_payload["filter_defaults"], **dict(strategy_block.get("filters") or {})}
    unknown_filters = set(strategy_block.get("filters") or {}) - set(spec_payload["filter_defaults"])
    if unknown_filters:
        raise ValueError(f"YAML uses unknown filters: {', '.join(sorted(unknown_filters))}")

    strategy_instance = spec_payload["factory"]({**params, **filters})

    # Smoke-test in-memory on both NY volume bars and zero-volume IST bars
    total_smoke_trades = 0
    for tz, zero_vol in (("America/New_York", False), ("Asia/Kolkata", True)):
        inst = spec_payload["factory"]({**params, **filters})
        bars = _smoke_bars(tz, zero_volume=zero_vol)
        res = Backtester(
            config=BacktestConfig(initial_balance=25_000.0, fixed_quantity=1.0, integer_quantity=True)
        ).run(inst, bars)
        total_smoke_trades += int(res.metrics.get("number_of_trades") or 0)

    # Validate full YAML config keys without requiring custom file on disk yet
    temp_check = {**parsed_yaml, "strategy": {"name": "orb_retest", "parameters": {}, "filters": {}}}
    normalized_shell = normalize_config(temp_check, project_dir=root)
    normalized_shell["strategy"] = {"name": key, "parameters": params, "filters": filters}

    return {
        "valid": True,
        "strategy_key": key,
        "label": spec_payload["label"],
        "description": spec_payload["description"],
        "smoke_trades": total_smoke_trades,
        "yaml_valid": True,
        "normalized_config": normalized_shell,
        "strategy_class": strategy_instance.__class__.__name__,
    }


def generate_strategy_draft(
    root: Path,
    *,
    prompt: str,
    market: str = "mes",
    existing_python: str = "",
    existing_yaml: str = "",
    feedback: str = "",
    llm_caller=generate_text,
) -> dict[str, Any]:
    """Ask the configured LLM to synthesize or refine a Backtest Lab Python strategy + YAML."""
    if not prompt.strip() and not feedback.strip():
        raise ValueError("Describe the trading strategy in English first.")

    market_context = MARKET_PRESETS.get(market, MARKET_PRESETS["mes"])
    if existing_python.strip() and feedback.strip():
        user_prompt = (
            f"{market_context}\n\n"
            f"ORIGINAL IDEA:\n{prompt.strip()}\n\n"
            f"CURRENT PYTHON CODE:\n```python\n{existing_python}\n```\n\n"
            f"CURRENT YAML:\n```yaml\n{existing_yaml}\n```\n\n"
            f"REQUESTED CHANGE / FIX:\n{feedback.strip()}\n\n"
            "Update python_code, yaml_config, and summary to address the request and ensure full causal compliance."
        )
    else:
        user_prompt = (
            f"{market_context}\n\n"
            f"USER STRATEGY DESCRIPTION:\n{prompt.strip()}\n\n"
            "Create a clean, causal Strategy implementation, complete STRATEGY_SPEC, and matching Backtest Lab YAML."
        )

    res = llm_caller(root, system_prompt=SYSTEM_PROMPT, user_prompt=user_prompt)
    parsed = _extract_json_object(res["text"])

    key = _slugify_key(str(parsed.get("strategy_key") or parsed.get("label") or "custom_ai_strategy"))
    python_code = str(parsed.get("python_code") or "").strip()
    yaml_config = str(parsed.get("yaml_config") or "").strip()
    label = str(parsed.get("label") or key).strip()
    description = str(parsed.get("description") or "").strip()
    summary = str(parsed.get("summary") or "").strip()

    if not python_code or not yaml_config:
        raise ValueError("Model response missed python_code or yaml_config.")

    # Validate & smoke-test immediately so UI shows exact pass/fail status
    verification: dict[str, Any]
    try:
        verification = verify_strategy_draft(python_code, yaml_config, root=root)
        verification["error"] = None
    except Exception as exc:
        verification = {"valid": False, "error": str(exc)}

    return {
        "strategy_key": verification.get("strategy_key", key),
        "label": verification.get("label", label),
        "description": verification.get("description", description),
        "summary": summary,
        "python_code": python_code,
        "yaml_config": yaml_config,
        "verification": verification,
        "provider": res.get("provider"),
        "model": res.get("model"),
    }


def save_custom_strategy(
    root: Path,
    *,
    python_code: str,
    yaml_config: str,
    overwrite: bool = True,
) -> dict[str, Any]:
    """Verify and write custom strategy Python module + YAML config preset to disk."""
    verification = verify_strategy_draft(python_code, yaml_config, root=root)
    key = verification["strategy_key"]

    strat_dir = custom_strategies_dir(root)
    strat_dir.mkdir(parents=True, exist_ok=True)
    py_path = strat_dir / f"{key}.py"
    if py_path.exists() and not overwrite:
        raise FileExistsError(f"Custom strategy '{key}' already exists.")
    py_path.write_text(python_code.rstrip() + "\n", encoding="utf-8")

    # Confirm catalog resolves the saved strategy
    spec = get_strategy_spec(key, project_dir=root)
    yaml_name = f"{key}.yaml"
    cfg_dir = root / "configs"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    yaml_path = cfg_dir / yaml_name
    yaml_path.write_text(dump_config(verification["normalized_config"], project_dir=root), encoding="utf-8")

    return {
        "saved": True,
        "strategy_key": spec.key,
        "label": spec.label,
        "python_path": str(py_path.relative_to(root).as_posix()),
        "yaml_name": yaml_name,
        "yaml_path": str(yaml_path.relative_to(root).as_posix()),
        "smoke_trades": verification["smoke_trades"],
    }


def list_saved_custom_strategies(root: Path) -> list[dict[str, Any]]:
    strat_dir = custom_strategies_dir(root)
    if not strat_dir.is_dir():
        return []
    rows = []
    for path in sorted(strat_dir.glob("custom_*.py")):
        key = path.stem
        try:
            code = path.read_text(encoding="utf-8")
            payload = extract_custom_spec_payload(code, filename=str(path), fallback_key=key)
            yaml_path = root / "configs" / f"{payload['key']}.yaml"
            rows.append({
                "strategy_key": payload["key"],
                "label": payload["label"],
                "description": payload["description"],
                "python_code": code,
                "yaml_config": yaml_path.read_text(encoding="utf-8") if yaml_path.is_file() else "",
                "yaml_name": yaml_path.name if yaml_path.is_file() else None,
            })
        except Exception:
            continue
    return rows


def delete_saved_custom_strategy(root: Path, strategy_key: str) -> dict[str, Any]:
    if not CUSTOM_KEY_RE.fullmatch(strategy_key):
        raise ValueError("Invalid custom strategy key.")
    py_path = custom_strategies_dir(root) / f"{strategy_key}.py"
    yaml_path = root / "configs" / f"{strategy_key}.yaml"
    if not py_path.is_file():
        raise FileNotFoundError(f"Custom strategy '{strategy_key}' not found.")
    py_path.unlink()
    if yaml_path.is_file():
        yaml_path.unlink()
    return {"deleted": True, "strategy_key": strategy_key}
