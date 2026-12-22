from __future__ import annotations
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any


BUY = "BUY"
SELL = "SELL"
NONE = "NONE"
CLOSE = "CLOSE"


@dataclass(frozen=True)
class OrderIntent:
    direction: str
    stop_loss: float | None = None
    take_profit: float | None = None
    quantity: float | None = None
    risk_reward: float | None = None
    stop_distance: float | None = None
    metadata: dict[str, Any] | None = None


class Strategy(ABC):
    """
    Strategy interface.

    on_bar() is called with the complete historical DataFrame and the current
    index. A strategy must only use rows <= i. The engine executes a signal
    produced at bar i at the OPEN of bar i+1.
    """

    name = None

    def on_start(self, data):
        pass

    @abstractmethod
    def on_bar(self, data, i):
        raise NotImplementedError

    def on_end(self):
        pass

    def on_entry_filled(self, intent: OrderIntent, timestamp):
        """Optional notification that a pending entry was filled."""
        pass

    def on_position_closed(self, timestamp, reason: str):
        """Optional notification that the engine closed the open position."""
        pass

    def on_entry_rejected(self, timestamp, reason: str):
        """Optional notification that a signaled entry could not be opened."""
        pass
