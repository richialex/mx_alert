from __future__ import annotations

import asyncio
import logging
import time
from collections import defaultdict
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import WebSocket
from starlette.websockets import WebSocketState

from .candle_cache import CandleCache
from .db import Database, PaneRecord
from .providers.base import Bar, MarketDataProvider, Quote, SpreadQuoteBar
from .spread_engine import (
    SpreadConfig,
    compute_bid_ask_spread,
    compute_single_snapshot,
    compute_spread_snapshot,
    extract_pane_tick,
    is_moex_trading_time,
    spread_pair_key,
)
from .funding import FundingMonitor
from .lot_sizes import InstrumentRegistry
from .telegram_bot import TelegramNotifier

logger = logging.getLogger(__name__)
MSK = ZoneInfo("Europe/Moscow")


def format_mtf_signal_messages(pair: str, direction: str, level: int, last_px: float) -> tuple[str, str]:
    """Build strength-coded Telegram HTML message and UI toast text for MTF level transitions."""
    if level >= 3:
        icon, strength, short = "🔴🚨", "МАКСИМАЛЬНЫЙ", "максимальный"
    elif level == 2:
        icon, strength, short = "🟠🔥", "СИЛЬНЫЙ", "сильный"
    else:
        icon, strength, short = "🟡", "СЛАБЫЙ", "слабый"
    arrow = "▲ ВВЕРХ" if direction == "up" else "▼ ВНИЗ"
    tg_msg = (
        f"{icon} <b>{strength} MTF-сигнал (Ур. {level}) — {pair}</b>\n"
        f"Направление: <b>{arrow}</b> (все активные ТФ за BB {level})\n"
        f"Спред: <b>{last_px:.4f}</b>"
    )
    toast_msg = f"{icon} {pair}: {short} MTF {arrow} ур.{level} ({last_px:.4f})"
    return tg_msg, toast_msg


