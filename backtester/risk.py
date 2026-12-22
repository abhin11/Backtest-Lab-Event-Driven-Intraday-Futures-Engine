from __future__ import annotations
from dataclasses import dataclass


@dataclass
class RiskConfig:
    max_daily_loss: float | None = None
    max_drawdown: float | None = None
    max_risk_per_trade: float | None = None
    max_trades_per_day: int | None = None
    max_consecutive_losses_per_day: int | None = None
