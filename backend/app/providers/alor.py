from __future__ import annotations

import asyncio
import base64
import json
import logging
import time
import uuid
from typing import Any

import httpx
import websockets

from ..lot_sizes import InstrumentRegistry
from ..spread_engine import is_moex_trading_time
from .base import Bar, BarCallback, MarketDataProvider, Quote, QuoteCallback

logger = logging.getLogger(__name__)


def _format_alor_tf(tf_sec: int) -> str:
    if tf_sec >= 86400:
        return "D"
    return str(tf_sec)


def _decode_jwt_exp(jwt: str) -> float | None:
    try:
        parts = jwt.split(".")
        if len(parts) < 2:
            return None
        payload_b64 = parts[1] + "=" * (-len(parts[1]) % 4)
        claims = json.loads(base64.urlsafe_b64decode(payload_b64))
        exp = claims.get("exp")
        return float(exp) if exp else None
    except Exception:
        return None


class AlorProvider(MarketDataProvider):
    """Alor OpenAPI REST + WebSocket provider (https://alor.dev/docs/)."""

    name = "alor"
    OAUTH_URL = "https://oauth.alor.ru/refresh"
    REST_URL = "https://api.alor.ru/md/v2/history"
    WS_URL = "wss://api.alor.ru/ws"

    def __init__(
        self,
        refresh_token: str,
        exchange: str = "MOEX",
        board: str = "TQBR",
        registry: InstrumentRegistry | None = None,
    ) -> None:
        self._refresh_token = refresh_token.strip()
        self._exchange = exchange.strip().upper() or "MOEX"
        self._default_board = board.strip().upper() or "TQBR"
        self._registry = registry or InstrumentRegistry(enable_network=False, default_board=self._default_board)
        self._jwt: str = ""
        self._jwt_expires_at: float = 0.0
        self._token_lock = asyncio.Lock()
        self._rest_sem = asyncio.Semaphore(4)
        self._rate_lock = asyncio.Lock()
        self._last_rest_at: float = 0.0
        self._http = httpx.AsyncClient(timeout=15.0)

        self._subs: dict[tuple[str, int], dict[str, Any]] = {}
        self._guid_to_key: dict[str, tuple[str, int]] = {}
        self._quote_subs: dict[str, dict[str, Any]] = {}
        self._quote_guid_to_sym: dict[str, str] = {}
        self._ws: Any = None
        self._ws_connected: bool = False
        self._ws_task: asyncio.Task[None] | None = None
        self._closed = False
        self._has_connected_once: bool = False
        self._reconnect_grace_until: float = 0.0

    @property
    def is_connected(self) -> bool:
        return self._ws_connected or (not self._subs and not self._quote_subs)

    @property
    def is_catching_up(self) -> bool:
        return time.monotonic() < self._reconnect_grace_until

    async def _ensure_jwt(self, force: bool = False) -> str:
        async with self._token_lock:
            now = time.time()
            if not force and self._jwt and now < self._jwt_expires_at - 90:
                return self._jwt
            resp = await self._http.post(
                self.OAUTH_URL,
                params={"token": self._refresh_token},
            )
            resp.raise_for_status()
            data = resp.json()
            token = data.get("AccessToken", "")
            if not token:
                raise RuntimeError("Alor OAuth did not return AccessToken")
            self._jwt = token
            exp = _decode_jwt_exp(token)
            self._jwt_expires_at = exp if exp else (now + 18 * 60)
            return self._jwt

    async def _rest_throttle(self) -> None:
        async with self._rate_lock:
            now = time.monotonic()
            wait = 0.08 - (now - self._last_rest_at)
            if wait > 0:
                await asyncio.sleep(wait)
            self._last_rest_at = time.monotonic()

    async def _fetch_history_chunk(
        self,
        symbol: str,
        code: str,
        board: str,
        tf_sec: int,
        chunk_from: int,
        chunk_to: int,
    ) -> tuple[list[Bar], int | None]:
        params = {
            "symbol": code,
            "exchange": self._exchange,
            "instrumentGroup": board,
            "tf": _format_alor_tf(tf_sec),
            "from": chunk_from,
            "to": chunk_to,
            "format": "Simple",
        }

        payload: Any = {}
        force_refresh = False
        async with self._rest_sem:
            for attempt in range(3):
                jwt = await self._ensure_jwt(force=force_refresh)
                force_refresh = False
                await self._rest_throttle()
                try:
                    resp = await self._http.get(
                        self.REST_URL,
                        params=params,
                        headers={"Authorization": f"Bearer {jwt}"},
                    )
                    if resp.status_code == 401 and attempt < 2:
                        force_refresh = True
                        continue
                    if resp.status_code in (429, 500, 502, 503, 504) and attempt < 2:
                        await asyncio.sleep(0.5 * (2**attempt))
                        continue
                    resp.raise_for_status()
                    payload = resp.json()
                    break
                except httpx.TransportError as exc:
                    if attempt == 2:
                        raise
                    logger.warning("Alor REST transport retry (%s): %s", symbol, exc)
                    await asyncio.sleep(0.5 * (2**attempt))

        raw_bars = payload.get("history", []) if isinstance(payload, dict) else []
        prev_val = payload.get("prev") if isinstance(payload, dict) else None
        prev_ts = int(prev_val) if prev_val else None

        bars: list[Bar] = []
        for item in raw_bars:
            ts = int(item.get("time", 0))
            if ts <= 0:
                continue
            if tf_sec <= 3600 and not is_moex_trading_time(ts):
                continue
            bars.append(
                Bar(
                    time=ts,
                    open=float(item["open"]),
                    high=float(item["high"]),
                    low=float(item["low"]),
                    close=float(item["close"]),
                    volume=float(item.get("volume", 0.0)),
                )
            )
        return bars, prev_ts

    async def get_history(
        self,
        symbol: str,
        tf_sec: int,
        bars_count: int = 1200,
        from_ts: int | None = None,
        to_ts: int | None = None,
    ) -> list[Bar]:
        meta = self._registry.resolve(symbol)
        code, board = meta.alor_code, meta.board
        end_ts = int(to_ts) if to_ts is not None else (int(time.time()) + 60)

        if tf_sec >= 86400:
            lookback = max(bars_count * 86400 * 2, 730 * 86400)
        elif tf_sec >= 14400:
            lookback = max(bars_count * tf_sec * 4, 240 * 86400)
        elif tf_sec >= 3600:
            lookback = max(bars_count * tf_sec * 4, 90 * 86400)
        elif tf_sec >= 300:
            lookback = max(bars_count * tf_sec * 4, 30 * 86400)
        else:
            lookback = max(bars_count * tf_sec * 4, 16 * 86400)

        bars_by_time: dict[int, Bar] = {}

        if from_ts is not None:
            chunk_bars, prev_ts = await self._fetch_history_chunk(
                symbol, code, board, tf_sec, from_ts, end_ts
            )
            for b in chunk_bars:
                bars_by_time[b.time] = b
            if prev_ts and prev_ts > from_ts and prev_ts < end_ts:
                extra_bars, _ = await self._fetch_history_chunk(
                    symbol, code, board, tf_sec, from_ts, prev_ts + 1
                )
                for b in extra_bars:
                    bars_by_time[b.time] = b
        else:
            current_to = end_ts
            current_from = end_ts - lookback
            for _ in range(4):
                chunk_bars, prev_ts = await self._fetch_history_chunk(
                    symbol, code, board, tf_sec, current_from, current_to
                )
                for b in chunk_bars:
                    bars_by_time[b.time] = b
                if len(bars_by_time) >= bars_count or not prev_ts or prev_ts >= current_from:
                    break
                current_to = prev_ts + 1
                current_from = current_to - lookback

        ordered = [bars_by_time[t] for t in sorted(bars_by_time)]
        if to_ts is not None:
            ordered = [b for b in ordered if b.time < to_ts]
        if len(ordered) > bars_count:
            ordered = ordered[-bars_count:]
        return ordered

    def _ensure_ws_loop(self) -> None:
        if self._ws_task is None or self._ws_task.done():
            self._ws_task = asyncio.create_task(self._ws_loop())

    async def _send_subscribe_frame(self, key: tuple[str, int], guid: str, *, skip_history: bool = True) -> None:
        if self._ws is None:
            return
        symbol, tf_sec = key
        meta = self._registry.resolve(symbol)
        code, board = meta.alor_code, meta.board
        jwt = await self._ensure_jwt()
        from_ts = int(time.time()) - (tf_sec * 5 if skip_history else max(tf_sec * 5, 300))
        frame = {
            "opcode": "BarsGetAndSubscribe",
            "exchange": self._exchange,
            "code": code,
            "instrumentGroup": board,
            "tf": _format_alor_tf(tf_sec),
            "from": from_ts,
            "skipHistory": skip_history,
            "format": "Simple",
            "guid": guid,
            "token": jwt,
        }
        await self._ws.send(json.dumps(frame))

    async def _send_quote_subscribe_frame(self, symbol: str, guid: str) -> None:
        if self._ws is None:
            return
        meta = self._registry.resolve(symbol)
        code, board = meta.alor_code, meta.board
        jwt = await self._ensure_jwt()
        frame = {
            "opcode": "QuotesSubscribe",
            "exchange": self._exchange,
            "code": code,
            "instrumentGroup": board,
            "format": "Simple",
            "guid": guid,
            "token": jwt,
        }
        await self._ws.send(json.dumps(frame))

    async def _ws_loop(self) -> None:
        backoff = 1.0
        while not self._closed and (self._subs or self._quote_subs):
            try:
                async with websockets.connect(
                    self.WS_URL,
                    ping_interval=30,
                    ping_timeout=45,
                    close_timeout=5,
                    max_size=None,
                ) as ws:
                    self._ws = ws
                    self._ws_connected = True
                    backoff = 1.0
                    is_reconnect = self._has_connected_once
                    self._has_connected_once = True
                    if is_reconnect:
                        self._reconnect_grace_until = time.monotonic() + 2.0
                    logger.info(
                        "Connected to Alor WebSocket (%d bar streams, %d quote streams, reconnect=%s)",
                        len(self._subs),
                        len(self._quote_subs),
                        is_reconnect,
                    )
                    for key, entry in list(self._subs.items()):
                        await self._send_subscribe_frame(key, entry["guid"], skip_history=not is_reconnect)
                    for sym, entry in list(self._quote_subs.items()):
                        await self._send_quote_subscribe_frame(sym, entry["guid"])

                    async for raw in ws:
                        if self._closed:
                            break
                        msg = json.loads(raw)
                        http_code = msg.get("httpCode")
                        if isinstance(http_code, int) and http_code >= 400:
                            logger.warning(
                                "Alor WS error frame (%s): %s",
                                http_code,
                                msg.get("message", ""),
                            )
                            if http_code == 401:
                                await self._ensure_jwt(force=True)
                                break
                            continue

                        guid = msg.get("guid")
                        data = msg.get("data")
                        if not guid or not isinstance(data, dict):
                            continue
                        q_sym = self._quote_guid_to_sym.get(guid)
                        if q_sym and q_sym in self._quote_subs:
                            bid_raw = data.get("bid")
                            ask_raw = data.get("ask")
                            if isinstance(bid_raw, (int, float)) and isinstance(ask_raw, (int, float)):
                                bid = float(bid_raw)
                                ask = float(ask_raw)
                                now_ts = time.time()
                                if bid > 0 and ask > 0 and bid <= ask and is_moex_trading_time(now_ts):
                                    q_cb: QuoteCallback = self._quote_subs[q_sym]["callback"]
                                    await q_cb(Quote(symbol=q_sym, bid=bid, ask=ask, ts=now_ts))
                            continue
                        key = self._guid_to_key.get(guid)
                        if not key or key not in self._subs:
                            continue
                        ts = int(data.get("time", 0))
                        if ts <= 0:
                            continue
                        if key[1] <= 3600 and not is_moex_trading_time(ts):
                            continue
                        bar = Bar(
                            time=ts,
                            open=float(data["open"]),
                            high=float(data["high"]),
                            low=float(data["low"]),
                            close=float(data["close"]),
                            volume=float(data.get("volume", 0.0)),
                        )
                        cb: BarCallback = self._subs[key]["callback"]
                        await cb(key[0], key[1], bar)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.warning("Alor WS error: %s (reconnecting in %.1fs)", exc, backoff)
            finally:
                self._ws = None
                self._ws_connected = False
            if not self._closed and (self._subs or self._quote_subs):
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 30.0)

    async def subscribe(self, symbol: str, tf_sec: int, callback: BarCallback) -> None:
        key = (symbol.upper(), tf_sec)
        if key in self._subs:
            self._subs[key]["callback"] = callback
            return
        guid = str(uuid.uuid4())
        self._subs[key] = {"guid": guid, "callback": callback}
        self._guid_to_key[guid] = key
        self._ensure_ws_loop()
        if self._ws is not None:
            try:
                await self._send_subscribe_frame(key, guid)
            except Exception as exc:
                logger.warning("Failed immediate Alor subscribe for %s: %s", key, exc)

    async def unsubscribe(self, symbol: str, tf_sec: int) -> None:
        key = (symbol.upper(), tf_sec)
        entry = self._subs.pop(key, None)
        if not entry:
            return
        guid = entry["guid"]
        self._guid_to_key.pop(guid, None)
        if self._ws is not None:
            try:
                jwt = await self._ensure_jwt()
                await self._ws.send(json.dumps({"opcode": "unsubscribe", "guid": guid, "token": jwt}))
            except Exception:
                pass

    async def subscribe_quotes(self, symbol: str, callback: QuoteCallback) -> None:
        sym = symbol.strip().upper()
        if sym in self._quote_subs:
            self._quote_subs[sym]["callback"] = callback
            return
        guid = str(uuid.uuid4())
        self._quote_subs[sym] = {"guid": guid, "callback": callback}
        self._quote_guid_to_sym[guid] = sym
        self._ensure_ws_loop()
        if self._ws is not None:
            try:
                await self._send_quote_subscribe_frame(sym, guid)
            except Exception as exc:
                logger.warning("Failed immediate Alor quote subscribe for %s: %s", sym, exc)

    async def unsubscribe_quotes(self, symbol: str) -> None:
        sym = symbol.strip().upper()
        entry = self._quote_subs.pop(sym, None)
        if not entry:
            return
        guid = entry["guid"]
        self._quote_guid_to_sym.pop(guid, None)
        if self._ws is not None:
            try:
                jwt = await self._ensure_jwt()
                await self._ws.send(json.dumps({"opcode": "unsubscribe", "guid": guid, "token": jwt}))
            except Exception:
                pass

    async def close(self) -> None:
        self._closed = True
        self._ws_connected = False
        if self._ws_task is not None:
            self._ws_task.cancel()
            try:
                await self._ws_task
            except asyncio.CancelledError:
                pass
        await self._http.aclose()
