from __future__ import annotations

import numpy as np
import pandas as pd


def _profit_factor(pnl: pd.Series) -> float:
    gains = pnl[pnl > 0].sum()
    losses = -pnl[pnl < 0].sum()
    if losses == 0:
        return np.inf if gains > 0 else np.nan
    return gains / losses


def _max_drawdown(equity: pd.Series) -> tuple[float, float]:
    peak = equity.cummax()
    dd = peak - equity
    max_dd = float(dd.max()) if len(dd) else 0.0
    peak_at_max = peak.loc[dd.idxmax()] if len(dd) and max_dd > 0 else equity.iloc[0]
    pct = max_dd / peak_at_max if peak_at_max else 0.0
    return max_dd, float(pct)


def _max_losing_streak(pnl: pd.Series) -> int:
    streak = 0
    max_streak = 0
    for value in pnl:
        if value < 0:
            streak += 1
            max_streak = max(max_streak, streak)
        else:
            streak = 0
    return max_streak


def calculate_metrics(trades: pd.DataFrame, equity: pd.Series, periods_per_year: int | None = None):
    if trades.empty:
        max_dd, max_dd_pct = _max_drawdown(equity)
        return {
            "total_return": float((equity.iloc[-1] / equity.iloc[0] - 1) if len(equity) else 0),
            "net_profit": 0.0,
            "number_of_trades": 0,
            "win_rate": 0.0,
            "average_win": 0.0,
            "average_loss": 0.0,
            "largest_win": 0.0,
            "largest_loss": 0.0,
            "profit_factor": np.nan,
            "expectancy": 0.0,
            "average_r": np.nan,
            "max_drawdown": max_dd,
            "max_drawdown_pct": max_dd_pct,
            "sharpe": np.nan,
            "sortino": np.nan,
            "max_losing_streak": 0,
        }

    pnl = trades["net_pnl"].astype(float)
    wins = pnl[pnl > 0]
    losses = pnl[pnl < 0]
    max_dd, max_dd_pct = _max_drawdown(equity)

    # Equity returns are sampled at bar frequency. Annualization is only applied
    # when the caller explicitly supplies periods_per_year.
    returns = equity.astype(float).pct_change().replace([np.inf, -np.inf], np.nan).dropna()
    sharpe = np.nan
    sortino = np.nan
    if len(returns) >= 2 and returns.std(ddof=1) > 0:
        scale = np.sqrt(periods_per_year) if periods_per_year else 1.0
        sharpe = float(returns.mean() / returns.std(ddof=1) * scale)
        downside = returns[returns < 0]
        if len(downside) and downside.std(ddof=1) > 0:
            sortino = float(returns.mean() / downside.std(ddof=1) * scale)

    r = trades["r_multiple"].dropna().astype(float)
    return {
        "total_return": float(equity.iloc[-1] / equity.iloc[0] - 1),
        "net_profit": float(pnl.sum()),
        "number_of_trades": int(len(trades)),
        "win_rate": float((pnl > 0).mean()),
        "average_win": float(wins.mean()) if len(wins) else 0.0,
        "average_loss": float(losses.mean()) if len(losses) else 0.0,
        "largest_win": float(wins.max()) if len(wins) else 0.0,
        "largest_loss": float(losses.min()) if len(losses) else 0.0,
        "profit_factor": _profit_factor(pnl),
        "expectancy": float(pnl.mean()),
        "average_r": float(r.mean()) if len(r) else np.nan,
        "max_drawdown": max_dd,
        "max_drawdown_pct": max_dd_pct,
        "sharpe": sharpe,
        "sortino": sortino,
        "max_losing_streak": _max_losing_streak(pnl),
    }
