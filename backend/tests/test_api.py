from __future__ import annotations

import hashlib
import hmac
import time
from pathlib import Path

from fastapi.testclient import TestClient

from app.auth import verify_telegram_login
from app.config import Settings
from app.main import create_app
from app.providers.moex_iss import MoexIssProvider


def test_verify_telegram_login_signature():
    bot_token = "123456:test-bot-token"
    now = int(time.time())
    payload = {
        "id": 987654321,
        "first_name": "Alex",
        "username": "alex_trader",
        "auth_date": now,
    }
    check_str = "\n".join(f"{k}={payload[k]}" for k in sorted(payload.keys())).encode("utf-8")
    secret = hashlib.sha256(bot_token.encode("utf-8")).digest()
    payload["hash"] = hmac.new(secret, check_str, hashlib.sha256).hexdigest()

    assert verify_telegram_login(payload, bot_token) is True
    tampered = {**payload, "id": 111}
    assert verify_telegram_login(tampered, bot_token) is False


def test_api_workspace_snapshot_and_alerts(tmp_path: Path):
    settings = Settings(
        data_provider="mock",
        dev_auth_bypass=True,
        allowed_telegram_ids="",
        telegram_bot_token="",
        simulate_live_ticks=False,
        db_path=str(tmp_path / "test.db"),
        session_secret="test-secret",
    )
    provider = MoexIssProvider(simulate_live=False, force_mock=True)
    app = create_app(settings_override=settings, provider_override=provider)

    with TestClient(app) as client:
        r_health = client.get("/api/health")
        assert r_health.status_code == 200
        h_anon = r_health.json()
        assert h_anon["ok"] is True
        assert "provider" not in h_anon
        assert "providerConnected" not in h_anon
        assert "telegramBotConfigured" not in h_anon

        # Dev mode keeps API docs enabled
        assert client.get("/docs").status_code == 200
        assert client.get("/openapi.json").status_code == 200

        # Unauthenticated workspace fails
        assert client.get("/api/workspace").status_code == 401

        # Dev login
        r_login = client.post("/api/auth/dev", json={"username": "alex", "telegram_id": 555777})
        assert r_login.status_code == 200
        assert r_login.json()["user"]["telegramId"] == 555777

        # Authenticated health includes provider and Telegram bot status
        r_auth_health = client.get("/api/health")
        assert r_auth_health.status_code == 200
        h_auth = r_auth_health.json()
        assert h_auth["provider"] == "mock"
        assert "providerConnected" in h_auth
        assert "telegramBotConfigured" in h_auth

        # Workspace starts empty for a new user
        r_ws = client.get("/api/workspace")
        assert r_ws.status_code == 200
        ws = r_ws.json()
        assert len(ws["panes"]) == 0
        assert ws["user"]["layout"] == "1x1"

        # Create a single-ticker chart pane explicitly in slot 2
        r_single = client.post(
            "/api/panes",
            json={"mode": "single", "instrument1": "SBER", "base_tf_sec": 60, "slot_index": 2},
        )
        assert r_single.status_code == 200
        single_pane = r_single.json()["pane"]
        assert single_pane["slotIndex"] == 2
        assert single_pane["config"]["mode"] == "single"
        assert single_pane["config"]["instrument1"] == "SBER"
        assert r_single.json()["snapshot"]["table"] is None
        assert len(r_single.json()["snapshot"]["candles"]) > 100

        # Create a spread chart pane
        r_spread = client.post(
            "/api/panes",
            json={
                "mode": "spread",
                "instrument1": "TATN",
                "instrument2": "TATNP",
                "multiplier": 100.0,
                "spread_type": "Divide",
                "base_tf_sec": 60,
            },
        )
        assert r_spread.status_code == 200
        spread_pane = r_spread.json()["pane"]
        snap = r_spread.json()["snapshot"]
        assert spread_pane["config"]["mode"] == "spread"
        assert snap["table"] is not None
        assert snap["lastPrice"] is not None

        # Fill up to 6 panes, then verify 7th returns 400
        for sym in ("GAZP", "LKOH", "ROSN", "YDEX"):
            r_more = client.post("/api/panes", json={"mode": "single", "instrument1": sym})
            assert r_more.status_code == 200
        r_seventh = client.post("/api/panes", json={"mode": "single", "instrument1": "GMKN"})
        assert r_seventh.status_code == 400

        # Switch layout to 3x2 (6 charts)
        r_lay = client.put("/api/workspace/layout", json={"layout": "3x2"})
        assert r_lay.status_code == 200
        assert r_lay.json()["layout"] == "3x2"

        # Verify new timeframes 30m, 1H, 4H, 1D
        for tf_sec in (1800, 3600, 14400, 86400):
            r_tf = client.put(f"/api/panes/{single_pane['id']}", json={"base_tf_sec": tf_sec})
            assert r_tf.status_code == 200
            assert len(r_tf.json()["snapshot"]["candles"]) > 5

        pane_id = spread_pane["id"]

        # Create alert above current price with custom style, update price (preserves style), update style, then delete
        target_price = float(snap["lastPrice"]) + 1.5
        r_alert = client.post(
            f"/api/panes/{pane_id}/alerts",
            json={"price": target_price, "style": {"color": "#2962ff", "lineWidth": 2, "lineStyle": "solid"}},
        )
        assert r_alert.status_code == 200
        alert = r_alert.json()["alert"]
        assert alert["direction"] == "above"
        assert alert["style"] == {"color": "#2962ff", "lineWidth": 2, "lineStyle": "solid"}

        new_alert_price = float(snap["lastPrice"]) - 1.5
        r_upd_alert = client.put(f"/api/alerts/{alert['id']}", json={"price": new_alert_price})
        assert r_upd_alert.status_code == 200
        assert r_upd_alert.json()["alert"]["direction"] == "below"
        assert r_upd_alert.json()["alert"]["price"] == new_alert_price
        assert r_upd_alert.json()["alert"]["style"] == {"color": "#2962ff", "lineWidth": 2, "lineStyle": "solid"}

        r_upd_style = client.put(
            f"/api/alerts/{alert['id']}",
            json={"style": {"color": "#dc2626", "lineWidth": 3, "lineStyle": "dotted"}},
        )
        assert r_upd_style.status_code == 200
        assert r_upd_style.json()["alert"]["price"] == new_alert_price
        assert r_upd_style.json()["alert"]["style"] == {"color": "#dc2626", "lineWidth": 3, "lineStyle": "dotted"}

        r_del = client.delete(f"/api/alerts/{alert['id']}")
        assert r_del.status_code == 200
        assert r_del.json()["ok"] is True

        # Drawing CRUD (hline, ray with text, price_range, text) + update (drag)
        r_draw1 = client.post(
            f"/api/panes/{pane_id}/drawings",
            json={"kind": "ray", "data": {"t1": 1700000000, "p1": 101.5, "text": "50"}},
        )
        assert r_draw1.status_code == 200
        d1 = r_draw1.json()["drawing"]
        assert d1["kind"] == "ray"
        assert d1["data"]["text"] == "50"

        r_upd_draw = client.put(
            f"/api/drawings/{d1['id']}",
            json={"data": {"t1": 1700000600, "p1": 103.0}},
        )
        assert r_upd_draw.status_code == 200
        assert r_upd_draw.json()["drawing"]["data"]["p1"] == 103.0

        r_draw2 = client.post(
            f"/api/panes/{pane_id}/drawings",
            json={"kind": "text", "data": {"t1": 1700000000, "p1": 102.0, "text": "Вход"}},
        )
        assert r_draw2.status_code == 200

        r_range = client.post(
            f"/api/panes/{pane_id}/drawings",
            json={"kind": "price_range", "data": {"t1": 1700000000, "p1": 100.0, "t2": 1700003600, "p2": 105.5}},
        )
        assert r_range.status_code == 200
        d_range = r_range.json()["drawing"]
        assert d_range["kind"] == "price_range"
        r_upd_range = client.put(
            f"/api/drawings/{d_range['id']}",
            json={"data": {"t1": 1700000000, "p1": 100.0, "t2": 1700003600, "p2": 106.2}},
        )
        assert r_upd_range.status_code == 200
        assert r_upd_range.json()["drawing"]["data"]["p2"] == 106.2

        assert len(client.get("/api/workspace").json()["drawings"]) == 3

        assert client.delete(f"/api/drawings/{d1['id']}").status_code == 200
        assert client.delete(f"/api/drawings/{d_range['id']}").status_code == 200
        assert len(client.get("/api/workspace").json()["drawings"]) == 1
        assert client.delete(f"/api/panes/{pane_id}/drawings").json()["removed"] == 1

        # Delete the single pane
        r_del_pane = client.delete(f"/api/panes/{single_pane['id']}")
        assert r_del_pane.status_code == 200
        assert r_del_pane.json()["ok"] is True
        assert len(client.get("/api/workspace").json()["panes"]) == 5


