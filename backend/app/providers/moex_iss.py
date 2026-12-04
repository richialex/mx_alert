from __future__ import annotations

import asyncio
import hashlib
import logging
import math
import random
import time
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from ..lot_sizes import InstrumentRegistry
from .base import Bar, BarCallback, MarketDataProvider

logger = logging.getLogger(__name__)
MSK = ZoneInfo("Europe/Moscow")

# Approximate MOEX stock & futures reference prices for fallback synthetic mode
BASE_PRICES: dict[str, float] = {
    "TATN": 615.0,
    "TATNP": 598.0,
    "SBER": 265.0,
    "SBERP": 264.0,
    "SNGS": 26.5,
    "SNGSP": 56.2,
    "RTKM": 72.5,
    "RTKMP": 68.0,
    "MTLR": 105.0,
    "MTLRP": 112.0,
    "GAZP": 135.0,
    "LKOH": 6950.0,
    "ROSN": 510.0,
    "NVTK": 1020.0,
    "GMKN": 118.0,
    "YDEX": 3850.0,
    "CNYRUBF": 12.32,
    "CNY-12.26": 12.40,
    "CRZ6": 12.40,
    "CNY-3.27": 12.65,
    "CRH7": 12.65,
    "USDRUBF": 82.5,
    "SI-12.26": 83200.0,
    "SIZ6": 83200.0,
    "EURRUBF": 90.0,
    "EU-12.26": 90800.0,
    "IMOEXF": 2750.0,
    "SBRF-12.26": 28600.0,
    "BR-12.26": 73.5,
    "BR-1.27": 74.0,
}


def _clean_symbol(symbol: str) -> tuple[str, str]:
    s = symbol.strip().upper()
    if "." in s:
        prefix, rest = s.split(".", 1)
        if prefix.isascii() and prefix.isalpha() and 3 <= len(prefix) <= 4 and rest:
            return rest, prefix
    return s, "TQBR"