class SpreadHub:
    """Coordinates market streams, spread computation, alert checking, and WS broadcast."""

    def __init__(
        self,
        db: Database,
        provider: MarketDataProvider,
        notifier: TelegramNotifier,
        candle_cache: CandleCache | None = None,
        lot_registry: InstrumentRegistry | None = None,
        funding_monitor: FundingMonitor | None = None,
    ) -> None:
        self._db = db
        self._provider = provider
        self._notifier = notifier
        self._candle_cache = candle_cache
        self._lot_registry = lot_registry or InstrumentRegistry(enable_network=(provider.name != "mock"))
        self._funding_monitor = funding_monitor or FundingMonitor(
            self._lot_registry,
            enable_network=(provider.name != "mock"),
        )

        self._bars: dict[tuple[str, int], list[Bar]] = {}
        self._dirty_bars: dict[tuple[str, int], dict[int, Bar]] = defaultdict(dict)
        self._stream_requested_bars: dict[tuple[str, int], int] = {}
        self._stream_panes: dict[tuple[str, int], set[str]] = defaultdict(set)
        self._pane_streams: dict[str, set[tuple[str, int]]] = defaultdict(set)
        self._snapshots: dict[str, dict[str, Any]] = {}
        self._pane_max_bars: dict[str, int] = {}
        self._last_mtf_closed_bar: dict[str, int] = {}
        self._sent_funding_alerts: dict[tuple[str, str], str] = {}
        self._sent_funding_cbrf_alerts: dict[tuple[str, str], str] = {}
        self._fv_daily_bars: dict[str, tuple[float, list[Bar]]] = {}
        self._ws_clients: dict[str, set[WebSocket]] = defaultdict(set)
        self._ws_active_panes: dict[WebSocket, set[str]] = {}
        self._dirty_panes: set[str] = set()
        self._latest_quotes: dict[str, Quote] = {}
        self._quote_sym_panes: dict[str, set[str]] = defaultdict(set)
        self._pane_quote_syms: dict[str, set[str]] = defaultdict(set)
        self._pair_panes: dict[str, set[str]] = defaultdict(set)
        self._pane_pair_key: dict[str, str] = {}
        self._pair_cfgs: dict[str, SpreadConfig] = {}
        self._pair_quote_bars: dict[str, list[SpreadQuoteBar]] = {}
        self._dirty_quote_bars: dict[str, dict[int, SpreadQuoteBar]] = defaultdict(dict)
        self._last_quote_prune_at: float = 0.0
        self._lock = asyncio.Lock()
        self._sync_lock = asyncio.Lock()
        self._warmup_task: asyncio.Task[None] | None = None
        self._flush_task: asyncio.Task[None] | None = None
        self._cache_flush_task: asyncio.Task[None] | None = None
        self._funding_task: asyncio.Task[None] | None = None
        self._closed = False

    @property
    def provider_name(self) -> str:
        return self._provider.name

    @property
    def provider_connected(self) -> bool:
        return self._provider.is_connected

    async def startup(self) -> None:
        self._closed = False
        self._flush_task = asyncio.create_task(self._flush_loop())
        self._warmup_task = asyncio.create_task(self._warmup_panes())
        self._funding_task = asyncio.create_task(self._funding_loop())
        if self._candle_cache is not None:
            self._cache_flush_task = asyncio.create_task(self._cache_flush_loop())

    def _seed_funding_alerts_from_snapshot_locked(self, pane_id: str, snapshot: dict[str, Any]) -> None:
        today_msk = datetime.now(MSK).strftime("%Y-%m-%d")
        for f in snapshot.get("funding") or []:
            if f.get("statusPhase") in ("settled_today", "settled_today_fri") and f.get("settledRubPerLot") is not None:
                ev_date = str(f.get("settledDate") or today_msk)
                self._sent_funding_alerts[(pane_id, str(f["symbol"]).upper())] = ev_date
            if (
                f.get("statusPhase") == "intraday_forecast"
                and f.get("forecastSource") == "cbrf_exact"
                and f.get("forecastRubPerLot") is not None
            ):
                self._sent_funding_cbrf_alerts[(pane_id, str(f["symbol"]).upper())] = today_msk

    async def _funding_loop(self) -> None:
        while not self._closed:
            hhmm = datetime.now(MSK).strftime("%H:%M")
            await asyncio.sleep(30.0 if "18:48" <= hhmm <= "19:15" else 60.0)
            if self._closed:
                break
            try:
                panes = self._db.get_all_panes()
                perp_symbols: set[str] = set()
                for p in panes:
                    cfg = SpreadConfig.from_dict(p.config)
                    if self._lot_registry.resolve(cfg.instrument1).is_perpetual:
                        perp_symbols.add(cfg.instrument1)
                    if cfg.mode != "single" and self._lot_registry.resolve(cfg.instrument2).is_perpetual:
                        perp_symbols.add(cfg.instrument2)
                if not perp_symbols:
                    continue
                updated_secids = await self._funding_monitor.refresh_symbols(perp_symbols)
                tg_messages: list[tuple[int | None, str]] = []
                events_to_emit: list[tuple[str, dict[str, Any]]] = []
                async with self._lock:
                    for p in panes:
                        cfg = SpreadConfig.from_dict(p.config)
                        if updated_secids:
                            s1 = self._lot_registry.resolve(cfg.instrument1).secid.upper()
                            s2 = self._lot_registry.resolve(cfg.instrument2).secid.upper() if cfg.mode != "single" else ""
                            if s1 in updated_secids or s2 in updated_secids:
                                self._dirty_panes.add(p.id)
                        if not cfg.funding_alerts_enabled and not cfg.funding_cbrf_alerts_enabled:
                            continue
                        b1 = self._bars.get((cfg.instrument1.strip().upper(), cfg.base_tf_sec), [])
                        b2 = (
                            self._bars.get((cfg.instrument2.strip().upper(), cfg.base_tf_sec), [])
                            if cfg.mode != "single"
                            else []
                        )
                        items = self._funding_monitor.build_pane_funding(
                            cfg,
                            b1[-1].close if b1 else None,
                            b2[-1].close if b2 else None,
                        )
                        pair_label = cfg.instrument1 if cfg.mode == "single" else f"{cfg.instrument1}/{cfg.instrument2}"
                        today_msk = datetime.now(MSK).strftime("%Y-%m-%d")
                        for f in items:
                            sym_up = str(f["symbol"]).upper()
                            if (
                                cfg.funding_cbrf_alerts_enabled
                                and f.get("statusPhase") == "intraday_forecast"
                                and f.get("forecastSource") == "cbrf_exact"
                                and f.get("forecastRubPerLot") is not None
                            ):
                                cbrf_key = (p.id, sym_up)
                                if self._sent_funding_cbrf_alerts.get(cbrf_key) != today_msk:
                                    self._sent_funding_cbrf_alerts[cbrf_key] = today_msk
                                    rub = float(f["forecastRubPerLot"])
                                    long_rub = -rub
                                    short_rub = rub
                                    pct = float(f.get("primaryPct") or 0.0)
                                    ref_rate = f.get("forecastRefRate")
                                    vwap = f.get("forecastVwap")
                                    user = self._db.get_user(p.user_id)
                                    chat_id = user.telegram_id if user else None
                                    details = []
                                    if ref_rate is not None:
                                        details.append(f"курс ЦБ {ref_rate}")
                                    if vwap is not None:
                                        details.append(f"VWAP {vwap}")
                                    detail_line = f"\n({' · '.join(details)})" if details else ""
                                    msg_text = (
                                        f"📊 <b>Прогноз фандинга {f['symbol']} по курсу ЦБ</b> ({pair_label})\n"
                                        f"Прогноз: <b>{rub:+.2f} ₽/лот</b> ({pct:+.4f}%)\n"
                                        f"Лонг: <b>{long_rub:+.2f} ₽</b> / Шорт: <b>{short_rub:+.2f} ₽</b>"
                                        f"{detail_line}"
                                    )
                                    toast_text = (
                                        f"Прогноз ЦБ {f['symbol']}: {rub:+.2f} ₽/лот "
                                        f"(Лонг {long_rub:+.2f} / Шорт {short_rub:+.2f})"
                                    )
                                    tg_messages.append((chat_id, msg_text))
                                    events_to_emit.append(
                                        (
                                            p.user_id,
                                            {
                                                "type": "funding_alert",
                                                "paneId": p.id,
                                                "symbol": f["symbol"],
                                                "message": toast_text,
                                            },
                                        )
                                    )

                            if not cfg.funding_alerts_enabled:
                                continue
                            if f.get("statusPhase") not in ("settled_today", "settled_today_fri"):
                                continue
                            if f.get("settledRubPerLot") is None:
                                continue
                            ev_date = str(f.get("settledDate") or today_msk)
                            alert_key = (p.id, sym_up)
                            if self._sent_funding_alerts.get(alert_key) == ev_date:
                                continue
                            self._sent_funding_alerts[alert_key] = ev_date
                            rub = float(f["settledRubPerLot"])
                            long_rub = -rub
                            short_rub = rub
                            pct = float(f.get("primaryPct") or 0.0)
                            user = self._db.get_user(p.user_id)
                            chat_id = user.telegram_id if user else None
                            msg_text = (
                                f"💰 <b>Фандинг {f['symbol']}</b> ({pair_label}, 18:50 мск)\n"
                                f"Ставка: <b>{rub:+.2f} ₽/лот</b> ({pct:+.4f}%)\n"
                                f"Лонг: <b>{long_rub:+.2f} ₽</b> / Шорт: <b>{short_rub:+.2f} ₽</b>"
                            )
                            toast_text = (
                                f"Фандинг {f['symbol']}: {rub:+.2f} ₽/лот "
                                f"(Лонг {long_rub:+.2f} / Шорт {short_rub:+.2f})"
                            )
                            tg_messages.append((chat_id, msg_text))
                            events_to_emit.append(
                                (
                                    p.user_id,
                                    {
                                        "type": "funding_alert",
                                        "paneId": p.id,
                                        "symbol": f["symbol"],
                                        "message": toast_text,
                                    },
                                )
                            )
                for chat_id, text in tg_messages:
                    await self._notifier.send_message(chat_id, text)
                for user_id, payload in events_to_emit:
                    await self.broadcast_user(user_id, payload)
            except asyncio.CancelledError:
                return
            except Exception as exc:
                logger.debug("Funding refresh loop error: %s", exc)

    async def _warmup_panes(self) -> None:
        await self._lot_registry.refresh_all()
        await self._funding_monitor.refresh_money_market_rates()
        for pane in self._db.get_all_panes():
            if self._closed:
                return
            try:
                await self.sync_pane_subscriptions(pane)
            except asyncio.CancelledError:
                return
            except Exception as exc:
                logger.warning("Initial sync failed for pane %s: %s", pane.id, exc)

    async def shutdown(self) -> None:
        self._closed = True
        for task in (self._warmup_task, self._flush_task, self._cache_flush_task, self._funding_task):
            if task is not None:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
        await self._flush_dirty_bars_to_cache()
        await self._funding_monitor.close()
        await self._provider.close()
        await self._notifier.close()

    async def register_ws(self, user_id: str, ws: WebSocket) -> None:
        self._ws_clients[user_id].add(ws)

    def unregister_ws(self, user_id: str, ws: WebSocket) -> None:
        self._ws_active_panes.pop(ws, None)
        clients = self._ws_clients.get(user_id)
        if clients:
            clients.discard(ws)

    def set_ws_active_panes(self, ws: WebSocket, pane_ids: list[str]) -> None:
        self._ws_active_panes[ws] = set(pane_ids)

    def _is_pane_watched_by_user(self, user_id: str, pane_id: str) -> bool:
        clients = self._ws_clients.get(user_id)
        if not clients:
            return False
        for ws in clients:
            active = self._ws_active_panes.get(ws)
            if active is None or pane_id in active:
                return True
        return False

    async def broadcast_user(self, user_id: str, message: dict[str, Any]) -> None:
        clients = list(self._ws_clients.get(user_id, set()))
        if not clients:
            return
        is_pane_tick = message.get("type") == "pane_tick"
        target_pane_id = message.get("paneId") if is_pane_tick else None
        dead: list[WebSocket] = []
        for ws in clients:
            if ws.client_state != WebSocketState.CONNECTED:
                dead.append(ws)
                continue
            if is_pane_tick and target_pane_id is not None:
                active = self._ws_active_panes.get(ws)
                if active is not None and target_pane_id not in active:
                    continue
            try:
                await asyncio.wait_for(ws.send_json(message), timeout=2.0)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.unregister_ws(user_id, ws)

    @staticmethod
    def _required_history_bars(cfg: SpreadConfig) -> int:
        output_bars = 1000 if cfg.base_tf_sec >= 14400 else 2000
        if cfg.mode == "single" or not cfg.mtf_enabled:
            return output_bars
        max_tf = max(
            cfg.tf1_sec if cfg.show1 else cfg.base_tf_sec,
            cfg.tf2_sec if cfg.show2 else cfg.base_tf_sec,
            cfg.tf3_sec if cfg.show3 else cfg.base_tf_sec,
            cfg.base_tf_sec,
        )
        max_len = max(cfg.len1, cfg.len2, cfg.len3)
        warmup = (max_tf // max(60, cfg.base_tf_sec)) * (max_len + 5)
        return min(6500, output_bars + warmup)

    async def _ensure_fv_daily_bars(self, sym: str) -> None:
        sym_up = sym.strip().upper()
        if not sym_up:
            return
        now_m = time.monotonic()
        cached = self._fv_daily_bars.get(sym_up)
        if cached is not None and (now_m - cached[0]) < 14400.0:
            return
        try:
            bars = await self._load_stream_history(sym_up, 86400, bars_count=60)
            if bars:
                self._fv_daily_bars[sym_up] = (time.monotonic(), bars)
        except Exception as exc:
            logger.debug("FV daily bars fetch failed for %s: %s", sym_up, exc)

    async def _load_stream_history(self, sym: str, tf: int, bars_count: int) -> list[Bar]:
        cached: list[Bar] = []
        if self._candle_cache is not None:
            cached = await asyncio.to_thread(self._candle_cache.get_bars, sym, tf, bars_count)

        has_enough_cache = len(cached) >= int(bars_count * 0.85)
        delta_from = (cached[-1].time - tf * 3) if has_enough_cache and cached else None

        try:
            fetched = await self._provider.get_history(sym, tf, bars_count=bars_count, from_ts=delta_from)
        except Exception as exc:
            if cached:
                logger.warning("Provider history failed for (%s, %s), using %d cached bars: %s", sym, tf, len(cached), exc)
                return cached
            raise

        if not fetched:
            return cached

        merged_map: dict[int, Bar] = {b.time: b for b in cached}
        for b in fetched:
            merged_map[b.time] = b
        merged = [merged_map[t] for t in sorted(merged_map)]
        if self._provider.name in ("alor", "moex_iss") and tf <= 3600:
            merged = [b for b in merged if is_moex_trading_time(b.time)]
        if len(merged) > bars_count:
            merged = merged[-bars_count:]

        if self._candle_cache is not None:
            if delta_from is not None:
                await asyncio.to_thread(self._candle_cache.upsert_bars_batch, {(sym, tf): fetched}, prune=False)
            else:
                await asyncio.to_thread(self._candle_cache.upsert_bars_batch, {(sym, tf): merged}, prune=True)
        return merged

    async def _flush_dirty_bars_to_cache(self) -> None:
        if self._candle_cache is None:
            return
        async with self._lock:
            batches = (
                {key: list(by_ts.values()) for key, by_ts in self._dirty_bars.items() if by_ts}
                if self._dirty_bars
                else {}
            )
            self._dirty_bars.clear()
            q_batches = (
                {pk: list(by_ts.values()) for pk, by_ts in self._dirty_quote_bars.items() if by_ts}
                if self._dirty_quote_bars
                else {}
            )
            self._dirty_quote_bars.clear()
            now_m = time.monotonic()
            should_prune_quotes = bool(q_batches) and (now_m - self._last_quote_prune_at >= 3600.0)
            if should_prune_quotes:
                self._last_quote_prune_at = now_m
        if batches:
            try:
                await asyncio.to_thread(self._candle_cache.upsert_bars_batch, batches, prune=False)
            except Exception as exc:
                logger.warning("Failed flushing dirty bars to cache: %s", exc)
        if q_batches:
            try:
                await asyncio.to_thread(
                    self._candle_cache.upsert_spread_quote_bars_batch,
                    q_batches,
                    90,
                    should_prune_quotes,
                )
            except Exception as exc:
                logger.warning("Failed flushing dirty quote bars to cache: %s", exc)

    async def _cache_flush_loop(self) -> None:
        while not self._closed:
            await asyncio.sleep(60.0)
            if self._closed:
                break
            await self._flush_dirty_bars_to_cache()

    def _seed_mtf_sigs_from_snapshot_locked(self, pane_id: str, snapshot: dict[str, Any]) -> None:
        closed_ts = snapshot.get("closedBarTime")
        if closed_ts is not None:
            self._last_mtf_closed_bar[pane_id] = int(closed_ts)
        else:
            self._last_mtf_closed_bar.pop(pane_id, None)

    async def sync_pane_subscriptions(self, pane: PaneRecord) -> dict[str, Any]:
        async with self._sync_lock:
            cfg = SpreadConfig.from_dict(pane.config)
            bars_count = self._required_history_bars(cfg)
            if cfg.mode == "single":
                needed = {(cfg.instrument1.strip().upper(), cfg.base_tf_sec)}
            else:
                needed = {
                    (cfg.instrument1.strip().upper(), cfg.base_tf_sec),
                    (cfg.instrument2.strip().upper(), cfg.base_tf_sec),
                }

            to_unsubscribe: list[tuple[str, int]] = []
            to_fetch: list[tuple[str, int, bool]] = []
            needed_quote_syms: set[str] = (
                {cfg.instrument1.strip().upper(), cfg.instrument2.strip().upper()}
                if cfg.mode != "single"
                else set()
            )
            new_pair_key: str | None = spread_pair_key(cfg) if cfg.mode != "single" else None
            quotes_to_unsub: list[str] = []
            quotes_to_sub: list[str] = []
            need_load_quote_bars = False

            async with self._lock:
                old = self._pane_streams.get(pane.id, set())
                removed = old - needed
                for key in removed:
                    self._stream_panes[key].discard(pane.id)
                    if not self._stream_panes[key]:
                        self._stream_panes.pop(key, None)
                        self._bars.pop(key, None)
                        self._stream_requested_bars.pop(key, None)
                        to_unsubscribe.append(key)
                self._pane_streams[pane.id] = set()

                for sym, tf in needed:
                    key = (sym.upper(), tf)
                    self._stream_panes[key].add(pane.id)
                    self._pane_streams[pane.id].add(key)
                    prev_requested = self._stream_requested_bars.get(key, 0)
                    if key not in self._bars or bars_count > prev_requested:
                        to_fetch.append((sym.upper(), tf, key not in self._bars))

                old_q = self._pane_quote_syms.get(pane.id, set())
                for qsym in old_q - needed_quote_syms:
                    self._quote_sym_panes[qsym].discard(pane.id)
                    if not self._quote_sym_panes[qsym]:
                        self._quote_sym_panes.pop(qsym, None)
                        self._latest_quotes.pop(qsym, None)
                        quotes_to_unsub.append(qsym)
                self._pane_quote_syms[pane.id] = set(needed_quote_syms)
                for qsym in needed_quote_syms:
                    was_empty = not self._quote_sym_panes.get(qsym)
                    self._quote_sym_panes[qsym].add(pane.id)
                    if was_empty:
                        quotes_to_sub.append(qsym)

                old_pk = self._pane_pair_key.get(pane.id)
                if old_pk and old_pk != new_pair_key:
                    self._pair_panes[old_pk].discard(pane.id)
                    if not self._pair_panes[old_pk]:
                        self._pair_panes.pop(old_pk, None)
                        self._pair_quote_bars.pop(old_pk, None)
                        self._pair_cfgs.pop(old_pk, None)
                if new_pair_key is not None:
                    self._pane_pair_key[pane.id] = new_pair_key
                    self._pair_panes[new_pair_key].add(pane.id)
                    self._pair_cfgs[new_pair_key] = cfg
                    if new_pair_key not in self._pair_quote_bars:
                        need_load_quote_bars = True
                else:
                    self._pane_pair_key.pop(pane.id, None)

            for sym, tf in to_unsubscribe:
                await self._provider.unsubscribe(sym, tf)
            for qsym in quotes_to_unsub:
                await self._provider.unsubscribe_quotes(qsym)

            await self._lot_registry.ensure_symbol(cfg.instrument1)
            if cfg.mode != "single":
                await self._lot_registry.ensure_symbol(cfg.instrument2)

            perp_syms: list[str] = []
            if self._lot_registry.resolve(cfg.instrument1).is_perpetual:
                perp_syms.append(cfg.instrument1)
            if cfg.mode != "single" and self._lot_registry.resolve(cfg.instrument2).is_perpetual:
                perp_syms.append(cfg.instrument2)
            if perp_syms:
                await self._funding_monitor.ensure_initial(perp_syms)
            if cfg.mode != "single" and cfg.fv_enabled:
                await self._funding_monitor.refresh_money_market_rates()
                await self._ensure_fv_daily_bars(cfg.instrument1)
                await self._ensure_fv_daily_bars(cfg.instrument2)

            fetched: list[tuple[tuple[str, int], list[Bar], bool]] = []
            for sym, tf, is_new in to_fetch:
                bars = await self._load_stream_history(sym, tf, bars_count=bars_count)
                fetched.append(((sym, tf), bars, is_new))

            loaded_q_bars: list[SpreadQuoteBar] | None = None
            if need_load_quote_bars and new_pair_key is not None and self._candle_cache is not None:
                loaded_q_bars = await asyncio.to_thread(
                    self._candle_cache.get_spread_quote_bars, new_pair_key, 10000
                )
                if self._provider.name in ("alor", "moex_iss"):
                    loaded_q_bars = [qb for qb in loaded_q_bars if is_moex_trading_time(qb.time)]

            async with self._lock:
                for key, bars, _ in fetched:
                    if key in self._stream_panes and self._stream_panes[key]:
                        self._bars[key] = bars
                        self._stream_requested_bars[key] = max(self._stream_requested_bars.get(key, 0), bars_count)
                if new_pair_key is not None and new_pair_key not in self._pair_quote_bars:
                    self._pair_quote_bars[new_pair_key] = loaded_q_bars if loaded_q_bars is not None else []
                snapshot = self._recompute_pane_locked(pane)
                self._seed_mtf_sigs_from_snapshot_locked(pane.id, snapshot)
                self._seed_funding_alerts_from_snapshot_locked(pane.id, snapshot)

            for key, _, is_new in fetched:
                if is_new and key in self._stream_panes and self._stream_panes[key]:
                    await self._provider.subscribe(key[0], key[1], self._on_bar)
            for qsym in quotes_to_sub:
                if qsym in self._quote_sym_panes and self._quote_sym_panes[qsym]:
                    await self._provider.subscribe_quotes(qsym, self._on_quote)

            return snapshot

    async def remove_pane(self, pane_id: str) -> None:
        async with self._sync_lock:
            to_unsubscribe: list[tuple[str, int]] = []
            quotes_to_unsub: list[str] = []
            async with self._lock:
                self._dirty_panes.discard(pane_id)
                old = self._pane_streams.pop(pane_id, set())
                for key in old:
                    self._stream_panes[key].discard(pane_id)
                    if not self._stream_panes[key]:
                        self._stream_panes.pop(key, None)
                        self._bars.pop(key, None)
                        self._stream_requested_bars.pop(key, None)
                        to_unsubscribe.append(key)
                old_q = self._pane_quote_syms.pop(pane_id, set())
                for qsym in old_q:
                    self._quote_sym_panes[qsym].discard(pane_id)
                    if not self._quote_sym_panes[qsym]:
                        self._quote_sym_panes.pop(qsym, None)
                        self._latest_quotes.pop(qsym, None)
                        quotes_to_unsub.append(qsym)
                old_pk = self._pane_pair_key.pop(pane_id, None)
                if old_pk:
                    self._pair_panes[old_pk].discard(pane_id)
                    if not self._pair_panes[old_pk]:
                        self._pair_panes.pop(old_pk, None)
                        self._pair_quote_bars.pop(old_pk, None)
                        self._pair_cfgs.pop(old_pk, None)
                self._snapshots.pop(pane_id, None)
                self._pane_max_bars.pop(pane_id, None)
                self._last_mtf_closed_bar.pop(pane_id, None)
                for ak in [k for k in self._sent_funding_alerts if k[0] == pane_id]:
                    self._sent_funding_alerts.pop(ak, None)
                for ak in [k for k in self._sent_funding_cbrf_alerts if k[0] == pane_id]:
                    self._sent_funding_cbrf_alerts.pop(ak, None)
            for sym, tf in to_unsubscribe:
                await self._provider.unsubscribe(sym, tf)
            for qsym in quotes_to_unsub:
                await self._provider.unsubscribe_quotes(qsym)

    async def ensure_pane_ready(self, pane: PaneRecord) -> dict[str, Any]:
        if pane.id in self._snapshots:
            return self._snapshots[pane.id]
        return await self.sync_pane_subscriptions(pane)

    async def load_more_history(
        self,
        pane: PaneRecord,
        before_ts: int,
        extra_bars: int = 1500,
    ) -> tuple[dict[str, Any], bool]:
        await self.ensure_pane_ready(pane)
        cfg = SpreadConfig.from_dict(pane.config)
        if cfg.mode == "single":
            needed = [(cfg.instrument1.strip().upper(), cfg.base_tf_sec)]
        else:
            needed = [
                (cfg.instrument1.strip().upper(), cfg.base_tf_sec),
                (cfg.instrument2.strip().upper(), cfg.base_tf_sec),
            ]

        older_by_key: dict[tuple[str, int], list[Bar]] = {}
        for sym, tf in needed:
            try:
                older = await self._provider.get_history(sym, tf, bars_count=extra_bars, to_ts=before_ts)
            except Exception as exc:
                logger.warning("Failed loading older history for (%s, %s): %s", sym, tf, exc)
                older = []
            if older:
                older_by_key[(sym, tf)] = older
                if self._candle_cache is not None:
                    await asyncio.to_thread(
                        self._candle_cache.upsert_bars_batch, {(sym, tf): older}, prune=False
                    )

        async with self._lock:
            for key, older in older_by_key.items():
                existing = self._bars.get(key, [])
                merged_map: dict[int, Bar] = {b.time: b for b in existing}
                for b in older:
                    merged_map[b.time] = b
                merged = [merged_map[t] for t in sorted(merged_map)]
                if len(merged) > 15000:
                    merged = merged[-15000:]
                self._bars[key] = merged
            default_max = 1000 if cfg.base_tf_sec >= 14400 else 2000
            prev_max = self._pane_max_bars.get(pane.id, default_max)
            next_max = min(12000, prev_max + extra_bars)
            self._pane_max_bars[pane.id] = next_max
            snapshot = self._recompute_pane_locked(pane)
            candles = snapshot.get("candles") or []
            new_oldest = int(candles[0]["time"]) if candles else before_ts
            has_more = (new_oldest < before_ts) and (next_max < 12000)

        return snapshot, has_more

    def _live_bid_ask_locked(self, cfg: SpreadConfig) -> dict[str, float] | None:
        if cfg.mode == "single":
            return None
        q1 = self._latest_quotes.get(cfg.instrument1.strip().upper())
        q2 = self._latest_quotes.get(cfg.instrument2.strip().upper())
        if q1 is None or q2 is None or q1.bid <= 0 or q1.ask <= 0 or q2.bid <= 0 or q2.ask <= 0:
            return None
        entry, exit_, mid = compute_bid_ask_spread(cfg, q1.bid, q1.ask, q2.bid, q2.ask)
        return {"entry": entry, "exit": exit_, "mid": mid}

    def _recompute_pane_locked(self, pane: PaneRecord) -> dict[str, Any]:
        cfg = SpreadConfig.from_dict(pane.config)
        default_max = 1000 if cfg.base_tf_sec >= 14400 else 2000
        max_out = self._pane_max_bars.get(pane.id, default_max)
        b1 = self._bars.get((cfg.instrument1.strip().upper(), cfg.base_tf_sec), [])
        if cfg.mode == "single":
            funding = self._funding_monitor.build_pane_funding(cfg, b1[-1].close if b1 else None, None)
            snapshot = compute_single_snapshot(b1, cfg, max_output_bars=max_out, funding=funding)
        else:
            b2 = self._bars.get((cfg.instrument2.strip().upper(), cfg.base_tf_sec), [])
            m1 = self._lot_registry.resolve(cfg.instrument1)
            m2 = self._lot_registry.resolve(cfg.instrument2)
            funding = self._funding_monitor.build_pane_funding(
                cfg,
                b1[-1].close if b1 else None,
                b2[-1].close if b2 else None,
            )
            pk = spread_pair_key(cfg)
            perp_ann_pct: float | None = None
            if m1.is_perpetual:
                perp_ann_pct = self._funding_monitor.get_perpetual_annualized_funding(cfg.instrument1)
            elif m2.is_perpetual:
                perp_ann_pct = self._funding_monitor.get_perpetual_annualized_funding(cfg.instrument2)
            d1_entry = self._fv_daily_bars.get(cfg.instrument1.strip().upper())
            d2_entry = self._fv_daily_bars.get(cfg.instrument2.strip().upper())
            snapshot = compute_spread_snapshot(
                b1,
                b2,
                cfg,
                max_output_bars=max_out,
                lot_size1=m1.lot_size,
                lot_size2=m2.lot_size,
                value_mult1=m1.value_multiplier,
                value_mult2=m2.value_multiplier,
                market1=m1.market_type,
                market2=m2.market_type,
                funding=funding,
                quote_bars=self._pair_quote_bars.get(pk),
                live_bid_ask=self._live_bid_ask_locked(cfg),
                expiry1=m1.last_trade_date,
                expiry2=m2.last_trade_date,
                mm_rates=self._funding_monitor.get_money_market_rates(),
                is_perp1=m1.is_perpetual,
                is_perp2=m2.is_perpetual,
                perp_funding_ann_pct=perp_ann_pct,
                daily_bars1=d1_entry[1] if d1_entry else None,
                daily_bars2=d2_entry[1] if d2_entry else None,
            )
        self._snapshots[pane.id] = snapshot
        return snapshot

    @staticmethod
    def _compute_close_price(cfg: SpreadConfig, c1: float, c2: float | None) -> float:
        if cfg.mode == "single":
            return round(c1, 5)
        assert c2 is not None
        if cfg.spread_type == "Divide":
            denom = c2 if c2 != 0 else 1e-9
            px = (c1 / denom) * cfg.multiplier
        else:
            px = (c1 - c2) * cfg.multiplier
        return round(px, 5)

    def _display_last_price_locked(self, cfg: SpreadConfig) -> float | None:
        b1 = self._bars.get((cfg.instrument1.strip().upper(), cfg.base_tf_sec), [])
        if not b1:
            return None
        if cfg.mode == "single":
            return self._compute_close_price(cfg, b1[-1].close, None)
        b2 = self._bars.get((cfg.instrument2.strip().upper(), cfg.base_tf_sec), [])
        if not b2:
            return None
        return self._compute_close_price(cfg, b1[-1].close, b2[-1].close)

    def _live_alert_price_locked(self, cfg: SpreadConfig) -> float | None:
        b1 = self._bars.get((cfg.instrument1.strip().upper(), cfg.base_tf_sec), [])
        if not b1:
            return None
        if cfg.mode == "single":
            return self._compute_close_price(cfg, b1[-1].close, None)
        b2 = self._bars.get((cfg.instrument2.strip().upper(), cfg.base_tf_sec), [])
        if not b2:
            return None
        if b1[-1].time != b2[-1].time:
            return None
        return self._compute_close_price(cfg, b1[-1].close, b2[-1].close)

    async def get_pane_last_price(self, pane: PaneRecord, trigger_source: str = "mid") -> float | None:
        await self.ensure_pane_ready(pane)
        async with self._lock:
            cfg = SpreadConfig.from_dict(pane.config)
            live_ba = self._live_bid_ask_locked(cfg)
            if live_ba is not None:
                key = trigger_source if trigger_source in ("mid", "entry", "exit") else "mid"
                return float(live_ba[key])
            px = self._display_last_price_locked(cfg)
            if px is not None:
                return px
            snap = self._snapshots.get(pane.id)
            raw = snap.get("lastPrice") if snap else None
            return float(raw) if raw is not None else None

    async def _on_quote(self, quote: Quote) -> None:
        if quote.bid <= 0 or quote.ask <= 0 or quote.bid > quote.ask:
            return
        if self._provider.name in ("alor", "moex_iss") and not is_moex_trading_time(quote.ts):
            return
        sym = quote.symbol.strip().upper()
        events_to_emit: list[tuple[str, dict[str, Any]]] = []
        tg_messages: list[tuple[int | None, str]] = []

        async with self._lock:
            self._latest_quotes[sym] = quote
            pane_ids = list(self._quote_sym_panes.get(sym, set()))
            if not pane_ids:
                return

            bar_ts = (int(quote.ts) // 60) * 60
            pair_vals: dict[str, tuple[float, float, float]] = {}

            for pid in pane_ids:
                pk = self._pane_pair_key.get(pid)
                if not pk:
                    continue
                if pk not in pair_vals:
                    cfg = self._pair_cfgs.get(pk)
                    if cfg is None:
                        continue
                    live_ba = self._live_bid_ask_locked(cfg)
                    if live_ba is None:
                        continue
                    entry_px = live_ba["entry"]
                    exit_px = live_ba["exit"]
                    mid_px = live_ba["mid"]
                    pair_vals[pk] = (entry_px, exit_px, mid_px)

                    q_series = self._pair_quote_bars.setdefault(pk, [])
                    if q_series and q_series[-1].time == bar_ts:
                        cur_bar = q_series[-1]
                        cur_bar.entry_high = max(cur_bar.entry_high, entry_px)
                        cur_bar.entry_low = min(cur_bar.entry_low, entry_px)
                        cur_bar.entry_close = entry_px
                        cur_bar.exit_high = max(cur_bar.exit_high, exit_px)
                        cur_bar.exit_low = min(cur_bar.exit_low, exit_px)
                        cur_bar.exit_close = exit_px
                        updated_bar = cur_bar
                    elif not q_series or bar_ts > q_series[-1].time:
                        updated_bar = SpreadQuoteBar(
                            time=bar_ts,
                            entry_open=entry_px,
                            entry_high=entry_px,
                            entry_low=entry_px,
                            entry_close=entry_px,
                            exit_open=exit_px,
                            exit_high=exit_px,
                            exit_low=exit_px,
                            exit_close=exit_px,
                        )
                        q_series.append(updated_bar)
                        if len(q_series) > 5000:
                            del q_series[: len(q_series) - 5000]
                    else:
                        updated_bar = None
                    if updated_bar is not None and self._candle_cache is not None:
                        self._dirty_quote_bars[pk][bar_ts] = updated_bar

                vals = pair_vals.get(pk)
                if vals is None:
                    continue
                self._dirty_panes.add(pid)
                if self._provider.is_catching_up:
                    continue

                active_alerts = self._db.get_pane_active_alerts(pid)
                if not active_alerts:
                    continue
                pane = self._db.get_pane(pid)
                if pane is None:
                    continue
                cfg = SpreadConfig.from_dict(pane.config)
                user = self._db.get_user(pane.user_id)
                chat_id = user.telegram_id if user else None
                entry_px, exit_px, mid_px = vals
                pair_label = f"{cfg.instrument1}/{cfg.instrument2}"

                for alert in active_alerts:
                    if alert.trigger_source == "entry":
                        check_px = entry_px
                        src_label = " (Купить)"
                    elif alert.trigger_source == "exit":
                        check_px = exit_px
                        src_label = " (Продать)"
                    else:
                        check_px = mid_px
                        src_label = ""
                    hit = check_px >= alert.price if alert.direction == "above" else check_px <= alert.price
                    if hit:
                        self._db.mark_alert_triggered(alert.id)
                        msg_text = (
                            f"🔔 <b>Алерт {pair_label}{src_label}</b>: "
                            f"спред пересёк <b>{alert.price:.4f}</b> "
                            f"(текущий: <b>{check_px:.4f}</b>)"
                        )
                        toast_text = (
                            f"Алерт {pair_label}{src_label}: спред пересёк {alert.price:.4f} (текущий: {check_px:.4f})"
                        )
                        tg_messages.append((chat_id, msg_text))
                        events_to_emit.append(
                            (
                                pane.user_id,
                                {
                                    "type": "alert_triggered",
                                    "alertId": alert.id,
                                    "paneId": pane.id,
                                    "price": alert.price,
                                    "currentPrice": check_px,
                                    "pair": pair_label,
                                    "message": toast_text,
                                },
                            )
                        )

        for chat_id, text in tg_messages:
            await self._notifier.send_message(chat_id, text)
        for user_id, payload in events_to_emit:
            await self.broadcast_user(user_id, payload)

    async def _on_bar(self, symbol: str, tf_sec: int, bar: Bar) -> None:
        key = (symbol.upper(), tf_sec)
        events_to_emit: list[tuple[str, dict[str, Any]]] = []
        tg_messages: list[tuple[int | None, str]] = []

        async with self._lock:
            series = self._bars.setdefault(key, [])
            prev_last_time = series[-1].time if series else None
            is_live_tip = (prev_last_time is None or bar.time >= prev_last_time) and not self._provider.is_catching_up
            if series and series[-1].time == bar.time:
                series[-1] = bar
            elif not series or bar.time > series[-1].time:
                series.append(bar)
                if len(series) > 15000:
                    del series[: len(series) - 15000]
            else:
                replaced = False
                for i in range(len(series) - 1, -1, -1):
                    if series[i].time == bar.time:
                        series[i] = bar
                        replaced = True
                        break
                if not replaced:
                    series.append(bar)
                    series.sort(key=lambda b: b.time)
            if self._candle_cache is not None:
                self._dirty_bars[key][bar.time] = bar

            pane_ids = list(self._stream_panes.get(key, set()))
            for pid in pane_ids:
                self._dirty_panes.add(pid)
                if not is_live_tip:
                    continue
                pane = self._db.get_pane(pid)
                if pane is None:
                    continue
                active_alerts = self._db.get_pane_active_alerts(pane.id)
                if not active_alerts:
                    continue
                cfg = SpreadConfig.from_dict(pane.config)
                if cfg.mode != "single" and self._live_bid_ask_locked(cfg) is not None:
                    continue
                last_px = self._live_alert_price_locked(cfg)
                if last_px is None:
                    continue
                user = self._db.get_user(pane.user_id)
                chat_id = user.telegram_id if user else None
                for alert in active_alerts:
                    if alert.direction == "above":
                        hit = last_px >= alert.price
                    else:
                        hit = last_px <= alert.price
                    if hit:
                        self._db.mark_alert_triggered(alert.id)
                        pair_label = cfg.instrument1 if cfg.mode == "single" else f"{cfg.instrument1}/{cfg.instrument2}"
                        if cfg.mode == "single":
                            msg_text = (
                                f"🔔 <b>Алерт {pair_label}</b>: "
                                f"цена пересекла <b>{alert.price:.4f}</b> "
                                f"(текущая: <b>{last_px:.4f}</b>)"
                            )
                            toast_text = f"Алерт {pair_label}: цена пересекла {alert.price:.4f} (текущая: {last_px:.4f})"
                        else:
                            msg_text = (
                                f"🔔 <b>Алерт {pair_label}</b>: "
                                f"спред пересёк <b>{alert.price:.4f}</b> "
                                f"(текущий: <b>{last_px:.4f}</b>)"
                            )
                            toast_text = f"Алерт {pair_label}: спред пересёк {alert.price:.4f} (текущий: {last_px:.4f})"
                        tg_messages.append((chat_id, msg_text))
                        events_to_emit.append(
                            (
                                pane.user_id,
                                {
                                    "type": "alert_triggered",
                                    "alertId": alert.id,
                                    "paneId": pane.id,
                                    "price": alert.price,
                                    "currentPrice": last_px,
                                    "pair": pair_label,
                                    "message": toast_text,
                                },
                            )
                        )

        for chat_id, text in tg_messages:
            await self._notifier.send_message(chat_id, text)
        for user_id, payload in events_to_emit:
            await self.broadcast_user(user_id, payload)

    async def _flush_loop(self) -> None:
        while not self._closed:
            await asyncio.sleep(0.75)
            if self._closed or not self._dirty_panes:
                continue

            events_to_emit: list[tuple[str, dict[str, Any]]] = []
            tg_messages: list[tuple[int | None, str]] = []

            async with self._lock:
                dirty_ids = list(self._dirty_panes)
                self._dirty_panes.clear()

                for pid in dirty_ids:
                    pane = self._db.get_pane(pid)
                    if pane is None:
                        continue
                    cfg = SpreadConfig.from_dict(pane.config)
                    has_ws = bool(self._ws_clients.get(pane.user_id))
                    is_watched = self._is_pane_watched_by_user(pane.user_id, pid)
                    if not is_watched and not cfg.has_any_mtf_alert_enabled:
                        # No UI viewer watching this tab/pane and MTF alerts disabled — recompute only on demand
                        self._snapshots.pop(pid, None)
                        continue

                    snapshot = self._recompute_pane_locked(pane)
                    if is_watched:
                        events_to_emit.append(
                            (
                                pane.user_id,
                                {
                                    "type": "pane_tick",
                                    "paneId": pane.id,
                                    "tick": extract_pane_tick(snapshot),
                                },
                            )
                        )

                    if cfg.has_any_mtf_alert_enabled:
                        closed_ts = snapshot.get("closedBarTime")
                        if closed_ts is not None:
                            closed_ts_int = int(closed_ts)
                            prev_closed_ts = self._last_mtf_closed_bar.get(pane.id)
                            if prev_closed_ts is None:
                                self._last_mtf_closed_bar[pane.id] = closed_ts_int
                            elif closed_ts_int > prev_closed_ts:
                                self._last_mtf_closed_bar[pane.id] = closed_ts_int
                                enabled_trs = [
                                    tr
                                    for tr in (snapshot.get("closedTransitions") or [])
                                    if cfg.is_mtf_level_enabled(int(tr["level"]))
                                ]
                                if enabled_trs:
                                    top_tr = max(enabled_trs, key=lambda t: int(t["level"]))
                                    lvl = int(top_tr["level"])
                                    direction = str(top_tr["direction"])
                                    closed_px = (
                                        float(snapshot["closedPrice"])
                                        if snapshot.get("closedPrice") is not None
                                        else float(snapshot.get("lastPrice") or 0.0)
                                    )
                                    pair_label = f"{cfg.instrument1}/{cfg.instrument2}"
                                    msg_text, toast_text = format_mtf_signal_messages(
                                        pair_label, direction, lvl, closed_px
                                    )
                                    user = self._db.get_user(pane.user_id)
                                    chat_id = user.telegram_id if user else None
                                    tg_messages.append((chat_id, msg_text))
                                    if has_ws:
                                        events_to_emit.append(
                                            (
                                                pane.user_id,
                                                {
                                                    "type": "mtf_signal",
                                                    "paneId": pane.id,
                                                    "pair": pair_label,
                                                    "message": toast_text,
                                                },
                                            )
                                        )

            for chat_id, text in tg_messages:
                await self._notifier.send_message(chat_id, text)
            for user_id, payload in events_to_emit:
                await self.broadcast_user(user_id, payload)