def test_static_password_login(tmp_path: Path):
    settings = Settings(
        data_provider="mock",
        dev_auth_bypass=False,
        static_users="alex:secret123:99887766",
        allowed_telegram_ids="",
        telegram_bot_token="",
        simulate_live_ticks=False,
        db_path=str(tmp_path / "static_auth.db"),
        session_secret="test-secret",
    )
    provider = MoexIssProvider(simulate_live=False, force_mock=True)
    app = create_app(settings_override=settings, provider_override=provider)

    with TestClient(app) as client:
        # Production mode (dev_auth_bypass=False + static_users) disables Swagger/OpenAPI
        assert client.get("/docs").status_code == 404
        assert client.get("/redoc").status_code == 404
        assert client.get("/openapi.json").status_code == 404

        h = client.get("/api/health").json()
        assert h["passwordAuthEnabled"] is True
        assert h["devAuthBypass"] is False
        assert "provider" not in h

        # Wrong password -> 401
        assert client.post("/api/auth/login", json={"username": "alex", "password": "wrong"}).status_code == 401

        # Valid password over HTTPS proxy -> sets Secure & HttpOnly cookie
        r_https = client.post(
            "/api/auth/login",
            json={"username": "alex", "password": "secret123"},
            headers={"X-Forwarded-Proto": "https"},
        )
        assert r_https.status_code == 200
        https_cookie = r_https.headers.get("set-cookie", "").lower()
        assert "secure" in https_cookie
        assert "httponly" in https_cookie

        # Valid password over plain HTTP -> sets cookie without Secure flag
        r_ok = client.post("/api/auth/login", json={"username": "alex", "password": "secret123"})
        assert r_ok.status_code == 200
        assert r_ok.json()["user"]["telegramId"] == 99887766
        http_cookie = r_ok.headers.get("set-cookie", "").lower()
        assert "secure" not in http_cookie
        assert "httponly" in http_cookie
        assert client.get("/api/workspace").status_code == 200
        assert client.get("/api/health").json()["provider"] == "mock"

        # Update Telegram ID and test notification endpoint (dry-run without bot token)
        r_tg = client.put("/api/auth/telegram-id", json={"telegram_id": 11223344})
        assert r_tg.status_code == 200
        assert r_tg.json()["user"]["telegramId"] == 11223344

        r_test_tg = client.post("/api/auth/test-telegram")
        assert r_test_tg.status_code == 200
        assert r_test_tg.json()["ok"] is False
