from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path

from .providers.base import Bar, SpreadQuoteBar


class CandleCache:
    """Thread-safe SQLite disk cache for OHLCV bars to minimize repeated REST history fetches."""

    def __init__(self, path: Path) -> None:
        self._path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                PRAGMA journal_mode=WAL;
                PRAGMA synchronous=NORMAL;
                CREATE TABLE IF NOT EXISTS candles (
                    symbol TEXT NOT NULL,
                    tf_sec INTEGER NOT NULL,
                    ts INTEGER NOT NULL,
                    o REAL NOT NULL,
                    h REAL NOT NULL,
                    l REAL NOT NULL,
                    c REAL NOT NULL,
                    v REAL NOT NULL DEFAULT 0,
                    PRIMARY KEY (symbol, tf_sec, ts)
                );
                CREATE TABLE IF NOT EXISTS spread_quote_candles (
                    pair_key TEXT NOT NULL,
                    ts INTEGER NOT NULL,
                    entry_o REAL NOT NULL,
                    entry_h REAL NOT NULL,
                    entry_l REAL NOT NULL,
                    entry_c REAL NOT NULL,
                    exit_o REAL NOT NULL,
                    exit_h REAL NOT NULL,
                    exit_l REAL NOT NULL,
                    exit_c REAL NOT NULL,
                    PRIMARY KEY (pair_key, ts)
                );
                """
            )
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def get_bars(self, symbol: str, tf_sec: int, limit: int) -> list[Bar]:
        sym = symbol.strip().upper()
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT ts, o, h, l, c, v
                FROM candles
                WHERE symbol = ? AND tf_sec = ?
                ORDER BY ts DESC
                LIMIT ?
                """,
                (sym, int(tf_sec), int(limit)),
            ).fetchall()
        bars = [
            Bar(
                time=int(r["ts"]),
                open=float(r["o"]),
                high=float(r["h"]),
                low=float(r["l"]),
                close=float(r["c"]),
                volume=float(r["v"]),
            )
            for r in reversed(rows)
        ]
        return bars

    def upsert_bars_batch(
        self,
        batches: dict[tuple[str, int], list[Bar]],
        max_per_stream: int = 8000,
        prune: bool = False,
    ) -> int:
        rows: list[tuple[str, int, int, float, float, float, float, float]] = []
        for (symbol, tf_sec), bars in batches.items():
            sym = symbol.strip().upper()
            tf = int(tf_sec)
            for b in bars:
                rows.append((sym, tf, int(b.time), float(b.open), float(b.high), float(b.low), float(b.close), float(b.volume)))
        if not rows:
            return 0

        with self._lock:
            cur = self._conn.cursor()
            cur.executemany(
                """
                INSERT OR REPLACE INTO candles (symbol, tf_sec, ts, o, h, l, c, v)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
            if prune and max_per_stream > 0:
                for (symbol, tf_sec), bars in batches.items():
                    if len(bars) < 100:
                        continue
                    sym = symbol.strip().upper()
                    tf = int(tf_sec)
                    cutoff_row = cur.execute(
                        """
                        SELECT ts FROM candles
                        WHERE symbol = ? AND tf_sec = ?
                        ORDER BY ts DESC
                        LIMIT 1 OFFSET ?
                        """,
                        (sym, tf, max_per_stream - 1),
                    ).fetchone()
                    if cutoff_row is not None:
                        cur.execute(
                            "DELETE FROM candles WHERE symbol = ? AND tf_sec = ? AND ts < ?",
                            (sym, tf, int(cutoff_row["ts"])),
                        )
            self._conn.commit()
        return len(rows)

    def get_spread_quote_bars(self, pair_key: str, limit: int = 10000) -> list[SpreadQuoteBar]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT ts, entry_o, entry_h, entry_l, entry_c, exit_o, exit_h, exit_l, exit_c
                FROM spread_quote_candles
                WHERE pair_key = ?
                ORDER BY ts DESC
                LIMIT ?
                """,
                (pair_key, int(limit)),
            ).fetchall()
        return [
            SpreadQuoteBar(
                time=int(r["ts"]),
                entry_open=float(r["entry_o"]),
                entry_high=float(r["entry_h"]),
                entry_low=float(r["entry_l"]),
                entry_close=float(r["entry_c"]),
                exit_open=float(r["exit_o"]),
                exit_high=float(r["exit_h"]),
                exit_low=float(r["exit_l"]),
                exit_close=float(r["exit_c"]),
            )
            for r in reversed(rows)
        ]

    def upsert_spread_quote_bars_batch(
        self,
        batches: dict[str, list[SpreadQuoteBar]],
        retention_days: int = 90,
        prune: bool = False,
    ) -> int:
        rows: list[tuple[str, int, float, float, float, float, float, float, float, float]] = []
        for pair_key, bars in batches.items():
            for b in bars:
                rows.append(
                    (
                        pair_key,
                        int(b.time),
                        float(b.entry_open),
                        float(b.entry_high),
                        float(b.entry_low),
                        float(b.entry_close),
                        float(b.exit_open),
                        float(b.exit_high),
                        float(b.exit_low),
                        float(b.exit_close),
                    )
                )
        if not rows:
            return 0

        cutoff = int(time.time()) - max(1, retention_days) * 86400
        with self._lock:
            cur = self._conn.cursor()
            cur.executemany(
                """
                INSERT OR REPLACE INTO spread_quote_candles
                    (pair_key, ts, entry_o, entry_h, entry_l, entry_c, exit_o, exit_h, exit_l, exit_c)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
            if prune and retention_days > 0:
                for pair_key in batches:
                    cur.execute(
                        "DELETE FROM spread_quote_candles WHERE pair_key = ? AND ts < ?",
                        (pair_key, cutoff),
                    )
            self._conn.commit()
        return len(rows)
