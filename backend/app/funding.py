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

# MOEX ISS spot/index candle endpoint + (K1 dead-zone %, K2 daily cap %, use_value_multiplier)
_FORECAST_SPECS: dict[str, tuple[str, float, float, bool]] = {
    "CNYRUBF": (
        "http://iss.moex.com/iss/engines/currency/markets/selt/boards/CETS/securities/CNYRUB_TOM/candles.json",
        0.0,
        0.0035,
        False,
    ),
    "GLDRUBF": (
        "http://iss.moex.com/iss/engines/currency/markets/selt/boards/CETS/securities/GLDRUB_TOM/candles.json",
        0.0,
        0.0015,
        False,
    ),
    "SLVRUBF": (
        "http://iss.moex.com/iss/engines/currency/markets/selt/boards/CETS/securities/SLVRUB_TOM/candles.json",
        0.0,
        0.0015,
        False,
    ),
    "IMOEXF": (
        "http://iss.moex.com/iss/engines/stock/markets/index/boards/SNDX/securities/IMOEX/candles.json",
        0.0,
        0.0015,
        False,
    ),
    "SBERF": (
        "http://iss.moex.com/iss/engines/stock/markets/shares/boards/TQBR/securities/SBER/candles.json",
        0.0001,
        0.0015,
        False,
    ),
    "GAZPF": (
        "http://iss.moex.com/iss/engines/stock/markets/shares/boards/TQBR/securities/GAZP/candles.json",
        0.00015,
        0.0015,
        False,
    ),
    "RGBIF": (
        "http://iss.moex.com/iss/engines/stock/markets/index/boards/SNDX/securities/RGBI/candles.json",
        0.0005,
        0.0015,
        False,
    ),
    "BTCUSDF": (
        "http://iss.moex.com/iss/engines/stock/markets/index/boards/RTSI/securities/MOEXBTC/candles.json",
        0.0001,
        0.0015,
        True,
    ),
    "ETHUSDF": (
        "http://iss.moex.com/iss/engines/stock/markets/index/boards/RTSI/securities/MOEXETH/candles.json",
        0.0001,
        0.0015,
        True,
    ),
}

