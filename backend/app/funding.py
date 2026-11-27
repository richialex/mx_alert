from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from .lot_sizes import InstrumentMeta, InstrumentRegistry

logger = logging.getLogger(__name__)
MSK = ZoneInfo("Europe/Moscow")

# MOEX ISS spot candle endpoint + (K1 dead-zone %, K2 daily cap %) for intraday funding forecast
_FORECAST_SPECS: dict[str, tuple[str, float, float]] = {
    "CNYRUBF": (
        "http://iss.moex.com/iss/engines/currency/markets/selt/boards/CETS/securities/CNYRUB_TOM/candles.json",
        0.0,
        0.0035,
    ),
    "GLDRUBF": (
        "http://iss.moex.com/iss/engines/currency/markets/selt/boards/CETS/securities/GLDRUB_TOM/candles.json",
        0.0,
        0.0015,
    ),
    "SLVRUBF": (
        "http://iss.moex.com/iss/engines/currency/markets/selt/boards/CETS/securities/SLVRUB_TOM/candles.json",
        0.0,
        0.0015,
    ),
    "IMOEXF": (
        "http://iss.moex.com/iss/engines/stock/markets/index/boards/SNDX/securities/IMOEX/candles.json",
        0.0,
        0.0015,
    ),
    "SBERF": (
        "http://iss.moex.com/iss/engines/stock/markets/shares/boards/TQBR/securities/SBER/candles.json",
        0.0001,
        0.0015,
    ),
    "GAZPF": (
        "http://iss.moex.com/iss/engines/stock/markets/shares/boards/TQBR/securities/GAZP/candles.json",
        0.00015,
        0.0015,
    ),
}

_OFFLINE_SEED_FUNDING: dict[str, dict[str, Any]] = {
    "CNYRUBF": {
        "settled": 0.00469,
        "forecast": 0.00473,
        "minutes": 320,
        "last_price": 12.33,
        "hist": [0.00506, 0.00603, 0.00520, 0.00593, 0.00795, 0.00586, 0.00489, 0.00502, 0.00663, 0.00778],
    },
    "USDRUBF": {
        "settled": 0.00723,
        "forecast": None,
        "minutes": 0,
        "last_price": 82.44,
        "hist": [0.0068, 0.0071, 0.0075, 0.0069, 0.0072, 0.0074, 0.0070, 0.0073, 0.0071, 0.00723],
    },
    "IMOEXF": {
        "settled": 0.8082,
        "forecast": 0.84,
        "minutes": 320,
        "last_price": 2367.5,
        "hist": [0.72, 0.78, 0.81, 0.69, 0.75, 0.80, 0.83, 0.77, 0.79, 0.8082],
    },
    "GLDRUBF": {
        "settled": 3.93829,
        "forecast": 4.02,
        "minutes": 320,
        "last_price": 9699.6,
        "hist": [3.5, 3.7, 3.8, 3.6, 3.9, 4.0, 3.85, 3.92, 3.88, 3.93829],
    },
    "SBERF": {
        "settled": 0.09354,
        "forecast": 0.095,
        "minutes": 320,
        "last_price": 289.22,
        "hist": [0.08, 0.09, 0.085, 0.092, 0.095, 0.088, 0.091, 0.094, 0.092, 0.09354],
    },
}


def apply_moex_swap_caps(d: float, ref_price: float, k1: float, k2: float) -> float:
    """Apply MOEX perpetual futures K1 dead-zone and K2 daily cap to average basis D."""
    if ref_price <= 0:
        return d
    l1 = k1 * ref_price
    l2 = k2 * ref_price
    if abs(d) <= l1:
        return 0.0
    shifted = (d - l1) if d > 0 else (d + l1)
    if l2 > 0:
        return max(-l2, min(l2, shifted))
    return shifted


@dataclass
class _SymbolFundingState:
    settled_swaprate: float | None = None
    settled_date: str | None = None
    last_price: float | None = None
    prev_settle: float | None = None
    md_fetched_at: float = 0.0
    md_backoff_until: float = 0.0

    hist_rates: list[float] = field(default_factory=list)
    hist_fetched_at: float = 0.0
    hist_backoff_until: float = 0.0

    intraday_day: str = ""
    fut_1m: dict[str, float] = field(default_factory=dict)
    spot_1m: dict[str, float] = field(default_factory=dict)
    forecast_swaprate: float | None = None
    forecast_minutes: int = 0
    intraday_fetched_at: float = 0.0
    intraday_backoff_until: float = 0.0