def _aggregate_bars(bars: list[Bar], tf_sec: int) -> list[Bar]:
    if tf_sec <= 60 or not bars:
        return bars
    buckets: dict[int, Bar] = {}
    for b in bars:
        dt = datetime.fromtimestamp(b.time, tz=MSK)
        midnight = dt.replace(hour=0, minute=0, second=0, microsecond=0)
        sec_of_day = int((dt - midnight).total_seconds())
        bucket_start = int(midnight.timestamp()) + (sec_of_day // tf_sec) * tf_sec
        existing = buckets.get(bucket_start)
        if existing is None:
            buckets[bucket_start] = Bar(
                time=bucket_start,
                open=b.open,
                high=b.high,
                low=b.low,
                close=b.close,
                volume=b.volume,
            )
        else:
            existing.high = max(existing.high, b.high)
            existing.low = min(existing.low, b.low)
            existing.close = b.close
            existing.volume += b.volume
    return [buckets[t] for t in sorted(buckets)]


def generate_synthetic_history(
    symbol: str,
    tf_sec: int,
    bars_count: int = 1200,
    end_ts: int | None = None,
) -> list[Bar]:
    """Deterministic correlated synthetic history when MOEX ISS is unreachable."""
    code, _ = _clean_symbol(symbol)
    if "-" in code:
        root = code.split("-", 1)[0]
    elif code.endswith("RUBF") and len(code) > 4:
        root = code[:-4]
    elif len(code) >= 4 and code.endswith("P"):
        root = code[:-1]
    else:
        root = code
    base_price = BASE_PRICES.get(code, 100.0 + (sum(ord(c) for c in code) % 200))

    now = (int(end_ts) - tf_sec) if end_ts is not None else int(time.time())
    aligned_now = (now // tf_sec) * tf_sec
    start_ts = aligned_now - (bars_count - 1) * tf_sec

    root_seed = int(hashlib.md5(root.encode()).hexdigest()[:8], 16)
    sym_seed = int(hashlib.md5(code.encode()).hexdigest()[:8], 16)
    rng_common = random.Random(root_seed)
    rng_idiosync = random.Random(sym_seed)

    # Walk with shared sector factor + mean-reverting idiosyncratic spread factor
    common_level = 0.0
    spread_offset = 0.0
    bars: list[Bar] = []
    for i in range(bars_count):
        ts = start_ts + i * tf_sec
        common_level += rng_common.gauss(0.0, 0.0012 * math.sqrt(tf_sec / 60.0))
        # Mean reverting spread noise so Bollinger signals are realistically observable
        spread_offset = 0.96 * spread_offset + rng_idiosync.gauss(0.0, 0.0018 * math.sqrt(tf_sec / 60.0))
        wave = 0.0035 * math.sin(i / 28.0 + (sym_seed % 7))
        factor = math.exp(common_level + spread_offset + wave)
        close_px = round(base_price * factor, 4)
        prev_close = bars[-1].close if bars else round(base_price * factor, 4)
        wick_up = abs(rng_idiosync.gauss(0.0, 0.0008)) * base_price
        wick_dn = abs(rng_idiosync.gauss(0.0, 0.0008)) * base_price
        high_px = round(max(prev_close, close_px) + wick_up, 4)
        low_px = round(max(0.01, min(prev_close, close_px) - wick_dn), 4)
        bars.append(
            Bar(
                time=ts,
                open=prev_close,
                high=high_px,
                low=low_px,
                close=close_px,
                volume=round(abs(rng_idiosync.gauss(500, 200)), 2),
            )
        )
    return bars


class MoexIssProvider(MarketDataProvider):
    """Public MOEX ISS REST provider (15-min delayed) with synthetic fallback & optional live tick simulator."""

    def __init__(
        self,
        simulate_live: bool = True,
        force_mock: bool = False,
        registry: InstrumentRegistry | None = None,
    ) -> None:
        self._simulate_live = simulate_live
        self._force_mock = force_mock
        self._registry = registry or InstrumentRegistry(enable_network=False)
        self.name = "mock" if force_mock else "moex_iss"
        self._http = httpx.AsyncClient(timeout=10.0)
        self._subs: dict[tuple[str, int], BarCallback] = {}
        self._latest: dict[tuple[str, int], Bar] = {}
        self._task: asyncio.Task[None] | None = None
        self._closed = False
        self._rng = random.Random(42)

    async def _fetch_iss_candles(
        self,
        symbol: str,
        interval: int,
        max_bars: int,
        days_back: int = 20,
        till_ts: int | None = None,
    ) -> list[Bar]:
        meta = self._registry.resolve(symbol)
        till_dt = datetime.fromtimestamp(till_ts, tz=MSK) if till_ts is not None else datetime.now(MSK)
        from_date = (till_dt - timedelta(days=days_back)).strftime("%Y-%m-%d")
        till_date = till_dt.strftime("%Y-%m-%d") if till_ts is not None else None
        if meta.market_type == "futures":
            url = (
                f"http://iss.moex.com/iss/engines/futures/markets/forts/"
                f"boards/{meta.board}/securities/{meta.secid}/candles.json"
            )
        else:
            url = (
                f"http://iss.moex.com/iss/engines/stock/markets/shares/"
                f"boards/{meta.board}/securities/{meta.secid}/candles.json"
            )
        all_bars: dict[int, Bar] = {}
        start = 0
        for _ in range(12):
            iss_params: dict[str, Any] = {
                "interval": interval,
                "from": from_date,
                "iss.reverse": "true",
                "start": start,
            }
            if till_date is not None:
                iss_params["till"] = till_date
            resp = await self._http.get(url, params=iss_params)
            resp.raise_for_status()
            payload = resp.json()
            candles = payload.get("candles", {})
            cols: list[str] = candles.get("columns", [])
            rows: list[list] = candles.get("data", [])
            if not rows:
                break
            idx = {name: i for i, name in enumerate(cols)}
            for row in rows:
                begin_str = row[idx["begin"]]
                dt = datetime.strptime(begin_str, "%Y-%m-%d %H:%M:%S").replace(tzinfo=MSK)
                ts = int(dt.timestamp())
                all_bars[ts] = Bar(
                    time=ts,
                    open=float(row[idx["open"]]),
                    high=float(row[idx["high"]]),
                    low=float(row[idx["low"]]),
                    close=float(row[idx["close"]]),
                    volume=float(row[idx.get("volume", 0)] or 0.0) if "volume" in idx else 0.0,
                )
            if len(all_bars) >= max_bars or len(rows) < 500:
                break
            start += len(rows)
        return [all_bars[t] for t in sorted(all_bars)]

    async def get_history(
        self,
        symbol: str,
        tf_sec: int,
        bars_count: int = 1200,
        from_ts: int | None = None,
        to_ts: int | None = None,
    ) -> list[Bar]:
        key = (symbol.upper(), tf_sec)
        if not self._force_mock:
            try:
                ref_ts = float(to_ts) if to_ts is not None else time.time()
                delta_days = max(1, int((ref_ts - from_ts) // 86400) + 2) if from_ts is not None else None
                if tf_sec >= 86400:
                    iss_interval = 24
                    days_back = delta_days if delta_days is not None else 730
                    needed_raw = bars_count
                elif tf_sec >= 3600:
                    iss_interval = 60
                    days_back = delta_days if delta_days is not None else (180 if tf_sec >= 14400 else 60)
                    needed_raw = min(bars_count * max(1, tf_sec // 3600), 6000)
                else:
                    iss_interval = 1
                    days_back = delta_days if delta_days is not None else 25
                    needed_raw = min(bars_count * max(1, tf_sec // 60), 6500)
                raw = await self._fetch_iss_candles(
                    symbol, iss_interval, needed_raw, days_back=days_back, till_ts=to_ts
                )
                if raw:
                    bars = _aggregate_bars(raw, tf_sec)
                    if from_ts is not None:
                        bars = [b for b in bars if b.time >= from_ts]
                    if to_ts is not None:
                        bars = [b for b in bars if b.time < to_ts]
                    if len(bars) > bars_count:
                        bars = bars[-bars_count:]
                    if bars:
                        if to_ts is None:
                            self._latest[key] = Bar(
                                time=bars[-1].time,
                                open=bars[-1].open,
                                high=bars[-1].high,
                                low=bars[-1].low,
                                close=bars[-1].close,
                                volume=bars[-1].volume,
                            )
                        return bars
            except Exception as exc:
                logger.info("MOEX ISS fetch fallback to synthetic for %s (%s): %s", symbol, tf_sec, exc)

        bars = generate_synthetic_history(symbol, tf_sec, bars_count=bars_count, end_ts=to_ts)
        if from_ts is not None:
            bars = [b for b in bars if b.time >= from_ts]
        if to_ts is not None:
            bars = [b for b in bars if b.time < to_ts]
        if bars and to_ts is None:
            self._latest[key] = Bar(
                time=bars[-1].time,
                open=bars[-1].open,
                high=bars[-1].high,
                low=bars[-1].low,
                close=bars[-1].close,
                volume=bars[-1].volume,
            )
        return bars

    def _ensure_loop(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._poll_loop())

    async def _poll_loop(self) -> None:
        tick_interval = 2.0 if self._simulate_live else 15.0
        while not self._closed and self._subs:
            await asyncio.sleep(tick_interval)
            if self._closed:
                break
            for key, cb in list(self._subs.items()):
                symbol, tf_sec = key
                try:
                    if self._simulate_live:
                        bar = self._next_simulated_bar(key)
                        if bar is not None:
                            await cb(symbol, tf_sec, bar)
                    else:
                        bars = await self.get_history(symbol, tf_sec, bars_count=5)
                        if bars:
                            await cb(symbol, tf_sec, bars[-1])
                except asyncio.CancelledError:
                    return
                except Exception as exc:
                    logger.debug("MoexIss poll error for %s: %s", key, exc)

    def _next_simulated_bar(self, key: tuple[str, int]) -> Bar | None:
        symbol, tf_sec = key
        prev = self._latest.get(key)
        if prev is None:
            return None
        now = int(time.time())
        bucket = (now // tf_sec) * tf_sec
        # Keep simulated bar continuous after historical bars
        if bucket < prev.time:
            bucket = prev.time
        step_pct = self._rng.gauss(0.0, 0.0007)
        new_close = round(max(0.01, prev.close * (1.0 + step_pct)), 4)
        if bucket > prev.time:
            nxt = Bar(
                time=bucket,
                open=prev.close,
                high=max(prev.close, new_close),
                low=min(prev.close, new_close),
                close=new_close,
                volume=round(abs(self._rng.gauss(120, 40)), 2),
            )
        else:
            nxt = Bar(
                time=prev.time,
                open=prev.open,
                high=max(prev.high, new_close),
                low=min(prev.low, new_close),
                close=new_close,
                volume=prev.volume + round(abs(self._rng.gauss(30, 10)), 2),
            )
        self._latest[key] = nxt
        return nxt

    async def subscribe(self, symbol: str, tf_sec: int, callback: BarCallback) -> None:
        key = (symbol.upper(), tf_sec)
        self._subs[key] = callback
        self._ensure_loop()

    async def unsubscribe(self, symbol: str, tf_sec: int) -> None:
        key = (symbol.upper(), tf_sec)
        self._subs.pop(key, None)

    async def close(self) -> None:
        self._closed = True
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        await self._http.aclose()
