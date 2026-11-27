from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from dataclasses import dataclass


@dataclass(slots=True)
class Bar:
    time: int  # UNIX timestamp in seconds (ascending)
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0


BarCallback = Callable[[str, int, Bar], Awaitable[None]]


class MarketDataProvider(ABC):
    name: str = "base"

    @property
    def is_connected(self) -> bool:
        return True

    @property
    def is_catching_up(self) -> bool:
        return False

    @abstractmethod
    async def get_history(
        self,
        symbol: str,
        tf_sec: int,
        bars_count: int = 1200,
        from_ts: int | None = None,
    ) -> list[Bar]:
        """Return historical bars sorted ascending by `time` (UNIX seconds)."""

    @abstractmethod
    async def subscribe(self, symbol: str, tf_sec: int, callback: BarCallback) -> None:
        """Subscribe to live bar updates for `(symbol, tf_sec)`."""

    @abstractmethod
    async def unsubscribe(self, symbol: str, tf_sec: int) -> None:
        """Unsubscribe from `(symbol, tf_sec)`."""

    @abstractmethod
    async def close(self) -> None:
        """Clean up network connections and background tasks."""