class FundingMonitor:
    """Rate-limit-safe perpetual futures funding cache (official SWAPRATE + 10d history + intraday forecast)."""

    MD_TTL_NORMAL = 600.0
    MD_TTL_CLEARING = 180.0
    HIST_TTL = 14400.0
    INTRADAY_TTL = 300.0
    ERROR_BACKOFF = 600.0
    MIN_REQ_GAP = 0.5

    def __init__(self, registry: InstrumentRegistry, enable_network: bool = True) -> None:
        self._registry = registry
        self._enable_network = enable_network
        self._states: dict[str, _SymbolFundingState] = {}
        self._sym_locks: dict[str, asyncio.Lock] = {}
        self._rate_lock = asyncio.Lock()
        self._last_http_at = 0.0
        self._http: httpx.AsyncClient | None = None

    async def close(self) -> None:
        if self._http is not None:
            await self._http.aclose()
            self._http = None

    def _get_client(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = httpx.AsyncClient(timeout=8.0)
        return self._http

    async def _throttled_get_json(self, url: str, params: dict[str, Any]) -> dict[str, Any]:
        async with self._rate_lock:
            now = time.monotonic()
            wait = self.MIN_REQ_GAP - (now - self._last_http_at)
            if wait > 0:
                await asyncio.sleep(wait)
            self._last_http_at = time.monotonic()
            resp = await self._get_client().get(url, params=params)
            resp.raise_for_status()
            return resp.json()

    def _seed_offline_state(self, secid_up: str) -> _SymbolFundingState:
        today_msk = datetime.now(MSK).strftime("%Y-%m-%d")
        seed = _OFFLINE_SEED_FUNDING.get(secid_up)
        if seed:
            return _SymbolFundingState(
                settled_swaprate=float(seed["settled"]),
                settled_date=today_msk,
                last_price=float(seed["last_price"]),
                prev_settle=float(seed["last_price"]),
                hist_rates=list(seed["hist"]),
                intraday_day=today_msk,
                forecast_swaprate=float(seed["forecast"]) if seed["forecast"] is not None else None,
                forecast_minutes=int(seed["minutes"]),
                md_fetched_at=time.monotonic(),
                hist_fetched_at=time.monotonic(),
                intraday_fetched_at=time.monotonic(),
            )
        return _SymbolFundingState(
            settled_swaprate=0.0,
            settled_date=today_msk,
            hist_rates=[],
            md_fetched_at=time.monotonic(),
            hist_fetched_at=time.monotonic(),
            intraday_fetched_at=time.monotonic(),
        )

    async def ensure_initial(self, symbols: list[str] | set[str]) -> None:
        if not symbols:
            return
        await self.refresh_symbols(symbols)

    async def refresh_symbols(self, symbols: list[str] | set[str]) -> set[str]:
        updated: set[str] = set()
        seen_secids: set[str] = set()
        for sym in symbols:
            meta = self._registry.resolve(sym)
            if not meta.is_perpetual:
                continue
            secid_up = meta.secid.upper()
            if secid_up in seen_secids:
                continue
            seen_secids.add(secid_up)
            if not self._enable_network:
                if secid_up not in self._states:
                    self._states[secid_up] = self._seed_offline_state(secid_up)
                    updated.add(secid_up)
                continue
            lock = self._sym_locks.setdefault(secid_up, asyncio.Lock())
            async with lock:
                changed = await self._refresh_one_locked(secid_up, meta.secid)
                if changed:
                    updated.add(secid_up)
        return updated

    async def _refresh_one_locked(self, secid_up: str, secid_exact: str) -> bool:
        state = self._states.setdefault(secid_up, _SymbolFundingState())
        now_mono = time.monotonic()
        now_msk = datetime.now(MSK)
        today_msk = now_msk.strftime("%Y-%m-%d")
        hhmm = now_msk.strftime("%H:%M")
        changed = False

        # 1. Official SWAPRATE from marketdata (TTL 10 min, or 3 min around 18:50 clearing)
        md_ttl = self.MD_TTL_CLEARING if "18:48" <= hhmm <= "19:15" else self.MD_TTL_NORMAL
        if now_mono >= state.md_backoff_until and (now_mono - state.md_fetched_at >= md_ttl):
            try:
                payload = await self._throttled_get_json(
                    f"http://iss.moex.com/iss/engines/futures/markets/forts/boards/RFUD/securities/{secid_exact}.json",
                    {"iss.meta": "off"},
                )
                sec_blk = payload.get("securities", {})
                sec_cols: list[str] = sec_blk.get("columns", [])
                sec_rows: list[list[Any]] = sec_blk.get("data", [])
                if sec_rows and "PREVSETTLEPRICE" in sec_cols:
                    pv = sec_rows[0][sec_cols.index("PREVSETTLEPRICE")]
                    if pv is not None:
                        state.prev_settle = float(pv)

                md_blk = payload.get("marketdata", {})
                md_cols: list[str] = md_blk.get("columns", [])
                md_rows: list[list[Any]] = md_blk.get("data", [])
                if md_rows:
                    row = md_rows[0]
                    if "SWAPRATE" in md_cols:
                        sr = row[md_cols.index("SWAPRATE")]
                        if sr is not None:
                            new_sr = float(sr)
                            if state.settled_swaprate != new_sr:
                                state.settled_swaprate = new_sr
                                changed = True
                    if "LAST" in md_cols:
                        lp = row[md_cols.index("LAST")]
                        if lp is not None and float(lp) > 0:
                            state.last_price = float(lp)
                    if "TRADE_SESSION_DATE" in md_cols:
                        td = row[md_cols.index("TRADE_SESSION_DATE")]
                        if td:
                            state.settled_date = str(td)
                state.md_fetched_at = time.monotonic()
            except Exception as exc:
                state.md_backoff_until = time.monotonic() + self.ERROR_BACKOFF
                logger.debug("Funding marketdata fetch failed for %s: %s", secid_exact, exc)

        # 2. 10-day historical SWAPRATE (TTL 4h)
        if now_mono >= state.hist_backoff_until and (now_mono - state.hist_fetched_at >= self.HIST_TTL):
            try:
                from_date = (now_msk - timedelta(days=25)).strftime("%Y-%m-%d")
                payload = await self._throttled_get_json(
                    f"http://iss.moex.com/iss/history/engines/futures/markets/forts/boards/RFUD/securities/{secid_exact}.json",
                    {"from": from_date, "iss.meta": "off"},
                )
                h_blk = payload.get("history", {})
                h_cols: list[str] = h_blk.get("columns", [])
                h_rows: list[list[Any]] = h_blk.get("data", [])
                if "SWAPRATE" in h_cols:
                    i_sr = h_cols.index("SWAPRATE")
                    rates = [float(r[i_sr]) for r in h_rows if r[i_sr] is not None]
                    last10 = rates[-10:]
                    if last10 != state.hist_rates:
                        state.hist_rates = last10
                        changed = True
                state.hist_fetched_at = time.monotonic()
            except Exception as exc:
                state.hist_backoff_until = time.monotonic() + self.ERROR_BACKOFF
                logger.debug("Funding history fetch failed for %s: %s", secid_exact, exc)

        # 3. Intraday live forecast (Mon-Fri 10:00..18:52 MSK, incremental 1m candles, TTL 5 min)
        spec = _FORECAST_SPECS.get(secid_up)
        if (
            spec is not None
            and now_msk.weekday() < 5
            and "10:00" <= hhmm <= "18:52"
            and now_mono >= state.intraday_backoff_until
            and (now_mono - state.intraday_fetched_at >= self.INTRADAY_TTL)
        ):
            spot_url, k1, k2 = spec
            if state.intraday_day != today_msk:
                state.intraday_day = today_msk
                state.fut_1m.clear()
                state.spot_1m.clear()
                state.forecast_swaprate = None
                state.forecast_minutes = 0
            try:
                fut_url = f"http://iss.moex.com/iss/engines/futures/markets/forts/boards/RFUD/securities/{secid_exact}/candles.json"
                await self._fetch_1m_incremental(fut_url, state.fut_1m, today_msk)
                await self._fetch_1m_incremental(spot_url, state.spot_1m, today_msk)

                diffs = [
                    fc - state.spot_1m[ts]
                    for ts, fc in state.fut_1m.items()
                    if ts[:10] == today_msk
                    and "10:00" <= ts[11:16] < "18:45"
                    and not ("14:00" <= ts[11:16] < "14:05")
                    and ts in state.spot_1m
                ]
                if diffs:
                    avg_d = sum(diffs) / len(diffs)
                    ref_px = state.prev_settle or state.last_price or 0.0
                    new_fc = apply_moex_swap_caps(avg_d, ref_px, k1, k2)
                    if state.forecast_swaprate != new_fc or state.forecast_minutes != len(diffs):
                        state.forecast_swaprate = new_fc
                        state.forecast_minutes = len(diffs)
                        changed = True
                state.intraday_fetched_at = time.monotonic()
            except Exception as exc:
                state.intraday_backoff_until = time.monotonic() + self.ERROR_BACKOFF
                logger.debug("Funding intraday forecast fetch failed for %s: %s", secid_exact, exc)

        return changed

    async def _fetch_1m_incremental(
        self,
        url: str,
        target: dict[str, float],
        today_msk: str,
    ) -> None:
        if target:
            last_ts = max(target.keys())
            from_param = last_ts
        else:
            from_param = f"{today_msk} 09:59:00"

        start = 0
        for _ in range(3):
            payload = await self._throttled_get_json(
                url,
                {
                    "from": from_param,
                    "interval": 1,
                    "start": start,
                    "iss.meta": "off",
                },
            )
            c_blk = payload.get("candles", {})
            cols: list[str] = c_blk.get("columns", [])
            rows: list[list[Any]] = c_blk.get("data", [])
            if not rows or "begin" not in cols or "close" not in cols:
                break
            ib = cols.index("begin")
            ic = cols.index("close")
            for r in rows:
                ts_str = str(r[ib] or "")
                cl = r[ic]
                if ts_str.startswith(today_msk) and cl is not None:
                    target[ts_str] = float(cl)
            if len(rows) < 500:
                break
            start += len(rows)

    def build_pane_funding(
        self,
        cfg: Any,
        last_leg1_px: float | None,
        last_leg2_px: float | None,
    ) -> list[dict[str, Any]]:
        legs_to_check: list[tuple[int, str, float | None]] = [(1, cfg.instrument1, last_leg1_px)]
        if getattr(cfg, "mode", "spread") == "spread":
            legs_to_check.append((2, cfg.instrument2, last_leg2_px))

        now_msk = datetime.now(MSK)
        today_msk = now_msk.strftime("%Y-%m-%d")
        hhmm = now_msk.strftime("%H:%M")
        wd = now_msk.weekday()
        in_day_window = wd < 5 and ("10:00" <= hhmm < "18:50")

        items: list[dict[str, Any]] = []
        for leg_idx, raw_sym, leg_px in legs_to_check:
            meta: InstrumentMeta = self._registry.resolve(raw_sym)
            if not meta.is_perpetual:
                continue
            state = self._states.get(meta.secid.upper())
            if state is None:
                continue
            if state.settled_swaprate is None and state.forecast_swaprate is None:
                continue

            lot_sz = max(1, meta.lot_size)
            has_spot_forecast = meta.secid.upper() in _FORECAST_SPECS
            settled_rub = round(state.settled_swaprate * lot_sz, 2) if state.settled_swaprate is not None else None
            forecast_rub = round(state.forecast_swaprate * lot_sz, 2) if state.forecast_swaprate is not None else None

            if not self._enable_network:
                is_forecast_active = forecast_rub is not None and in_day_window
            else:
                is_forecast_active = (
                    forecast_rub is not None
                    and state.intraday_day == today_msk
                    and state.forecast_minutes >= 3
                    and in_day_window
                )

            if wd >= 5:
                status_phase = "weekend"
            elif hhmm < "10:00":
                status_phase = "overnight_mon" if wd == 0 else "overnight"
            elif hhmm < "18:50":
                status_phase = "intraday_forecast" if is_forecast_active else "intraday_waiting"
            else:
                status_phase = "settled_today_fri" if wd == 4 else "settled_today"

            primary_rub = forecast_rub if is_forecast_active else (settled_rub if settled_rub is not None else forecast_rub)
            if primary_rub is None:
                continue

            ref_px = leg_px or state.last_price or state.prev_settle or 0.0
            notional_rub = ref_px * meta.value_multiplier
            primary_pct = round((primary_rub / notional_rub) * 100.0, 4) if notional_rub > 0 else 0.0

            hist_rub = [round(r * lot_sz, 2) for r in state.hist_rates]
            prev_hist_rub: float | None = None
            if hist_rub:
                if settled_rub is not None and abs(hist_rub[-1] - settled_rub) < 1e-4:
                    prev_hist_rub = hist_rub[-2] if len(hist_rub) >= 2 else None
                else:
                    prev_hist_rub = hist_rub[-1]
            avg10 = round(sum(hist_rub) / len(hist_rub), 2) if hist_rub else None
            pos_days = sum(1 for r in hist_rub if r > 0)
            neg_days = sum(1 for r in hist_rub if r < 0)

            items.append(
                {
                    "symbol": meta.symbol,
                    "legIndex": leg_idx,
                    "lotSize": lot_sz,
                    "statusPhase": status_phase,
                    "hasSpotForecast": has_spot_forecast,
                    "isForecastActive": is_forecast_active,
                    "primaryRubPerLot": primary_rub,
                    "primaryPct": primary_pct,
                    "forecastRubPerLot": forecast_rub,
                    "forecastMinutes": state.forecast_minutes,
                    "settledRubPerLot": settled_rub,
                    "settledDate": state.settled_date,
                    "prevSettledRubPerLot": prev_hist_rub,
                    "avg10dRubPerLot": avg10,
                    "posDays10d": pos_days,
                    "negDays10d": neg_days,
                    "totalDays10d": len(hist_rub),
                }
            )
        return items
