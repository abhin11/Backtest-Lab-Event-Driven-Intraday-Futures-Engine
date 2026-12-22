"""Post-run statistical validation, drawdown episodes, and monthly heatmap helpers.

All functions operate strictly on saved engine outputs (trades, equity, daily P&L)
without modifying strategy signals, fills, or core engine metrics.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd


def _trade_path_stats(
    pnls: np.ndarray, initial_balance: float
) -> tuple[float, float, float]:
    """Return (max_drawdown_dollars, max_drawdown_pct, trade_sharpe) for a trade P&L sequence."""
    equity = np.concatenate(([initial_balance], initial_balance + np.cumsum(pnls)))
    peaks = np.maximum.accumulate(equity)
    drawdowns = peaks - equity
    max_dd = float(drawdowns.max()) if len(drawdowns) else 0.0
    max_idx = int(drawdowns.argmax()) if len(drawdowns) else 0
    peak_at_max = float(peaks[max_idx]) if len(peaks) else initial_balance
    max_dd_pct = max_dd / peak_at_max if peak_at_max > 0 else 0.0

    prev = equity[:-1]
    returns = np.where(prev > 0, pnls / prev, 0.0)
    std = float(returns.std(ddof=1)) if len(returns) >= 2 else 0.0
    sharpe = float(returns.mean() / std) if std > 0 else 0.0
    return max_dd, max_dd_pct, sharpe


def monte_carlo_permutation(
    trades: pd.DataFrame,
    initial_balance: float,
    *,
    n_simulations: int = 500,
    seed: int = 42,
    max_drawdown_limit: float | None = None,
) -> dict[str, Any]:
    """Shuffle completed trade P&Ls to test drawdown and Sharpe sensitivity to trade order."""
    if initial_balance <= 0:
        return {"available": False, "reason": "initial_balance must be positive"}
    if not 10 <= n_simulations <= 5000:
        return {"available": False, "reason": "n_simulations must be between 10 and 5000"}
    if trades.empty or "net_pnl" not in trades.columns:
        return {"available": False, "reason": "No completed trades available"}

    pnls = pd.to_numeric(trades["net_pnl"], errors="coerce").dropna().to_numpy(dtype=float)
    if len(pnls) < 3:
        return {"available": False, "reason": "Need at least 3 trades for Monte Carlo permutation"}

    actual_dd, actual_dd_pct, actual_sharpe = _trade_path_stats(pnls, float(initial_balance))
    actual_equity = float(initial_balance) + np.cumsum(pnls)

    rng = np.random.default_rng(seed)
    sim_equities = np.empty((n_simulations, len(pnls)), dtype=float)
    sim_dds = np.empty(n_simulations, dtype=float)
    sim_dd_pcts = np.empty(n_simulations, dtype=float)
    sim_sharpes = np.empty(n_simulations, dtype=float)

    for idx in range(n_simulations):
        shuffled = rng.permutation(pnls)
        sim_equities[idx] = float(initial_balance) + np.cumsum(shuffled)
        dd, dd_pct, sh = _trade_path_stats(shuffled, float(initial_balance))
        sim_dds[idx] = dd
        sim_dd_pcts[idx] = dd_pct
        sim_sharpes[idx] = sh

    step_idx = np.unique(np.linspace(0, len(pnls) - 1, min(len(pnls), 250)).astype(int))
    sample_rows = np.unique(np.linspace(0, n_simulations - 1, min(12, n_simulations)).astype(int))

    breach_prob = (
        float((sim_dds >= float(max_drawdown_limit)).mean())
        if max_drawdown_limit is not None and float(max_drawdown_limit) > 0
        else None
    )

    return {
        "available": True,
        "n_trades": int(len(pnls)),
        "n_simulations": int(n_simulations),
        "initial_balance": float(initial_balance),
        "actual_net_profit": float(pnls.sum()),
        "actual_max_drawdown": actual_dd,
        "actual_max_drawdown_pct": actual_dd_pct,
        "actual_trade_sharpe": actual_sharpe,
        "prob_worse_drawdown": float((sim_dds > actual_dd).mean()),
        "p_value_trade_sharpe": float((sim_sharpes >= actual_sharpe).mean()),
        "simulated_dd_p5": float(np.percentile(sim_dds, 5)),
        "simulated_dd_p50": float(np.percentile(sim_dds, 50)),
        "simulated_dd_p95": float(np.percentile(sim_dds, 95)),
        "max_drawdown_limit": float(max_drawdown_limit) if max_drawdown_limit else None,
        "prob_breach_drawdown_limit": breach_prob,
        "fan": {
            "steps": (step_idx + 1).tolist(),
            "actual": np.round(actual_equity[step_idx], 2).tolist(),
            "p5": np.round(np.percentile(sim_equities[:, step_idx], 5, axis=0), 2).tolist(),
            "p25": np.round(np.percentile(sim_equities[:, step_idx], 25, axis=0), 2).tolist(),
            "p50": np.round(np.percentile(sim_equities[:, step_idx], 50, axis=0), 2).tolist(),
            "p75": np.round(np.percentile(sim_equities[:, step_idx], 75, axis=0), 2).tolist(),
            "p95": np.round(np.percentile(sim_equities[:, step_idx], 95, axis=0), 2).tolist(),
            "samples": np.round(sim_equities[np.ix_(sample_rows, step_idx)], 2).tolist(),
        },
    }


def bootstrap_sharpe_ci(
    equity_frame: pd.DataFrame,
    *,
    timezone: str = "America/New_York",
    n_bootstrap: int = 500,
    confidence: float = 0.95,
    seed: int = 42,
) -> dict[str, Any]:
    """Bootstrap annualized daily Sharpe ratio confidence interval from saved bar equity."""
    if equity_frame.empty or "timestamp" not in equity_frame.columns or "equity" not in equity_frame.columns:
        return {"available": False, "reason": "Saved equity snapshot is unavailable"}
    if not 10 <= n_bootstrap <= 5000:
        return {"available": False, "reason": "n_bootstrap must be between 10 and 5000"}

    stamps = pd.to_datetime(equity_frame["timestamp"], utc=True, errors="coerce")
    eq = pd.to_numeric(equity_frame["equity"], errors="coerce")
    valid = stamps.notna() & eq.notna() & np.isfinite(eq)
    if not valid.any():
        return {"available": False, "reason": "Equity snapshot contains no finite points"}

    local_dates = stamps.loc[valid].dt.tz_convert(timezone).dt.date
    daily_eq = eq.loc[valid].groupby(local_dates, sort=True).last()
    daily_returns = daily_eq.pct_change().replace([np.inf, -np.inf], np.nan).dropna().to_numpy(dtype=float)

    if len(daily_returns) < 5:
        return {"available": False, "reason": "Need at least 5 trading days for daily Sharpe bootstrap"}
    std = float(daily_returns.std(ddof=1))
    if std <= 0:
        return {"available": False, "reason": "Daily return variance is zero"}

    scale = np.sqrt(252.0)
    observed = float(daily_returns.mean() / std * scale)

    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(daily_returns), size=(n_bootstrap, len(daily_returns)))
    sampled = daily_returns[idx]
    means = sampled.mean(axis=1)
    stds = sampled.std(axis=1, ddof=1)
    valid_boot = stds > 0
    if not valid_boot.any():
        return {"available": False, "reason": "Bootstrapped samples have zero variance"}

    sharpes = means[valid_boot] / stds[valid_boot] * scale
    alpha = (1.0 - confidence) / 2.0
    return {
        "available": True,
        "n_days": int(len(daily_returns)),
        "n_bootstrap": int(n_bootstrap),
        "confidence": float(confidence),
        "observed_daily_sharpe": observed,
        "median_sharpe": float(np.median(sharpes)),
        "ci_lower": float(np.quantile(sharpes, alpha)),
        "ci_upper": float(np.quantile(sharpes, 1.0 - alpha)),
        "prob_positive": float((sharpes > 0).mean()),
    }


def compute_drawdown_episodes(
    equity_frame: pd.DataFrame, *, limit: int = 5
) -> dict[str, Any]:
    """Identify the deepest historical drawdown episodes from saved bar equity."""
    if equity_frame.empty or "timestamp" not in equity_frame.columns or "equity" not in equity_frame.columns:
        return {"available": False, "total": 0, "items": [], "current": None}

    timestamps = pd.to_datetime(equity_frame["timestamp"], utc=True, errors="coerce")
    eq = pd.to_numeric(equity_frame["equity"], errors="coerce")
    valid = timestamps.notna() & eq.notna() & np.isfinite(eq)
    if not valid.any():
        return {"available": False, "total": 0, "items": [], "current": None}

    ts_arr = timestamps.loc[valid].to_numpy()
    eq_arr = eq.loc[valid].to_numpy(dtype=float)

    episodes: list[dict[str, Any]] = []
    peak_val = float(eq_arr[0])
    peak_idx = 0
    in_dd = False
    trough_val = peak_val
    trough_idx = 0

    for i in range(1, len(eq_arr)):
        val = float(eq_arr[i])
        if val >= peak_val * (1.0 - 1e-12):
            if in_dd:
                dd_dollars = peak_val - trough_val
                if dd_dollars > 0:
                    episodes.append({
                        "peak_time": pd.Timestamp(ts_arr[peak_idx]).isoformat(),
                        "trough_time": pd.Timestamp(ts_arr[trough_idx]).isoformat(),
                        "recovery_time": pd.Timestamp(ts_arr[i]).isoformat(),
                        "depth_dollars": float(dd_dollars),
                        "depth_pct": float(dd_dollars / peak_val) if peak_val > 0 else 0.0,
                        "peak_to_trough_bars": int(trough_idx - peak_idx),
                        "trough_to_recovery_bars": int(i - trough_idx),
                        "duration_bars": int(i - peak_idx),
                        "recovered": True,
                    })
                in_dd = False
            peak_val = val
            peak_idx = i
            trough_val = val
            trough_idx = i
        else:
            in_dd = True
            if val < trough_val:
                trough_val = val
                trough_idx = i

    current = None
    if in_dd:
        dd_dollars = peak_val - trough_val
        if dd_dollars > 0:
            current = {
                "peak_time": pd.Timestamp(ts_arr[peak_idx]).isoformat(),
                "trough_time": pd.Timestamp(ts_arr[trough_idx]).isoformat(),
                "recovery_time": None,
                "depth_dollars": float(dd_dollars),
                "depth_pct": float(dd_dollars / peak_val) if peak_val > 0 else 0.0,
                "peak_to_trough_bars": int(trough_idx - peak_idx),
                "trough_to_recovery_bars": None,
                "duration_bars": int(len(eq_arr) - 1 - peak_idx),
                "recovered": False,
            }
            episodes.append(current)

    ranked = sorted(episodes, key=lambda item: item["depth_dollars"], reverse=True)[:limit]
    return {
        "available": True,
        "total": len(episodes),
        "items": ranked,
        "current": current,
    }


def compute_monthly_heatmap(
    daily: pd.DataFrame, monthly_returns: pd.DataFrame
) -> dict[str, Any]:
    """Build Year x Month (plus Annual) P&L and percentage return grid."""
    pnl_by_month: dict[str, float] = {}
    if not daily.empty and {"date", "net_pnl"}.issubset(daily.columns):
        dates = pd.to_datetime(daily["date"], errors="coerce")
        pnl = pd.to_numeric(daily["net_pnl"], errors="coerce")
        valid = dates.notna() & pnl.notna()
        if valid.any():
            grouped = (
                pd.DataFrame({"month": dates.loc[valid].dt.strftime("%Y-%m"), "net_pnl": pnl.loc[valid]})
                .groupby("month", sort=True)["net_pnl"]
                .sum()
            )
            pnl_by_month = {str(k): float(v) for k, v in grouped.items()}

    ret_by_month: dict[str, float] = {}
    if not monthly_returns.empty and {"month", "return_pct"}.issubset(monthly_returns.columns):
        for row in monthly_returns.itertuples(index=False):
            val = pd.to_numeric(row.return_pct, errors="coerce")
            if pd.notna(val) and np.isfinite(val):
                ret_by_month[str(row.month)] = float(val)

    all_months = sorted(set(pnl_by_month) | set(ret_by_month))
    if not all_months:
        return {"years": [], "cells": [], "annual": []}

    years = sorted({int(m[:4]) for m in all_months})
    cells: list[dict[str, Any]] = []
    annual: list[dict[str, Any]] = []

    for year in years:
        year_pnl = 0.0
        has_pnl = False
        year_factor = 1.0
        has_ret = False
        for month in range(1, 13):
            key = f"{year}-{month:02d}"
            pnl_val = pnl_by_month.get(key)
            ret_val = ret_by_month.get(key)
            if pnl_val is not None:
                year_pnl += pnl_val
                has_pnl = True
            if ret_val is not None:
                year_factor *= 1.0 + ret_val / 100.0
                has_ret = True
            if pnl_val is not None or ret_val is not None:
                cells.append({
                    "year": year,
                    "month": month,
                    "net_pnl": pnl_val,
                    "return_pct": ret_val,
                })
        annual.append({
            "year": year,
            "net_pnl": year_pnl if has_pnl else None,
            "return_pct": (year_factor - 1.0) * 100.0 if has_ret else None,
        })

    return {"years": years, "cells": cells, "annual": annual}
