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


@dataclass(slots=True)
class Quote:
    symbol: str
    bid: float
    ask: float
    ts: float


@dataclass(slots=True)
class SpreadQuoteBar:
    time: int
    entry_open: float
    entry_high: float
    entry_low: float
    entry_close: float
    exit_open: float
    exit_high: float
    exit_low: float
    exit_close: float


BarCallback = Callable[[str, int, Bar], Awaitable[None]]
QuoteCallback = Callable[[Quote], Awaitable[None]]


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
        to_ts: int | None = None,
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

    async def subscribe_quotes(self, symbol: str, callback: QuoteCallback) -> None:
        """Subscribe to live best bid/ask quotes for `symbol`."""
        return None

    async def unsubscribe_quotes(self, symbol: str) -> None:
        """Unsubscribe from live quotes for `symbol`."""
        return None
