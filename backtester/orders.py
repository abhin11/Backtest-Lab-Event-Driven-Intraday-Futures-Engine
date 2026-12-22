from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime
from typing import Any


@dataclass
class Position:
    direction: str
    entry_time: datetime
    entry_price: float
    quantity: float
    stop_loss: float | None
    take_profit: float | None
    entry_fee: float = 0.0
    metadata: dict[str, Any] | None = None


@dataclass
class Trade:
    entry_time: object
    exit_time: object
    direction: str
    entry_price: float
    exit_price: float
    quantity: float
    stop_loss: float | None
    take_profit: float | None
    gross_pnl: float
    fees: float
    net_pnl: float
    r_multiple: float | None
    holding_time: object
    exit_reason: str
