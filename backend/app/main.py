from __future__ import annotations

import hashlib
import hmac
import json
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Query, Request, Response, WebSocket, WebSocketDisconnect, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .auth import (
    SESSION_COOKIE_NAME,
    create_session_token,
    get_current_user_id,
    verify_session_token,
    verify_telegram_login,
)
from .candle_cache import CandleCache
from .config import ROOT_DIR, Settings, get_settings
from .db import AlertRecord, Database, DrawingRecord, PaneRecord, TabRecord, UserRecord, default_pane_config
from .hub import SpreadHub
from .lot_sizes import InstrumentRegistry
from .providers.alor import AlorProvider
from .providers.base import MarketDataProvider
from .providers.moex_iss import MoexIssProvider
from .spread_engine import SpreadConfig
from .telegram_bot import TelegramNotifier

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger(__name__)


def build_provider(
    settings: Settings,
    registry: InstrumentRegistry | None = None,
) -> MarketDataProvider:
    kind = settings.resolved_provider
    if kind == "alor" and settings.alor_refresh_token.strip():
        logger.info("Using AlorProvider (exchange=%s, board=%s)", settings.alor_exchange, settings.alor_board)
        return AlorProvider(
            refresh_token=settings.alor_refresh_token,
            exchange=settings.alor_exchange,
            board=settings.alor_board,
            registry=registry,
        )
    if kind == "mock":
        logger.info("Using MoexIssProvider in mock mode")
        return MoexIssProvider(simulate_live=settings.simulate_live_ticks, force_mock=True, registry=registry)
    logger.info("Using MoexIssProvider (simulate_live=%s)", settings.simulate_live_ticks)
    return MoexIssProvider(simulate_live=settings.simulate_live_ticks, force_mock=False, registry=registry)


class DevLoginRequest(BaseModel):
    username: str = "trader"
    telegram_id: int | None = None


class PasswordLoginRequest(BaseModel):
    username: str
    password: str


class UpdateTelegramIdRequest(BaseModel):
    telegram_id: int


class LayoutUpdateRequest(BaseModel):
    layout: str = Field(
        pattern="^(1x1|2x1|1x2|3x1|1x3|3-left|3-top|2x2|4x1|1x4|4-left|5-3top2bot|3x2|2x3)$"
    )
    tab_id: str | None = None


class CreateTabRequest(BaseModel):
    name: str | None = None
    layout: str = Field(
        default="1x1",
        pattern="^(1x1|2x1|1x2|3x1|1x3|3-left|3-top|2x2|4x1|1x4|4-left|5-3top2bot|3x2|2x3)$",
    )


class UpdateTabRequest(BaseModel):
    name: str | None = None
    layout: str | None = Field(
        default=None,
        pattern="^(1x1|2x1|1x2|3x1|1x3|3-left|3-top|2x2|4x1|1x4|4-left|5-3top2bot|3x2|2x3)$",
    )


class AlertStyle(BaseModel):
    color: str | None = None
    lineWidth: Literal[1, 2, 3, 4] | None = None
    lineStyle: Literal["solid", "dashed", "dotted"] | None = None


class CreateAlertRequest(BaseModel):
    price: float
    style: AlertStyle | None = None
    trigger_source: Literal["mid", "entry", "exit"] | None = None


class UpdateAlertRequest(BaseModel):
    price: float | None = None
    style: AlertStyle | None = None
    trigger_source: Literal["mid", "entry", "exit"] | None = None


class CreateDrawingRequest(BaseModel):
    kind: Literal["hline", "ray", "trendline", "rect", "price_range", "text", "marker_up", "marker_down"]
    data: dict[str, Any]


class UpdateDrawingRequest(BaseModel):
    data: dict[str, Any]


class CreatePaneRequest(BaseModel):
    mode: Literal["single", "spread"] = "spread"
    instrument1: str = "TATN"
    instrument2: str = "TATNP"
    multiplier: float = 100.0
    spread_type: Literal["Divide", "Subtract"] = "Divide"
    base_tf_sec: int = 60
    slot_index: int | None = Field(default=None, ge=0, le=5)
    tab_id: str | None = None


class ReorderPaneRequest(BaseModel):
    pane_id: str
    target_slot: int = Field(ge=0, le=5)


def _serialize_user(u: UserRecord) -> dict[str, Any]:
    return {
        "id": u.id,
        "username": u.username,
        "firstName": u.first_name,
        "telegramId": u.telegram_id,
        "layout": u.layout,
    }


