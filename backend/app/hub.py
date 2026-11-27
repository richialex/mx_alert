from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from typing import Any

from fastapi import WebSocket
from starlette.websockets import WebSocketState

from .candle_cache import CandleCache
from .db import Database, PaneRecord
from .providers.base import Bar, MarketDataProvider
from .spread_engine import (
    SpreadConfig,
    compute_single_snapshot,
    compute_spread_snapshot,
    extract_pane_tick,
)
from .funding import FundingMonitor
from .lot_sizes import InstrumentRegistry
from .telegram_bot import TelegramNotifier

logger = logging.getLogger(__name__)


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
        self._sent_mtf_sigs: dict[str, tuple[int, set[tuple[str, int]]]] = {}
        self._ws_clients: dict[str, set[WebSocket]] = defaultdict(set)
        self._dirty_panes: set[str] = set()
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

    async def _funding_loop(self) -> None:
        while not self._closed:
            await asyncio.sleep(60.0)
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
                if updated_secids:
                    async with self._lock:
                        for p in panes:
                            cfg = SpreadConfig.from_dict(p.config)
                            s1 = self._lot_registry.resolve(cfg.instrument1).secid.upper()
                            s2 = self._lot_registry.resolve(cfg.instrument2).secid.upper() if cfg.mode != "single" else ""
                            if s1 in updated_secids or s2 in updated_secids:
                                self._dirty_panes.add(p.id)
            except asyncio.CancelledError:
                return
            except Exception as exc:
                logger.debug("Funding refresh loop error: %s", exc)

    async def _warmup_panes(self) -> None:
        await self._lot_registry.refresh_all()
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
        clients = self._ws_clients.get(user_id)
        if clients:
            clients.discard(ws)

    async def broadcast_user(self, user_id: str, message: dict[str, Any]) -> None:
        clients = list(self._ws_clients.get(user_id, set()))
        if not clients:
            return
        dead: list[WebSocket] = []
        for ws in clients:
            if ws.client_state != WebSocketState.CONNECTED:
                dead.append(ws)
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
        if cfg.mode == "single":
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
            if not self._dirty_bars:
                return
            batches = {key: list(by_ts.values()) for key, by_ts in self._dirty_bars.items() if by_ts}
            self._dirty_bars.clear()
        if batches:
            try:
                await asyncio.to_thread(self._candle_cache.upsert_bars_batch, batches, prune=False)
            except Exception as exc:
                logger.warning("Failed flushing dirty bars to cache: %s", exc)

    async def _cache_flush_loop(self) -> None:
        while not self._closed:
            await asyncio.sleep(60.0)
            if self._closed:
                break
            await self._flush_dirty_bars_to_cache()

    def _seed_mtf_sigs_from_snapshot_locked(self, pane_id: str, snapshot: dict[str, Any]) -> None:
        candles = snapshot.get("candles") or []
        if not candles:
            self._sent_mtf_sigs.pop(pane_id, None)
            return
        bar_ts = int(candles[-1]["time"])
        trs = snapshot.get("transitions") or []
        sent: set[tuple[str, int]] = set()
        for tr in trs:
            d = str(tr["direction"])
            lvl = int(tr["level"])
            for l in range(1, lvl + 1):
                sent.add((d, l))
        self._sent_mtf_sigs[pane_id] = (bar_ts, sent)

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

            for sym, tf in to_unsubscribe:
                await self._provider.unsubscribe(sym, tf)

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

            fetched: list[tuple[tuple[str, int], list[Bar], bool]] = []
            for sym, tf, is_new in to_fetch:
                bars = await self._load_stream_history(sym, tf, bars_count=bars_count)
                fetched.append(((sym, tf), bars, is_new))

            async with self._lock:
                for key, bars, _ in fetched:
                    if key in self._stream_panes and self._stream_panes[key]:
                        self._bars[key] = bars
                        self._stream_requested_bars[key] = max(self._stream_requested_bars.get(key, 0), bars_count)
                snapshot = self._recompute_pane_locked(pane)
                self._seed_mtf_sigs_from_snapshot_locked(pane.id, snapshot)

            for key, _, is_new in fetched:
                if is_new and key in self._stream_panes and self._stream_panes[key]:
                    await self._provider.subscribe(key[0], key[1], self._on_bar)

            return snapshot

    async def remove_pane(self, pane_id: str) -> None:
        async with self._sync_lock:
            to_unsubscribe: list[tuple[str, int]] = []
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
                self._snapshots.pop(pane_id, None)
                self._sent_mtf_sigs.pop(pane_id, None)
            for sym, tf in to_unsubscribe:
                await self._provider.unsubscribe(sym, tf)

    async def ensure_pane_ready(self, pane: PaneRecord) -> dict[str, Any]:
        if pane.id in self._snapshots:
            return self._snapshots[pane.id]
        return await self.sync_pane_subscriptions(pane)

    def _recompute_pane_locked(self, pane: PaneRecord) -> dict[str, Any]:
        cfg = SpreadConfig.from_dict(pane.config)
        b1 = self._bars.get((cfg.instrument1.strip().upper(), cfg.base_tf_sec), [])
        if cfg.mode == "single":
            funding = self._funding_monitor.build_pane_funding(cfg, b1[-1].close if b1 else None, None)
            snapshot = compute_single_snapshot(b1, cfg, funding=funding)
        else:
            b2 = self._bars.get((cfg.instrument2.strip().upper(), cfg.base_tf_sec), [])
            m1 = self._lot_registry.resolve(cfg.instrument1)
            m2 = self._lot_registry.resolve(cfg.instrument2)
            funding = self._funding_monitor.build_pane_funding(
                cfg,
                b1[-1].close if b1 else None,
                b2[-1].close if b2 else None,
            )
            snapshot = compute_spread_snapshot(
                b1,
                b2,
                cfg,
                lot_size1=m1.lot_size,
                lot_size2=m2.lot_size,
                value_mult1=m1.value_multiplier,
                value_mult2=m2.value_multiplier,
                market1=m1.market_type,
                market2=m2.market_type,
                funding=funding,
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

    async def get_pane_last_price(self, pane: PaneRecord) -> float | None:
        await self.ensure_pane_ready(pane)
        async with self._lock:
            px = self._display_last_price_locked(SpreadConfig.from_dict(pane.config))
            if px is not None:
                return px
            snap = self._snapshots.get(pane.id)
            raw = snap.get("lastPrice") if snap else None
            return float(raw) if raw is not None else None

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
                if len(series) > 7000:
                    del series[: len(series) - 7000]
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
            await asyncio.sleep(0.5)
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
                    if not has_ws and not cfg.has_any_mtf_alert_enabled:
                        # No UI viewer and MTF alerts disabled — recompute only on demand
                        self._snapshots.pop(pid, None)
                        continue

                    snapshot = self._recompute_pane_locked(pane)
                    if has_ws:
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

                    if cfg.has_any_mtf_alert_enabled and snapshot.get("transitions") and snapshot["candles"]:
                        enabled_trs = [
                            tr
                            for tr in snapshot["transitions"]
                            if cfg.is_mtf_level_enabled(int(tr["level"]))
                        ]
                        if enabled_trs:
                            bar_ts = int(snapshot["candles"][-1]["time"])
                            prev_entry = self._sent_mtf_sigs.get(pane.id)
                            sent_set = prev_entry[1] if (prev_entry is not None and prev_entry[0] == bar_ts) else set()
                            unsent_trs = [
                                tr
                                for tr in enabled_trs
                                if (str(tr["direction"]), int(tr["level"])) not in sent_set
                            ]
                            if unsent_trs:
                                top_tr = max(unsent_trs, key=lambda t: int(t["level"]))
                                lvl = int(top_tr["level"])
                                direction = str(top_tr["direction"])
                                last_px = float(snapshot.get("lastPrice") or 0.0)
                                for l in range(1, lvl + 1):
                                    sent_set.add((direction, l))
                                self._sent_mtf_sigs[pane.id] = (bar_ts, sent_set)
                                pair_label = f"{cfg.instrument1}/{cfg.instrument2}"
                                msg_text, toast_text = format_mtf_signal_messages(
                                    pair_label, direction, lvl, last_px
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