# Currency perpetuals priced against CBRF fixing + live MOEX OTC wap_rates: (currency_code, K1, K2)
_CBRF_FORECAST_SPECS: dict[str, tuple[str, float, float]] = {
    "USDRUBF": ("USD", 0.001, 0.0015),
    "EURRUBF": ("EUR", 0.001, 0.0015),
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
        "forecast": -0.055,
        "minutes": 280,
        "forecast_source": "cbrf_exact",
        "last_price": 83.05,
        "hist": [0.0068, 0.0071, 0.0075, 0.0069, 0.0072, 0.0074, 0.0070, 0.0073, 0.0071, 0.00723],
    },
    "EURRUBF": {
        "settled": -0.1349,
        "forecast": -0.112,
        "minutes": 280,
        "forecast_source": "cbrf_exact",
        "last_price": 90.07,
        "hist": [-0.08, -0.09, -0.05, -0.04, -0.07, -0.10, -0.11, -0.09, -0.12, -0.1349],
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


_DEFAULT_MM_RATES: dict[str, float] = {
    "RUSFAR": 13.75,
    "RUSFAR1M": 14.04,
    "RUSFAR3M": 14.27,
    "RUSFARCNY": 2.16,
    "RUSFARUSD": 1.86,
}


def resolve_auto_carry_rate(
    sym1: str,
    sym2: str,
    days_to_expiry: float,
    rates: dict[str, float] | None = None,
) -> tuple[float, str]:
    """Return (annualized_carry_pct, source_label) for a spread pair using MOEX RUSFAR rates."""
    r_map = {**_DEFAULT_MM_RATES, **(rates or {})}
    if days_to_expiry > 45:
        rub_key = "RUSFAR3M"
    elif days_to_expiry > 14:
        rub_key = "RUSFAR1M"
    else:
        rub_key = "RUSFAR"
    r_rub = float(r_map.get(rub_key, _DEFAULT_MM_RATES["RUSFAR3M"]))

    s1 = sym1.strip().upper()
    s2 = sym2.strip().upper()
    fx_label: str | None = None
    r_fx = 0.0
    if any(x.startswith(("GOLD", "GD")) for x in (s1, s2)):
        return 7.5, "Золото (USD carry ~7.50%)"
    if any(x.startswith(("SILV", "SV")) for x in (s1, s2)):
        return 9.7, "Серебро (USD carry ~9.70%)"
    if any(x.startswith(("CNY", "CR")) for x in (s1, s2)):
        r_fx = float(r_map.get("RUSFARCNY", _DEFAULT_MM_RATES["RUSFARCNY"]))
        fx_label = f"RUSFARCNY {r_fx:.2f}%"
    elif any(x.startswith(("SI", "USD")) for x in (s1, s2)):
        r_fx = float(r_map.get("RUSFARUSD", _DEFAULT_MM_RATES["RUSFARUSD"]))
        fx_label = f"RUSFARUSD {r_fx:.2f}%"
    elif any(x.startswith(("EU", "EUR")) for x in (s1, s2)):
        r_fx = 2.5
        fx_label = "EUR ~2.50%"

    net = round(r_rub - r_fx, 2)
    label = f"{rub_key} {r_rub:.2f}% − {fx_label}" if fx_label else f"{rub_key} {r_rub:.2f}%"
    return net, label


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
    hist_entries: list[tuple[str, float]] = field(default_factory=list)
    hist_ann_30d_pct: float | None = None
    hist_fetched_at: float = 0.0
    hist_backoff_until: float = 0.0

    intraday_day: str = ""
    fut_1m: dict[str, float] = field(default_factory=dict)
    fut_1m_vol: dict[str, float] = field(default_factory=dict)
    fut_1m_val: dict[str, float] = field(default_factory=dict)
    spot_1m: dict[str, float] = field(default_factory=dict)
    forecast_swaprate: float | None = None
    forecast_minutes: int = 0
    forecast_source: str = ""
    forecast_ref_rate: float | None = None
    forecast_vwap: float | None = None
    intraday_fetched_at: float = 0.0
    intraday_backoff_until: float = 0.0


class FundingMonitor:
    """Rate-limit-safe perpetual futures funding cache (official SWAPRATE + 10d history + intraday forecast)."""

    MD_TTL_NORMAL = 600.0
    MD_TTL_CLEARING = 30.0
    HIST_TTL = 14400.0
    INTRADAY_TTL = 300.0
    MM_TTL = 1800.0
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
        self._rates_cache: dict[str, Any] = {}
        self._rates_fetched_at: float = 0.0
        self._rates_backoff_until: float = 0.0
        self._mm_rates: dict[str, float] = dict(_DEFAULT_MM_RATES)
        self._mm_fetched_at: float = 0.0
        self._mm_backoff_until: float = 0.0

    def get_money_market_rates(self) -> dict[str, float]:
        return dict(self._mm_rates)

    def get_perpetual_annualized_funding(self, symbol: str) -> float | None:
        meta = self._registry.resolve(symbol)
        state = self._states.get(meta.secid.upper())
        if state is None:
            return None
        return state.hist_ann_30d_pct

    async def refresh_money_market_rates(self) -> dict[str, float]:
        if not self._enable_network:
            return dict(self._mm_rates)
        now_mono = time.monotonic()
        if (
            self._mm_fetched_at > 0 and now_mono - self._mm_fetched_at < self.MM_TTL
        ) or now_mono < self._mm_backoff_until:
            return dict(self._mm_rates)
        try:
            payload = await self._throttled_get_json(
                "http://iss.moex.com/iss/engines/stock/markets/index/boards/MMIX/securities.json",
                {"iss.meta": "off", "iss.only": "marketdata"},
            )
            md_blk = payload.get("marketdata", {})
            cols: list[str] = md_blk.get("columns", [])
            rows: list[list[Any]] = md_blk.get("data", [])
            if "SECID" in cols and "CURRENTVALUE" in cols:
                i_sec = cols.index("SECID")
                i_val = cols.index("CURRENTVALUE")
                updated: dict[str, float] = {}
                for row in rows:
                    sec = str(row[i_sec] or "").upper()
                    val = row[i_val]
                    if sec in _DEFAULT_MM_RATES and val is not None:
                        updated[sec] = float(val)
                if updated:
                    self._mm_rates.update(updated)
            self._mm_fetched_at = time.monotonic()
        except Exception as exc:
            self._mm_backoff_until = time.monotonic() + self.ERROR_BACKOFF
            logger.debug("MOEX MMIX RUSFAR fetch failed: %s", exc)
        return dict(self._mm_rates)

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
        now_msk = datetime.now(MSK)
        today_msk = now_msk.strftime("%Y-%m-%d")
        seed = _OFFLINE_SEED_FUNDING.get(secid_up)
        if seed:
            hist_vals = [float(x) for x in seed["hist"]]
            hist_entries: list[tuple[str, float]] = []
            d_cursor = now_msk.date()
            for val in reversed(hist_vals):
                while d_cursor.weekday() >= 5:
                    d_cursor -= timedelta(days=1)
                hist_entries.append((d_cursor.strftime("%Y-%m-%d"), val))
                d_cursor -= timedelta(days=1)
            hist_entries.reverse()
            last_px = float(seed["last_price"])
            ann_30d = (
                round((sum(hist_vals) / len(hist_vals)) / last_px * 247.0 * 100.0, 2)
                if (hist_vals and last_px > 0)
                else None
            )
            return _SymbolFundingState(
                settled_swaprate=float(seed["settled"]),
                settled_date=today_msk,
                last_price=last_px,
                prev_settle=last_px,
                hist_rates=hist_vals,
                hist_entries=hist_entries,
                hist_ann_30d_pct=ann_30d,
                intraday_day=today_msk,
                forecast_swaprate=float(seed["forecast"]) if seed["forecast"] is not None else None,
                forecast_minutes=int(seed["minutes"]),
                forecast_source=str(seed.get("forecast_source") or ("spot" if seed["forecast"] is not None else "")),
                md_fetched_at=time.monotonic(),
                hist_fetched_at=time.monotonic(),
                intraday_fetched_at=time.monotonic(),
            )
        return _SymbolFundingState(
            settled_swaprate=0.0,
            settled_date=today_msk,
            hist_rates=[],
            hist_entries=[],
            md_fetched_at=time.monotonic(),
            hist_fetched_at=time.monotonic(),
            intraday_fetched_at=time.monotonic(),
        )

    async def _fetch_cbrf_and_otc_rates(self) -> dict[str, Any]:
        now_mono = time.monotonic()
        if (
            self._rates_cache
            and now_mono - self._rates_fetched_at < self.INTRADAY_TTL
        ) or now_mono < self._rates_backoff_until:
            return self._rates_cache
        try:
            payload = await self._throttled_get_json(
                "http://iss.moex.com/iss/statistics/engines/currency/markets/selt/rates.json",
                {"iss.meta": "off"},
            )
            parsed: dict[str, Any] = {}
            cbrf_blk = payload.get("cbrf", {})
            c_cols: list[str] = cbrf_blk.get("columns", [])
            c_rows: list[list[Any]] = cbrf_blk.get("data", [])
            if c_rows:
                row = c_rows[0]
                for key in ("CBRF_USD_LAST", "CBRF_USD_TRADEDATE", "CBRF_EUR_LAST", "CBRF_EUR_TRADEDATE"):
                    if key in c_cols:
                        parsed[key] = row[c_cols.index(key)]

            wap_blk = payload.get("wap_rates", {})
            w_cols: list[str] = wap_blk.get("columns", [])
            w_rows: list[list[Any]] = wap_blk.get("data", [])
            if w_rows and "secid" in w_cols and "price" in w_cols:
                i_sec = w_cols.index("secid")
                i_px = w_cols.index("price")
                i_dt = w_cols.index("tradedate") if "tradedate" in w_cols else -1
                for wr in w_rows:
                    if str(wr[i_sec]) == "USD000UTSTOM" and wr[i_px] is not None:
                        parsed["WAP_USD_PRICE"] = float(wr[i_px])
                        parsed["WAP_USD_DATE"] = str(wr[i_dt]) if (i_dt >= 0 and wr[i_dt]) else ""
                        break
            self._rates_cache = parsed
            self._rates_fetched_at = time.monotonic()
        except Exception as exc:
            self._rates_backoff_until = time.monotonic() + self.ERROR_BACKOFF
            logger.debug("MOEX selt rates fetch failed: %s", exc)
        return self._rates_cache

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

        # 2. Historical SWAPRATE (90d for chart bars + last 10d for stats, TTL 4h)
        if now_mono >= state.hist_backoff_until and (now_mono - state.hist_fetched_at >= self.HIST_TTL):
            try:
                from_date = (now_msk - timedelta(days=90)).strftime("%Y-%m-%d")
                payload = await self._throttled_get_json(
                    f"http://iss.moex.com/iss/history/engines/futures/markets/forts/boards/RFUD/securities/{secid_exact}.json",
                    {"from": from_date, "iss.meta": "off"},
                )
                h_blk = payload.get("history", {})
                h_cols: list[str] = h_blk.get("columns", [])
                h_rows: list[list[Any]] = h_blk.get("data", [])
                if "SWAPRATE" in h_cols:
                    i_sr = h_cols.index("SWAPRATE")
                    i_dt = h_cols.index("TRADEDATE") if "TRADEDATE" in h_cols else -1
                    i_sp = h_cols.index("SETTLEPRICE") if "SETTLEPRICE" in h_cols else -1
                    entries: list[tuple[str, float]] = []
                    daily_ratios: list[float] = []
                    fallback_px = state.prev_settle or state.last_price or 0.0
                    for r in h_rows:
                        if r[i_sr] is None:
                            continue
                        rate_val = float(r[i_sr])
                        d_str = str(r[i_dt]) if (i_dt >= 0 and r[i_dt]) else ""
                        entries.append((d_str, rate_val))
                        sp_val = float(r[i_sp]) if (i_sp >= 0 and r[i_sp] is not None) else fallback_px
                        if sp_val > 0:
                            daily_ratios.append(rate_val / sp_val)
                    last10 = [rate for _, rate in entries[-10:]]
                    r30 = daily_ratios[-30:]
                    new_ann_30d = round((sum(r30) / len(r30)) * 247.0 * 100.0, 2) if r30 else None
                    if entries != state.hist_entries or last10 != state.hist_rates or new_ann_30d != state.hist_ann_30d_pct:
                        state.hist_entries = entries
                        state.hist_rates = last10
                        state.hist_ann_30d_pct = new_ann_30d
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
            spot_url, k1, k2, use_value_multiplier = spec
            if state.intraday_day != today_msk:
                state.intraday_day = today_msk
                state.fut_1m.clear()
                state.fut_1m_vol.clear()
                state.fut_1m_val.clear()
                state.spot_1m.clear()
                state.forecast_swaprate = None
                state.forecast_minutes = 0
                state.forecast_source = ""
                state.forecast_ref_rate = None
                state.forecast_vwap = None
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
                    if use_value_multiplier:
                        val_mult = self._registry.resolve(secid_up).value_multiplier
                        if val_mult > 0:
                            new_fc *= val_mult
                    if (
                        state.forecast_swaprate != new_fc
                        or state.forecast_minutes != len(diffs)
                        or state.forecast_source != "spot"
                    ):
                        state.forecast_swaprate = new_fc
                        state.forecast_minutes = len(diffs)
                        state.forecast_source = "spot"
                        changed = True
                state.intraday_fetched_at = time.monotonic()
            except Exception as exc:
                state.intraday_backoff_until = time.monotonic() + self.ERROR_BACKOFF
                logger.debug("Funding intraday forecast fetch failed for %s: %s", secid_exact, exc)
        elif (
            secid_up in _CBRF_FORECAST_SPECS
            and now_msk.weekday() < 5
            and "10:00" <= hhmm <= "18:52"
            and now_mono >= state.intraday_backoff_until
            and (now_mono - state.intraday_fetched_at >= self.INTRADAY_TTL)
        ):
            ccy_code, k1, k2 = _CBRF_FORECAST_SPECS[secid_up]
            if state.intraday_day != today_msk:
                state.intraday_day = today_msk
                state.fut_1m.clear()
                state.fut_1m_vol.clear()
                state.fut_1m_val.clear()
                state.spot_1m.clear()
                state.forecast_swaprate = None
                state.forecast_minutes = 0
                state.forecast_source = ""
                state.forecast_ref_rate = None
                state.forecast_vwap = None
            try:
                if hhmm <= "15:40" or not state.fut_1m:
                    fut_url = f"http://iss.moex.com/iss/engines/futures/markets/forts/boards/RFUD/securities/{secid_exact}/candles.json"
                    await self._fetch_1m_incremental(
                        fut_url,
                        state.fut_1m,
                        today_msk,
                        vol_target=state.fut_1m_vol,
                        val_target=state.fut_1m_val,
                    )

                window_ts = [
                    ts
                    for ts in state.fut_1m
                    if ts[:10] == today_msk and "10:00" <= ts[11:16] < "15:30"
                ]
                if window_ts:
                    tot_vol = sum(state.fut_1m_vol.get(ts, 0.0) for ts in window_ts)
                    if tot_vol > 0:
                        close_vwap = sum(state.fut_1m[ts] * state.fut_1m_vol.get(ts, 0.0) for ts in window_ts) / tot_vol
                        tot_val = sum(state.fut_1m_val.get(ts, 0.0) for ts in window_ts)
                        lot_sz = max(1, self._registry.resolve(secid_up).lot_size)
                        if tot_val > 0 and close_vwap > 0:
                            val_vwap = tot_val / (tot_vol * lot_sz)
                            if abs(val_vwap - close_vwap) / close_vwap <= 0.05:
                                vwap = val_vwap
                            else:
                                vwap = close_vwap
                        else:
                            vwap = close_vwap
                    else:
                        vwap = sum(state.fut_1m[ts] for ts in window_ts) / len(window_ts)

                    mins = len(window_ts)
                    vwap_round = round(vwap, 4)

                    rates = await self._fetch_cbrf_and_otc_rates()
                    p_ref: float | None = None
                    if ccy_code == "USD":
                        cbrf_px = rates.get("CBRF_USD_LAST")
                        cbrf_dt = str(rates.get("CBRF_USD_TRADEDATE") or "")
                        if cbrf_px is not None and cbrf_dt > today_msk:
                            p_ref = float(cbrf_px)
                    else:
                        cbrf_eur = rates.get("CBRF_EUR_LAST")
                        cbrf_eur_dt = str(rates.get("CBRF_EUR_TRADEDATE") or "")
                        if cbrf_eur is not None and cbrf_eur_dt > today_msk:
                            p_ref = float(cbrf_eur)

                    if p_ref is not None and p_ref > 0:
                        d = vwap - p_ref
                        cap_ref = state.prev_settle or p_ref
                        new_fc = apply_moex_swap_caps(d, cap_ref, k1, k2)
                        ref_round = round(p_ref, 4)
                        if (
                            state.forecast_swaprate != new_fc
                            or state.forecast_minutes != mins
                            or state.forecast_source != "cbrf_exact"
                            or state.forecast_ref_rate != ref_round
                            or state.forecast_vwap != vwap_round
                        ):
                            state.forecast_swaprate = new_fc
                            state.forecast_minutes = mins
                            state.forecast_source = "cbrf_exact"
                            state.forecast_ref_rate = ref_round
                            state.forecast_vwap = vwap_round
                            changed = True
                    else:
                        if (
                            state.forecast_swaprate is not None
                            or state.forecast_source != "cbrf_waiting"
                            or state.forecast_minutes != mins
                            or state.forecast_vwap != vwap_round
                        ):
                            state.forecast_swaprate = None
                            state.forecast_minutes = mins
                            state.forecast_source = "cbrf_waiting"
                            state.forecast_ref_rate = None
                            state.forecast_vwap = vwap_round
                            changed = True
                state.intraday_fetched_at = time.monotonic()
            except Exception as exc:
                state.intraday_backoff_until = time.monotonic() + self.ERROR_BACKOFF
                logger.debug("CBRF funding forecast failed for %s: %s", secid_exact, exc)

        return changed

    async def _fetch_1m_incremental(
        self,
        url: str,
        target: dict[str, float],
        today_msk: str,
        vol_target: dict[str, float] | None = None,
        val_target: dict[str, float] | None = None,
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
            iv = cols.index("volume") if "volume" in cols else -1
            ival = cols.index("value") if "value" in cols else -1
            for r in rows:
                ts_str = str(r[ib] or "")
                cl = r[ic]
                if ts_str.startswith(today_msk) and cl is not None:
                    target[ts_str] = float(cl)
                    if vol_target is not None and iv >= 0 and r[iv] is not None:
                        vol_target[ts_str] = float(r[iv])
                    if val_target is not None and ival >= 0 and r[ival] is not None:
                        val_target[ts_str] = float(r[ival])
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
            if state.settled_swaprate is None and state.forecast_swaprate is None and not state.hist_entries:
                continue

            lot_sz = max(1, meta.lot_size)
            has_spot_forecast = (meta.secid.upper() in _FORECAST_SPECS) or (meta.secid.upper() in _CBRF_FORECAST_SPECS)
            eff_settled_rate = state.settled_swaprate
            eff_settled_date = state.settled_date
            if eff_settled_rate is None and state.hist_entries:
                eff_settled_date, eff_settled_rate = state.hist_entries[-1]
            settled_rub = round(eff_settled_rate * lot_sz, 2) if eff_settled_rate is not None else None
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

            events: list[dict[str, Any]] = []
            for d_str, rate in state.hist_entries:
                if not d_str:
                    continue
                try:
                    dt_ev = datetime.strptime(f"{d_str} 18:50:00", "%Y-%m-%d %H:%M:%S").replace(tzinfo=MSK)
                    events.append(
                        {
                            "time": int(dt_ev.timestamp()),
                            "date": d_str,
                            "rubPerLot": round(rate * lot_sz, 2),
                        }
                    )
                except ValueError:
                    continue
            if settled_rub is not None and eff_settled_date:
                if not events or events[-1]["date"] != eff_settled_date:
                    try:
                        dt_ev = datetime.strptime(f"{eff_settled_date} 18:50:00", "%Y-%m-%d %H:%M:%S").replace(
                            tzinfo=MSK
                        )
                        events.append(
                            {
                                "time": int(dt_ev.timestamp()),
                                "date": eff_settled_date,
                                "rubPerLot": settled_rub,
                            }
                        )
                    except ValueError:
                        pass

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
                    "forecastSource": state.forecast_source,
                    "forecastRefRate": state.forecast_ref_rate,
                    "forecastVwap": state.forecast_vwap,
                    "settledRubPerLot": settled_rub,
                    "settledDate": eff_settled_date,
                    "prevSettledRubPerLot": prev_hist_rub,
                    "avg10dRubPerLot": avg10,
                    "posDays10d": pos_days,
                    "negDays10d": neg_days,
                    "totalDays10d": len(hist_rub),
                    "events": events,
                }
            )
        return items