def _serialize_tab(t: TabRecord) -> dict[str, Any]:
    return {
        "id": t.id,
        "tabIndex": t.tab_index,
        "name": t.name,
        "layout": t.layout,
    }


def _serialize_pane(p: PaneRecord) -> dict[str, Any]:
    return {
        "id": p.id,
        "tabId": p.tab_id,
        "slotIndex": p.slot_index,
        "config": p.config,
    }


def _serialize_alert(a: AlertRecord) -> dict[str, Any]:
    return {
        "id": a.id,
        "paneId": a.pane_id,
        "price": a.price,
        "direction": a.direction,
        "active": a.active,
        "createdAt": a.created_at,
        "style": a.style,
        "triggerSource": a.trigger_source,
    }


def _serialize_drawing(d: DrawingRecord) -> dict[str, Any]:
    return {
        "id": d.id,
        "paneId": d.pane_id,
        "kind": d.kind,
        "data": d.data,
        "createdAt": d.created_at,
    }


def _get_build_version(dist_dir: Path) -> str:
    index_html = dist_dir / "index.html"
    if not index_html.exists():
        return "dev"
    try:
        return hashlib.sha256(index_html.read_bytes()).hexdigest()[:12]
    except OSError:
        return "dev"


def create_app(
    settings_override: Settings | None = None,
    provider_override: MarketDataProvider | None = None,
) -> FastAPI:
    settings = settings_override or get_settings()
    dist_dir = ROOT_DIR / "frontend" / "dist"

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db = Database(settings.resolved_db_path)
        candle_cache = CandleCache(settings.resolved_db_path.parent / "candles_cache.db")
        enable_net = (
            settings.resolved_provider != "mock"
            and getattr(provider_override, "name", "") != "mock"
        )
        lot_registry = InstrumentRegistry(enable_network=enable_net, default_board=settings.alor_board)
        provider = provider_override or build_provider(settings, registry=lot_registry)
        notifier = TelegramNotifier(settings.telegram_bot_token)
        hub = SpreadHub(
            db=db,
            provider=provider,
            notifier=notifier,
            candle_cache=candle_cache,
            lot_registry=lot_registry,
        )
        app.state.settings = settings
        app.state.db = db
        app.state.candle_cache = candle_cache
        app.state.lot_registry = lot_registry
        app.state.hub = hub
        app.state.notifier = notifier
        await hub.startup()
        try:
            yield
        finally:
            await hub.shutdown()
            candle_cache.close()
            db.close()

    app = FastAPI(
        title="Spread MTF Terminal",
        lifespan=lifespan,
        docs_url="/docs" if settings.allow_dev_auth else None,
        redoc_url="/redoc" if settings.allow_dev_auth else None,
        openapi_url="/openapi.json" if settings.allow_dev_auth else None,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    def _is_https_request(request: Request) -> bool:
        forwarded_proto = request.headers.get("x-forwarded-proto", "")
        if forwarded_proto:
            return forwarded_proto.split(",")[0].strip().lower() == "https"
        return request.url.scheme == "https"

    def _set_session_cookie(request: Request, response: Response, user_id: str) -> None:
        token = create_session_token(user_id, settings.session_secret)
        response.set_cookie(
            key=SESSION_COOKIE_NAME,
            value=token,
            httponly=True,
            samesite="lax",
            secure=_is_https_request(request),
            max_age=30 * 24 * 3600,
        )

    @app.get("/api/health")
    async def health(request: Request) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "ok": True,
            "telegramBotUsername": settings.telegram_bot_username.strip(),
            "passwordAuthEnabled": bool(settings.static_users_map),
            "devAuthBypass": settings.allow_dev_auth,
            "buildVersion": _get_build_version(dist_dir),
        }
        token = request.cookies.get(SESSION_COOKIE_NAME)
        user_id = verify_session_token(token, settings.session_secret)
        if user_id and request.app.state.db.get_user(user_id):
            hub: SpreadHub = request.app.state.hub
            notifier: TelegramNotifier = request.app.state.notifier
            payload["provider"] = hub.provider_name
            payload["providerConnected"] = hub.provider_connected
            payload["telegramBotConfigured"] = notifier.is_configured
        return payload

    @app.post("/api/auth/login")
    async def auth_password(payload: PasswordLoginRequest, request: Request, response: Response) -> dict[str, Any]:
        users_map = settings.static_users_map
        if not users_map:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Password login disabled")
        key = payload.username.strip().lower()
        entry = users_map.get(key)
        if not entry or not hmac.compare_digest(entry[0], payload.password):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Неверный логин или пароль")
        db: Database = request.app.state.db
        user = db.upsert_static_user(payload.username.strip(), entry[1])
        _set_session_cookie(request, response, user.id)
        return {"user": _serialize_user(user)}

    @app.post("/api/auth/telegram")
    async def auth_telegram(request: Request, response: Response) -> dict[str, Any]:
        data = await request.json()
        if not verify_telegram_login(data, settings.telegram_bot_token):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid Telegram auth signature")

        tg_id = int(data["id"])
        allowed = settings.allowed_tg_id_set
        if allowed and tg_id not in allowed:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Telegram user is not in allowlist")

        username = str(data.get("username") or data.get("first_name") or f"user_{tg_id}")
        first_name = str(data.get("first_name") or username)
        db: Database = request.app.state.db
        user = db.upsert_telegram_user(tg_id, username, first_name)
        _set_session_cookie(request, response, user.id)
        return {"user": _serialize_user(user)}

    @app.post("/api/auth/dev")
    async def auth_dev(payload: DevLoginRequest, request: Request, response: Response) -> dict[str, Any]:
        if not settings.allow_dev_auth:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Dev login disabled")
        if payload.telegram_id is not None and settings.allowed_tg_id_set:
            if payload.telegram_id not in settings.allowed_tg_id_set:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Telegram user is not in allowlist")
        db: Database = request.app.state.db
        user = db.upsert_dev_user(payload.username, payload.telegram_id)
        _set_session_cookie(request, response, user.id)
        return {"user": _serialize_user(user)}

    @app.post("/api/auth/logout")
    async def auth_logout(request: Request, response: Response) -> dict[str, bool]:
        response.delete_cookie(
            SESSION_COOKIE_NAME,
            httponly=True,
            samesite="lax",
            secure=_is_https_request(request),
        )
        return {"ok": True}

    @app.get("/api/auth/me")
    async def auth_me(request: Request) -> dict[str, Any]:
        user_id = get_current_user_id(request, settings)
        db: Database = request.app.state.db
        user = db.get_user(user_id)
        if not user:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")
        return {"user": _serialize_user(user)}

    @app.put("/api/auth/telegram-id")
    async def update_telegram_id(payload: UpdateTelegramIdRequest, request: Request) -> dict[str, Any]:
        user_id = get_current_user_id(request, settings)
        allowed = settings.allowed_tg_id_set
        if allowed and payload.telegram_id not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Telegram ID не входит в ALLOWED_TELEGRAM_IDS",
            )
        db: Database = request.app.state.db
        try:
            user = db.update_user_telegram_id(user_id, payload.telegram_id)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
        if not user:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
        return {"user": _serialize_user(user)}

    @app.post("/api/auth/test-telegram")
    async def test_telegram(request: Request) -> dict[str, Any]:
        user_id = get_current_user_id(request, settings)
        db: Database = request.app.state.db
        notifier: TelegramNotifier = request.app.state.notifier
        user = db.get_user(user_id)
        if not user:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
        ok, detail = await notifier.send_message_detailed(
            user.telegram_id,
            f"✅ <b>Spread MTF</b>: тестовое уведомление для <b>@{user.username}</b> доставлено!",
        )
        return {"ok": ok, "detail": detail}

    @app.get("/api/instruments")
    async def list_instruments(
        request: Request,
        q: str = "",
        market: Literal["all", "stock", "futures"] = "all",
        limit: int = 40,
    ) -> dict[str, Any]:
        get_current_user_id(request, settings)
        reg: InstrumentRegistry = request.app.state.lot_registry
        await reg.refresh_all()
        capped = max(1, min(100, limit))
        return {"items": reg.search(q, market=market, limit=capped)}

    @app.get("/api/workspace")
    async def get_workspace(request: Request) -> dict[str, Any]:
        user_id = get_current_user_id(request, settings)
        db: Database = request.app.state.db
        user = db.get_user(user_id)
        if not user:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")
        tabs = db.get_user_tabs(user_id)
        panes = db.get_user_panes(user_id)
        alerts = db.get_user_active_alerts(user_id)
        drawings = db.get_user_drawings(user_id)
        return {
            "user": _serialize_user(user),
            "tabs": [_serialize_tab(t) for t in tabs],
            "panes": [_serialize_pane(p) for p in panes],
            "alerts": [_serialize_alert(a) for a in alerts],
            "drawings": [_serialize_drawing(d) for d in drawings],
        }

    @app.put("/api/workspace/layout")
    async def update_layout(payload: LayoutUpdateRequest, request: Request) -> dict[str, str]:
        user_id = get_current_user_id(request, settings)
        db: Database = request.app.state.db
        db.update_user_layout(user_id, payload.layout, tab_id=payload.tab_id)
        return {"layout": payload.layout}

    @app.post("/api/tabs")
    async def create_tab(payload: CreateTabRequest, request: Request) -> dict[str, Any]:
        user_id = get_current_user_id(request, settings)
        db: Database = request.app.state.db
        try:
            tab = db.create_tab(user_id, name=payload.name, layout=payload.layout)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
        return {"tab": _serialize_tab(tab)}

    @app.put("/api/tabs/{tab_id}")
    async def update_tab(tab_id: str, payload: UpdateTabRequest, request: Request) -> dict[str, Any]:
        user_id = get_current_user_id(request, settings)
        db: Database = request.app.state.db
        tab = db.update_tab(tab_id, user_id, name=payload.name, layout=payload.layout)
        if not tab:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tab not found")
        return {"tab": _serialize_tab(tab)}

    @app.delete("/api/tabs/{tab_id}")
    async def delete_tab(tab_id: str, request: Request) -> dict[str, Any]:
        user_id = get_current_user_id(request, settings)
        db: Database = request.app.state.db
        hub: SpreadHub = request.app.state.hub
        try:
            ok, deleted_pane_ids = db.delete_tab(tab_id, user_id)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
        if not ok:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tab not found")
        for pid in deleted_pane_ids:
            await hub.remove_pane(pid)
        return {
            "ok": True,
            "tabs": [_serialize_tab(t) for t in db.get_user_tabs(user_id)],
            "panes": [_serialize_pane(p) for p in db.get_user_panes(user_id)],
        }

    @app.get("/api/panes/{pane_id}/snapshot")
    async def get_pane_snapshot(pane_id: str, request: Request) -> dict[str, Any]:
        user_id = get_current_user_id(request, settings)
        db: Database = request.app.state.db
        hub: SpreadHub = request.app.state.hub
        pane = db.get_pane(pane_id)
        if not pane or pane.user_id != user_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pane not found")
        snapshot = await hub.ensure_pane_ready(pane)
        return {"pane": _serialize_pane(pane), "snapshot": snapshot}

    @app.get("/api/panes/{pane_id}/history-more")
    async def get_pane_history_more(
        pane_id: str,
        request: Request,
        before: int = Query(..., gt=0),
    ) -> dict[str, Any]:
        user_id = get_current_user_id(request, settings)
        db: Database = request.app.state.db
        hub: SpreadHub = request.app.state.hub
        pane = db.get_pane(pane_id)
        if not pane or pane.user_id != user_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pane not found")
        snapshot, has_more = await hub.load_more_history(pane, before)
        return {"snapshot": snapshot, "hasMore": has_more}

    @app.post("/api/panes")
    async def create_pane(payload: CreatePaneRequest, request: Request) -> dict[str, Any]:
        user_id = get_current_user_id(request, settings)
        db: Database = request.app.state.db
        hub: SpreadHub = request.app.state.hub
        cfg_dict = default_pane_config(
            instrument1=payload.instrument1.strip().upper() or "TATN",
            instrument2=payload.instrument2.strip().upper() or "TATNP",
            multiplier=payload.multiplier,
            spread_type=payload.spread_type,
            mode=payload.mode,
        )
        cfg_dict["base_tf_sec"] = payload.base_tf_sec
        cfg = SpreadConfig.from_dict(cfg_dict)
        try:
            pane = db.create_pane(user_id, cfg.to_dict(), slot_index=payload.slot_index, tab_id=payload.tab_id)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
        snapshot = await hub.sync_pane_subscriptions(pane)
        return {"pane": _serialize_pane(pane), "snapshot": snapshot}

    @app.delete("/api/panes/{pane_id}")
    async def delete_pane(pane_id: str, request: Request) -> dict[str, Any]:
        user_id = get_current_user_id(request, settings)
        db: Database = request.app.state.db
        hub: SpreadHub = request.app.state.hub
        pane = db.get_pane(pane_id)
        if not pane or pane.user_id != user_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pane not found")
        ok = db.delete_pane(pane_id, user_id)
        if ok:
            await hub.remove_pane(pane_id)
        remaining = db.get_user_panes(user_id)
        return {"ok": ok, "panes": [_serialize_pane(p) for p in remaining]}

    @app.put("/api/panes/reorder")
    async def reorder_pane(payload: ReorderPaneRequest, request: Request) -> dict[str, Any]:
        user_id = get_current_user_id(request, settings)
        db: Database = request.app.state.db
        try:
            panes = db.move_or_swap_pane_slot(user_id, payload.pane_id, payload.target_slot)
        except KeyError:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pane not found")
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
        return {"panes": [_serialize_pane(p) for p in panes]}

    @app.put("/api/panes/{pane_id}")
    async def update_pane(pane_id: str, request: Request) -> dict[str, Any]:
        user_id = get_current_user_id(request, settings)
        db: Database = request.app.state.db
        hub: SpreadHub = request.app.state.hub
        pane = db.get_pane(pane_id)
        if not pane or pane.user_id != user_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pane not found")
        prev_cfg = SpreadConfig.from_dict(pane.config)
        raw_cfg = await request.json()
        merged = {**pane.config, **(raw_cfg.get("config", raw_cfg))}
        cfg = SpreadConfig.from_dict(merged)
        scale_changed = (
            cfg.mode != prev_cfg.mode
            or cfg.instrument1.strip().upper() != prev_cfg.instrument1.strip().upper()
            or (
                cfg.mode == "spread"
                and (
                    cfg.instrument2.strip().upper() != prev_cfg.instrument2.strip().upper()
                    or cfg.spread_type != prev_cfg.spread_type
                    or cfg.multiplier != prev_cfg.multiplier
                )
            )
        )
        updated = db.update_pane_config(pane_id, cfg.to_dict())
        assert updated is not None
        snapshot = await hub.sync_pane_subscriptions(updated)
        removed_alert_ids: list[str] = []
        if scale_changed:
            removed_alert_ids = db.clear_pane_alerts(pane_id, user_id)
            for aid in removed_alert_ids:
                await hub.broadcast_user(user_id, {"type": "alert_deleted", "alertId": aid, "paneId": pane_id})
        return {"pane": _serialize_pane(updated), "snapshot": snapshot, "alertsCleared": bool(removed_alert_ids)}

    @app.post("/api/panes/{pane_id}/alerts")
    async def create_alert(pane_id: str, payload: CreateAlertRequest, request: Request) -> dict[str, Any]:
        user_id = get_current_user_id(request, settings)
        db: Database = request.app.state.db
        hub: SpreadHub = request.app.state.hub
        pane = db.get_pane(pane_id)
        if not pane or pane.user_id != user_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pane not found")

        trigger_source = payload.trigger_source or "mid"
        last_price = await hub.get_pane_last_price(pane, trigger_source=trigger_source)
        direction = "above" if (last_price is None or payload.price >= float(last_price)) else "below"
        style_dict = payload.style.model_dump(exclude_none=True) if payload.style else None
        alert = db.create_alert(
            user_id=user_id,
            pane_id=pane_id,
            price=payload.price,
            direction=direction,
            style=style_dict,
            trigger_source=trigger_source,
        )
        serialized = _serialize_alert(alert)
        await hub.broadcast_user(user_id, {"type": "alert_created", "alert": serialized})
        return {"alert": serialized}

    @app.put("/api/alerts/{alert_id}")
    async def update_alert(alert_id: str, payload: UpdateAlertRequest, request: Request) -> dict[str, Any]:
        user_id = get_current_user_id(request, settings)
        db: Database = request.app.state.db
        hub: SpreadHub = request.app.state.hub
        alert = db.get_alert(alert_id)
        if not alert or alert.user_id != user_id or not alert.active:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alert not found")
        pane = db.get_pane(alert.pane_id)
        if not pane:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pane not found")
        next_source = payload.trigger_source or alert.trigger_source
        last_price = await hub.get_pane_last_price(pane, trigger_source=next_source)
        next_price = payload.price if payload.price is not None else alert.price
        next_style = payload.style.model_dump(exclude_none=True) if payload.style is not None else None
        direction = "above" if (last_price is None or next_price >= float(last_price)) else "below"
        updated = db.update_alert(alert_id, user_id, next_price, direction, style=next_style, trigger_source=next_source)
        if not updated:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alert not found")
        serialized = _serialize_alert(updated)
        await hub.broadcast_user(user_id, {"type": "alert_updated", "alert": serialized})
        return {"alert": serialized}

    @app.delete("/api/alerts/{alert_id}")
    async def delete_alert(alert_id: str, request: Request) -> dict[str, bool]:
        user_id = get_current_user_id(request, settings)
        db: Database = request.app.state.db
        hub: SpreadHub = request.app.state.hub
        alert = db.get_alert(alert_id)
        if not alert or alert.user_id != user_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alert not found")
        ok = db.delete_alert(alert_id, user_id)
        if ok:
            await hub.broadcast_user(user_id, {"type": "alert_deleted", "alertId": alert_id, "paneId": alert.pane_id})
        return {"ok": ok}

    @app.post("/api/panes/{pane_id}/drawings")
    async def create_drawing(pane_id: str, payload: CreateDrawingRequest, request: Request) -> dict[str, Any]:
        user_id = get_current_user_id(request, settings)
        db: Database = request.app.state.db
        pane = db.get_pane(pane_id)
        if not pane or pane.user_id != user_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pane not found")
        drawing = db.create_drawing(user_id=user_id, pane_id=pane_id, kind=payload.kind, data=payload.data)
        return {"drawing": _serialize_drawing(drawing)}

    @app.put("/api/drawings/{drawing_id}")
    async def update_drawing(drawing_id: str, payload: UpdateDrawingRequest, request: Request) -> dict[str, Any]:
        user_id = get_current_user_id(request, settings)
        db: Database = request.app.state.db
        drawing = db.get_drawing(drawing_id)
        if not drawing or drawing.user_id != user_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Drawing not found")
        updated = db.update_drawing(drawing_id, user_id, payload.data)
        if not updated:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Drawing not found")
        return {"drawing": _serialize_drawing(updated)}

    @app.delete("/api/drawings/{drawing_id}")
    async def delete_drawing(drawing_id: str, request: Request) -> dict[str, bool]:
        user_id = get_current_user_id(request, settings)
        db: Database = request.app.state.db
        drawing = db.get_drawing(drawing_id)
        if not drawing or drawing.user_id != user_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Drawing not found")
        ok = db.delete_drawing(drawing_id, user_id)
        return {"ok": ok}

    @app.delete("/api/panes/{pane_id}/drawings")
    async def clear_pane_drawings(pane_id: str, request: Request) -> dict[str, int]:
        user_id = get_current_user_id(request, settings)
        db: Database = request.app.state.db
        pane = db.get_pane(pane_id)
        if not pane or pane.user_id != user_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pane not found")
        removed = db.clear_pane_drawings(pane_id, user_id)
        return {"removed": removed}

    @app.websocket("/ws")
    async def ws_endpoint(websocket: WebSocket) -> None:
        token = websocket.cookies.get(SESSION_COOKIE_NAME)
        user_id = verify_session_token(token, settings.session_secret)
        if not user_id:
            await websocket.close(code=4401)
            return

        db: Database = websocket.app.state.db
        user = db.get_user(user_id)
        if not user:
            await websocket.close(code=4401)
            return

        hub: SpreadHub = websocket.app.state.hub
        await websocket.accept()
        await hub.register_ws(user_id, websocket)
        try:
            while True:
                msg = await websocket.receive_text()
                if msg == "ping":
                    await websocket.send_text("pong")
                elif msg.startswith("{"):
                    try:
                        data = json.loads(msg)
                        if data.get("type") == "active_panes" and isinstance(data.get("paneIds"), list):
                            hub.set_ws_active_panes(websocket, [str(x) for x in data["paneIds"]])
                    except Exception:
                        pass
        except WebSocketDisconnect:
            pass
        finally:
            hub.unregister_ws(user_id, websocket)

    # Serve compiled frontend in production
    if dist_dir.exists():
        assets_dir = dist_dir / "assets"
        if assets_dir.exists():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}")
        async def serve_spa(full_path: str) -> FileResponse:
            if full_path in {"docs", "redoc", "openapi.json"} or full_path.startswith("api/"):
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
            dist_root = dist_dir.resolve()
            target = (dist_dir / full_path).resolve()
            if full_path and target.is_relative_to(dist_root) and target.exists() and target.is_file():
                if target.name == "index.html":
                    return FileResponse(
                        str(target),
                        headers={
                            "Cache-Control": "no-cache, no-store, must-revalidate",
                            "Pragma": "no-cache",
                            "Expires": "0",
                        },
                    )
                return FileResponse(str(target))
            return FileResponse(
                str(dist_dir / "index.html"),
                headers={
                    "Cache-Control": "no-cache, no-store, must-revalidate",
                    "Pragma": "no-cache",
                    "Expires": "0",
                },
            )

    return app


app = create_app()
