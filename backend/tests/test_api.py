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
        assert spread_pane["config"]["mtf_enabled"] is False
        assert snap["table"] is None
        assert snap["lastPrice"] is not None

        # Enable MTF indicator on the spread pane and verify table is computed
        r_mtf = client.put(f"/api/panes/{spread_pane['id']}", json={"mtf_enabled": True})
        assert r_mtf.status_code == 200
        assert r_mtf.json()["pane"]["config"]["mtf_enabled"] is True
        assert r_mtf.json()["snapshot"]["table"] is not None

        # Fill up to 6 panes, then verify 7th returns 400
        for sym in ("GAZP", "LKOH", "ROSN", "YDEX"):
            r_more = client.post("/api/panes", json={"mode": "single", "instrument1": sym})
            assert r_more.status_code == 200
        r_seventh = client.post("/api/panes", json={"mode": "single", "instrument1": "GMKN"})
        assert r_seventh.status_code == 400

        # Switch across new TradingView-style layouts and reject invalid layout strings
        for lay in ("1x2", "3-left", "4-left", "5-3top2bot", "2x3", "3x2"):
            r_lay = client.put("/api/workspace/layout", json={"layout": lay})
            assert r_lay.status_code == 200
            assert r_lay.json()["layout"] == lay
        assert client.get("/api/workspace").json()["user"]["layout"] == "3x2"
        assert client.put("/api/workspace/layout", json={"layout": "9x9"}).status_code == 422

        # Verify new timeframes 30m, 1H, 4H, 1D
        for tf_sec in (1800, 3600, 14400, 86400):
            r_tf = client.put(f"/api/panes/{single_pane['id']}", json={"base_tf_sec": tf_sec})
            assert r_tf.status_code == 200
            assert len(r_tf.json()["snapshot"]["candles"]) > 5

        pane_id = spread_pane["id"]

        # Persist per-level MTF Telegram alert flags
        r_mtf_cfg = client.put(
            f"/api/panes/{pane_id}",
            json={
                "mtf_alerts_enabled": True,
                "mtf_alert_lvl1": False,
                "mtf_alert_lvl2": True,
                "mtf_alert_lvl3": True,
            },
        )
        assert r_mtf_cfg.status_code == 200
        mtf_cfg = r_mtf_cfg.json()["pane"]["config"]
        assert mtf_cfg["mtf_alerts_enabled"] is True
        assert mtf_cfg["mtf_alert_lvl1"] is False
        assert mtf_cfg["mtf_alert_lvl2"] is True
        assert mtf_cfg["mtf_alert_lvl3"] is True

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


def test_candle_cache_and_hub_delta_fetch(tmp_path: Path):
    import asyncio
    from app.candle_cache import CandleCache
    from app.db import Database, default_pane_config
    from app.hub import SpreadHub
    from app.providers.base import Bar, MarketDataProvider
    from app.telegram_bot import TelegramNotifier

    cache = CandleCache(tmp_path / "candles_cache.db")
    base_ts = 1700000000
    initial_bars = [
        Bar(time=base_ts + i * 60, open=100.0 + i * 0.01, high=100.1 + i * 0.01, low=99.9 + i * 0.01, close=100.05 + i * 0.01, volume=10.0)
        for i in range(150)
    ]
    cache.upsert_bars_batch({("SBER", 60): initial_bars}, max_per_stream=120, prune=True)
    loaded = cache.get_bars("SBER", 60, 200)
    assert len(loaded) == 120
    assert loaded[0].time == base_ts + 30 * 60
    assert loaded[-1].time == base_ts + 149 * 60

    class SpyProvider(MarketDataProvider):
        name = "spy"

        def __init__(self, all_bars: list[Bar]) -> None:
            self.all_bars = all_bars
            self.calls: list[tuple[str, int, int, int | None]] = []

        async def get_history(self, symbol: str, tf_sec: int, bars_count: int = 1200, from_ts: int | None = None) -> list[Bar]:
            self.calls.append((symbol, tf_sec, bars_count, from_ts))
            if from_ts is not None:
                return [b for b in self.all_bars if b.time >= from_ts]
            return self.all_bars[-bars_count:]

        async def subscribe(self, symbol: str, tf_sec: int, callback) -> None:
            return None

        async def unsubscribe(self, symbol: str, tf_sec: int) -> None:
            return None

        async def close(self) -> None:
            return None

    async def scenario() -> None:
        db = Database(tmp_path / "hub_test.db")
        user = db.upsert_dev_user("cache_tester")
        pane = db.create_pane(user.id, default_pane_config(instrument1="SBER", mode="single"))
        all_bars = [
            Bar(time=base_ts + i * 60, open=200.0, high=201.0, low=199.0, close=200.5, volume=50.0)
            for i in range(2500)
        ]

        cache2 = CandleCache(tmp_path / "hub_cache.db")
        spy1 = SpyProvider(all_bars[:2400])
        hub1 = SpreadHub(db=db, provider=spy1, notifier=TelegramNotifier(""), candle_cache=cache2)
        snap1 = await hub1.sync_pane_subscriptions(pane)
        assert len(snap1["candles"]) == 2000
        assert len(spy1.calls) == 1
        assert spy1.calls[0][3] is None  # initial full fetch

        # Second hub shares the same disk cache and should request only delta (from_ts is not None)
        spy2 = SpyProvider(all_bars)
        hub2 = SpreadHub(db=db, provider=spy2, notifier=TelegramNotifier(""), candle_cache=cache2)
        snap2 = await hub2.sync_pane_subscriptions(pane)
        assert len(snap2["candles"]) == 2000
        assert snap2["candles"][-1]["time"] == all_bars[-1].time
        assert len(spy2.calls) == 1
        assert spy2.calls[0][3] is not None

        await hub1.shutdown()
        await hub2.shutdown()
        cache2.close()
        db.close()

    asyncio.run(scenario())
    cache.close()


def test_mtf_alert_level_filtering_and_formatting():
    from app.hub import format_mtf_signal_messages
    from app.spread_engine import SpreadConfig

    cfg_off = SpreadConfig(mtf_alerts_enabled=False, mtf_alert_lvl1=True, mtf_alert_lvl2=True, mtf_alert_lvl3=True)
    assert cfg_off.has_any_mtf_alert_enabled is False
    assert cfg_off.is_mtf_level_enabled(2) is False

    cfg = SpreadConfig(mtf_alerts_enabled=True, mtf_alert_lvl1=False, mtf_alert_lvl2=True, mtf_alert_lvl3=True)
    assert cfg.has_any_mtf_alert_enabled is True
    assert cfg.is_mtf_level_enabled(1) is False
    assert cfg.is_mtf_level_enabled(2) is True
    assert cfg.is_mtf_level_enabled(3) is True

    tg1, toast1 = format_mtf_signal_messages("TATN/TATNP", "up", 1, 102.5)
    tg2, toast2 = format_mtf_signal_messages("TATN/TATNP", "down", 2, 101.25)
    tg3, toast3 = format_mtf_signal_messages("TATN/TATNP", "up", 3, 104.0)
    assert "СЛАБЫЙ" in tg1 and "🟡" in toast1
    assert "СИЛЬНЫЙ" in tg2 and "🟠🔥" in tg2 and "сильный" in toast2
    assert "МАКСИМАЛЬНЫЙ" in tg3 and "🔴🚨" in tg3 and "максимальный" in toast3


def test_spread_alerts_ignore_unsynced_legs_and_wicks_until_real_cross(tmp_path: Path):
    import asyncio
    from app.db import Database, default_pane_config
    from app.hub import SpreadHub
    from app.providers.base import Bar, BarCallback, MarketDataProvider

    class FakeProvider(MarketDataProvider):
        name = "fake"

        def __init__(self, history: dict[str, list[Bar]]) -> None:
            self.history = history
            self._catching_up = False
            self.cb: BarCallback | None = None

        @property
        def is_catching_up(self) -> bool:
            return self._catching_up

        async def get_history(self, symbol: str, tf_sec: int, bars_count: int = 1200, from_ts: int | None = None) -> list[Bar]:
            return list(self.history.get(symbol, []))[-bars_count:]

        async def subscribe(self, symbol: str, tf_sec: int, callback: BarCallback) -> None:
            self.cb = callback

        async def unsubscribe(self, symbol: str, tf_sec: int) -> None:
            return None

        async def close(self) -> None:
            return None

    class SpyNotifier:
        def __init__(self) -> None:
            self.sent: list[tuple[int | None, str]] = []

        async def send_message(self, chat_id: int | None, text: str) -> bool:
            self.sent.append((chat_id, text))
            return True

        async def close(self) -> None:
            return None

    async def scenario() -> None:
        base_ts = 1_700_000_040
        tatn_hist = [
            Bar(time=base_ts - 60, open=606.0, high=610.0, low=602.0, close=606.0),
            Bar(time=base_ts, open=606.0, high=610.0, low=602.0, close=606.0),
        ]
        tatnp_hist = [
            Bar(time=base_ts - 60, open=600.0, high=604.0, low=596.0, close=600.0),
            Bar(time=base_ts, open=600.0, high=604.0, low=596.0, close=600.0),
        ]
        provider = FakeProvider({"TATN": tatn_hist, "TATNP": tatnp_hist})
        notifier = SpyNotifier()
        db = Database(tmp_path / "alerts_sync.db")
        user = db.upsert_telegram_user(123456, "alex", "Alex")
        pane = db.create_pane(
            user.id,
            default_pane_config(instrument1="TATN", instrument2="TATNP", multiplier=1000.0, spread_type="Divide"),
        )
        hub = SpreadHub(db=db, provider=provider, notifier=notifier)  # type: ignore[arg-type]
        await hub.sync_pane_subscriptions(pane)

        a_up = db.create_alert(user.id, pane.id, price=1016.6, direction="above")
        a_dn = db.create_alert(user.id, pane.id, price=1007.0, direction="below")

        # 1. New candle starts for TATNP only while TATN is still at base_ts (old high=610.0).
        # Unsynced cross-candle division (610 / 600 * 1000 = 1016.67) must NOT trigger.
        await hub._on_bar("TATNP", 60, Bar(time=base_ts + 60, open=600.0, high=600.0, low=600.0, close=600.0))
        assert notifier.sent == []

        # 2. TATN catches up on base_ts + 60 with huge wicks (high=620, low=590) but close=606.0 -> spread=1010.0.
        # Bar wicks must NOT trigger close-based alerts.
        await hub._on_bar("TATN", 60, Bar(time=base_ts + 60, open=606.0, high=620.0, low=590.0, close=606.0))
        assert notifier.sent == []

        # 3. Older historical bar or reconnect catch-up must NOT trigger alerts.
        await hub._on_bar("TATN", 60, Bar(time=base_ts - 60, open=650.0, high=650.0, low=650.0, close=650.0))
        assert notifier.sent == []

        provider._catching_up = True
        await hub._on_bar("TATN", 60, Bar(time=base_ts + 60, open=606.0, high=620.0, low=590.0, close=615.0))
        assert notifier.sent == []
        provider._catching_up = False

        # 4. Synchronized live bar crosses above 1016.6 (610.2 / 600.0 * 1000 = 1017.0).
        await hub._on_bar("TATN", 60, Bar(time=base_ts + 60, open=606.0, high=610.2, low=605.0, close=610.2))
        assert len(notifier.sent) == 1
        assert "1016.6000" in notifier.sent[0][1]
        assert "1017.0000" in notifier.sent[0][1]
        assert db.get_alert(a_up.id).active is False  # type: ignore[union-attr]
        assert db.get_alert(a_dn.id).active is True  # type: ignore[union-attr]

        await hub.shutdown()
        db.close()

    asyncio.run(scenario())


def test_pane_scale_change_clears_stale_alerts_but_tf_change_keeps_them(tmp_path: Path):
    settings = Settings(
        data_provider="mock",
        dev_auth_bypass=True,
        allowed_telegram_ids="",
        telegram_bot_token="",
        simulate_live_ticks=False,
        db_path=str(tmp_path / "scale_clear.db"),
        session_secret="test-secret",
    )
    provider = MoexIssProvider(simulate_live=False, force_mock=True)
    app = create_app(settings_override=settings, provider_override=provider)

    with TestClient(app) as client:
        assert client.post("/api/auth/dev", json={"username": "alex", "telegram_id": 555777}).status_code == 200
        r_pane = client.post(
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
        assert r_pane.status_code == 200
        pane_id = r_pane.json()["pane"]["id"]
        last_px = float(r_pane.json()["snapshot"]["lastPrice"])

        r_alert = client.post(f"/api/panes/{pane_id}/alerts", json={"price": last_px + 2.0})
        assert r_alert.status_code == 200
        assert len(client.get("/api/workspace").json()["alerts"]) == 1

        # Changing base TF only preserves alerts
        r_tf = client.put(f"/api/panes/{pane_id}", json={"base_tf_sec": 300})
        assert r_tf.status_code == 200
        assert r_tf.json()["alertsCleared"] is False
        assert len(client.get("/api/workspace").json()["alerts"]) == 1

        # Changing multiplier clears stale alerts
        r_mult = client.put(f"/api/panes/{pane_id}", json={"multiplier": 1000.0})
        assert r_mult.status_code == 200
        assert r_mult.json()["alertsCleared"] is True
        assert len(client.get("/api/workspace").json()["alerts"]) == 0


def test_mtf_signal_no_startup_duplicate_or_intrabar_bounce_spam(tmp_path: Path):
    import asyncio
    from app.db import Database, default_pane_config
    from app.hub import SpreadHub
    from app.lot_sizes import LotSizeRegistry
    from app.providers.base import Bar, MarketDataProvider

    class MtfFakeProvider(MarketDataProvider):
        name = "mtf_fake"

        def __init__(self, b1: list[Bar], b2: list[Bar]) -> None:
            self.b1 = b1
            self.b2 = b2

        async def get_history(self, symbol: str, tf_sec: int, bars_count: int = 1200, from_ts: int | None = None) -> list[Bar]:
            return list(self.b1 if symbol == "TATN" else self.b2)[-bars_count:]

        async def subscribe(self, symbol: str, tf_sec: int, callback) -> None:
            return None

        async def unsubscribe(self, symbol: str, tf_sec: int) -> None:
            return None

        async def close(self) -> None:
            return None

    class SpyNotifier:
        def __init__(self) -> None:
            self.sent: list[tuple[int | None, str]] = []

        async def send_message(self, chat_id: int | None, text: str) -> bool:
            self.sent.append((chat_id, text))
            return True

        async def close(self) -> None:
            return None

    async def scenario() -> None:
        start_ts = 1_699_945_200
        # Oscillating history across 120m so stdev > 0, final historical bar already triggers level >= 2
        prices1 = [100.0 + ((-1) ** (i // 5)) * 1.0 for i in range(120)] + [120.0]
        prices2 = [100.0] * 121
        b1 = [Bar(time=start_ts + i * 60, open=p, high=p + 0.2, low=p - 0.2, close=p) for i, p in enumerate(prices1)]
        b2 = [Bar(time=start_ts + i * 60, open=p, high=p + 0.2, low=p - 0.2, close=p) for i, p in enumerate(prices2)]

        provider = MtfFakeProvider(b1, b2)
        notifier = SpyNotifier()
        db = Database(tmp_path / "mtf_dedup.db")
        user = db.upsert_telegram_user(777888, "alex", "Alex")
        cfg = default_pane_config(instrument1="TATN", instrument2="TATNP", multiplier=100.0, spread_type="Divide")
        cfg.update(
            {
                "len1": 5,
                "mult1": 1.2,
                "len2": 5,
                "mult2": 1.8,
                "len3": 5,
                "mult3": 2.5,
                "show1": True,
                "tf1_sec": 300,
                "show2": True,
                "tf2_sec": 900,
                "show3": False,
                "mtf_enabled": True,
                "mtf_alerts_enabled": True,
                "mtf_alert_lvl1": True,
                "mtf_alert_lvl2": True,
                "mtf_alert_lvl3": True,
            }
        )
        pane = db.create_pane(user.id, cfg)
        hub = SpreadHub(
            db=db,
            provider=provider,
            notifier=notifier,  # type: ignore[arg-type]
            lot_registry=LotSizeRegistry(enable_network=False),
        )
        await hub.sync_pane_subscriptions(pane)

        # Startup/sync seeded current bar's transition; marking pane dirty on same bar must NOT fire duplicate
        hub._dirty_panes.add(pane.id)
        await hub.startup()
        if hub._warmup_task is not None:
            await hub._warmup_task
        await asyncio.sleep(0.65)
        assert notifier.sent == []

        # Bar 121 opens -> Bar 120 (which ended at 120.0) closes and confirms its lvl2 signal once
        reset_ts = start_ts + 121 * 60
        await hub._on_bar("TATNP", 60, Bar(time=reset_ts, open=100.0, high=100.0, low=100.0, close=100.0))
        await hub._on_bar("TATN", 60, Bar(time=reset_ts, open=100.0, high=100.0, low=100.0, close=100.0))
        await asyncio.sleep(0.65)
        assert len(notifier.sent) == 1
        assert "Ур. 2" in notifier.sent[0][1]
        notifier.sent.clear()

        # Bar 122 spikes to lvl2 intrabar then reverts to 100.0 before closing -> must NOT fire even after Bar 123 opens
        bounce_ts = start_ts + 122 * 60
        await hub._on_bar("TATNP", 60, Bar(time=bounce_ts, open=100.0, high=100.0, low=100.0, close=100.0))
        await hub._on_bar("TATN", 60, Bar(time=bounce_ts, open=100.0, high=120.0, low=100.0, close=120.0))
        await asyncio.sleep(0.65)
        assert notifier.sent == []

        await hub._on_bar("TATN", 60, Bar(time=bounce_ts, open=100.0, high=120.0, low=100.0, close=100.0))
        await asyncio.sleep(0.65)
        assert notifier.sent == []

        # Bar 123 opens and climbs lvl1 -> lvl2 -> lvl1 -> lvl2 while still forming -> 0 alerts while open
        next_ts = start_ts + 123 * 60
        await hub._on_bar("TATNP", 60, Bar(time=next_ts, open=100.0, high=100.0, low=100.0, close=100.0))
        await hub._on_bar("TATN", 60, Bar(time=next_ts, open=100.0, high=102.5, low=100.0, close=102.5))
        await asyncio.sleep(0.65)
        assert notifier.sent == []

        await hub._on_bar("TATN", 60, Bar(time=next_ts, open=100.0, high=120.0, low=100.0, close=120.0))
        await asyncio.sleep(0.65)
        await hub._on_bar("TATN", 60, Bar(time=next_ts, open=100.0, high=120.0, low=100.0, close=102.5))
        await asyncio.sleep(0.65)
        await hub._on_bar("TATN", 60, Bar(time=next_ts, open=100.0, high=120.0, low=100.0, close=120.0))
        await asyncio.sleep(0.65)
        assert notifier.sent == []

        # Bar 124 opens (confirming Bar 123 closed at lvl2) -> sends exactly 1 alert for Bar 123
        confirm_ts = start_ts + 124 * 60
        await hub._on_bar("TATNP", 60, Bar(time=confirm_ts, open=100.0, high=100.0, low=100.0, close=100.0))
        await hub._on_bar("TATN", 60, Bar(time=confirm_ts, open=100.0, high=120.0, low=100.0, close=120.0))
        await asyncio.sleep(0.65)
        assert len(notifier.sent) == 1
        assert "Ур. 2" in notifier.sent[0][1]

        # Further ticks on Bar 124 must NOT duplicate the alert for Bar 123
        await hub._on_bar("TATN", 60, Bar(time=confirm_ts, open=100.0, high=120.0, low=100.0, close=119.5))
        await asyncio.sleep(0.65)
        assert len(notifier.sent) == 1

        await hub.shutdown()
        db.close()

    asyncio.run(scenario())


def test_delete_pane_compacts_remaining_slots(tmp_path: Path):
    settings = Settings(
        data_provider="mock",
        dev_auth_bypass=True,
        allowed_telegram_ids="",
        telegram_bot_token="",
        simulate_live_ticks=False,
        db_path=str(tmp_path / "compact_slots.db"),
        session_secret="test-secret",
    )
    provider = MoexIssProvider(simulate_live=False, force_mock=True)
    app = create_app(settings_override=settings, provider_override=provider)

    with TestClient(app) as client:
        assert client.post("/api/auth/dev", json={"username": "alex", "telegram_id": 555777}).status_code == 200
        created_ids: list[str] = []
        for sym in ("TATN", "SBER", "GAZP", "LKOH", "ROSN"):
            r = client.post("/api/panes", json={"mode": "single", "instrument1": sym})
            assert r.status_code == 200
            created_ids.append(r.json()["pane"]["id"])

        # Delete 4th pane (slot_index = 3, LKOH) -> ROSN (slot 4) must compact to slot 3
        r_del = client.delete(f"/api/panes/{created_ids[3]}")
        assert r_del.status_code == 200
        body = r_del.json()
        assert body["ok"] is True
        assert [p["slotIndex"] for p in body["panes"]] == [0, 1, 2, 3]
        assert [p["config"]["instrument1"] for p in body["panes"]] == ["TATN", "SBER", "GAZP", "ROSN"]

        ws_panes = client.get("/api/workspace").json()["panes"]
        assert [p["slotIndex"] for p in ws_panes] == [0, 1, 2, 3]
        assert [p["config"]["instrument1"] for p in ws_panes] == ["TATN", "SBER", "GAZP", "ROSN"]


def test_spread_snapshot_and_tick_include_legs_with_moex_lot_sizes(tmp_path: Path):
    from app.spread_engine import extract_pane_tick

    settings = Settings(
        data_provider="mock",
        dev_auth_bypass=True,
        allowed_telegram_ids="",
        telegram_bot_token="",
        simulate_live_ticks=False,
        db_path=str(tmp_path / "legs_lot.db"),
        session_secret="test-secret",
    )
    provider = MoexIssProvider(simulate_live=False, force_mock=True)
    app = create_app(settings_override=settings, provider_override=provider)

    with TestClient(app) as client:
        assert client.post("/api/auth/dev", json={"username": "alex", "telegram_id": 555777}).status_code == 200
        r = client.post(
            "/api/panes",
            json={
                "mode": "spread",
                "instrument1": "IRAO",
                "instrument2": "FEES",
                "multiplier": 100.0,
                "spread_type": "Divide",
                "base_tf_sec": 60,
            },
        )
        assert r.status_code == 200
        snap = r.json()["snapshot"]
        legs = snap["legs"]
        assert legs is not None
        assert legs["lotSize1"] == 100
        assert legs["lotSize2"] == 10000
        assert legs["lotValue1"] == round(legs["price1"] * 100, 4)
        assert legs["lotValue2"] == round(legs["price2"] * 10000, 4)
        assert extract_pane_tick(snap)["legs"] == legs


def test_futures_spread_and_instrument_search(tmp_path: Path):
    from app.lot_sizes import InstrumentRegistry
    from app.providers.alor import AlorProvider

    settings = Settings(
        data_provider="mock",
        dev_auth_bypass=True,
        allowed_telegram_ids="",
        telegram_bot_token="",
        simulate_live_ticks=False,
        db_path=str(tmp_path / "futures_search.db"),
        session_secret="test-secret",
    )
    provider = MoexIssProvider(simulate_live=False, force_mock=True)
    app = create_app(settings_override=settings, provider_override=provider)

    with TestClient(app) as client:
        assert client.post("/api/auth/dev", json={"username": "alex", "telegram_id": 555777}).status_code == 200

        # Search futures by prefix (CNY)
        r_cny = client.get("/api/instruments?q=CNY")
        assert r_cny.status_code == 200
        cny_items = r_cny.json()["items"]
        cny_by_sym = {it["symbol"]: it for it in cny_items}
        assert "CNY-12.26" in cny_by_sym
        assert cny_by_sym["CNY-12.26"]["secid"] == "CRZ6"
        assert cny_by_sym["CNY-12.26"]["marketType"] == "futures"
        assert "CNYRUBF" in cny_by_sym
        assert cny_by_sym["CNYRUBF"]["marketType"] == "futures"

        # Search stocks by prefix (TA)
        r_ta = client.get("/api/instruments?q=TA&market=stock")
        assert r_ta.status_code == 200
        ta_syms = [it["symbol"] for it in r_ta.json()["items"]]
        assert "TATN" in ta_syms and "TATNP" in ta_syms

        # Create CNY-12.26 / CNYRUBF futures spread pane
        r_pane = client.post(
            "/api/panes",
            json={
                "mode": "spread",
                "instrument1": "CNY-12.26",
                "instrument2": "CNYRUBF",
                "multiplier": 100.0,
                "spread_type": "Divide",
                "base_tf_sec": 60,
            },
        )
        assert r_pane.status_code == 200
        snap = r_pane.json()["snapshot"]
        assert len(snap["candles"]) > 100
        legs = snap["legs"]
        assert legs["market1"] == "futures"
        assert legs["market2"] == "futures"
        assert legs["lotValue1"] == round(legs["price1"] * 1000.0, 4)
        assert legs["lotValue2"] == round(legs["price2"] * 1000.0, 4)

    # Ensure AlorProvider resolves dotted futures without splitting CNY-12.26 on '.'
    reg = InstrumentRegistry(enable_network=False)
    alor = AlorProvider("dummy-token", registry=reg)
    m_dot = alor._registry.resolve("CNY-12.26")
    m_short = alor._registry.resolve("CRZ6")
    assert m_dot.alor_code == "CNY-12.26" and m_dot.board == "RFUD"
    assert m_short.alor_code == "CNY-12.26" and m_short.board == "RFUD"


def test_perpetual_funding_calculation_and_snapshot(tmp_path: Path):
    from app.funding import apply_moex_swap_caps

    # Verify MOEX K1/K2 SwapRate capping math
    assert abs(apply_moex_swap_caps(0.00473, 12.287, 0.0, 0.0035) - 0.00473) < 1e-9
    assert apply_moex_swap_caps(0.02, 289.0, 0.0001, 0.0015) == 0.0  # within K1 dead-zone (0.0289)
    assert abs(apply_moex_swap_caps(0.20, 12.0, 0.0, 0.0035) - (12.0 * 0.0035)) < 1e-9  # capped at K2

    settings = Settings(
        data_provider="mock",
        dev_auth_bypass=True,
        allowed_telegram_ids="",
        telegram_bot_token="",
        simulate_live_ticks=False,
        db_path=str(tmp_path / "funding.db"),
        session_secret="test-secret",
    )
    provider = MoexIssProvider(simulate_live=False, force_mock=True)
    app = create_app(settings_override=settings, provider_override=provider)

    with TestClient(app) as client:
        assert client.post("/api/auth/dev", json={"username": "alex", "telegram_id": 555777}).status_code == 200

        # Futures spread with CNYRUBF includes funding item
        r_fut = client.post(
            "/api/panes",
            json={
                "mode": "spread",
                "instrument1": "CNY-12.26",
                "instrument2": "CNYRUBF",
                "multiplier": 100.0,
                "spread_type": "Divide",
                "base_tf_sec": 60,
            },
        )
        assert r_fut.status_code == 200
        fut_snap = r_fut.json()["snapshot"]
        assert len(fut_snap["funding"]) == 1
        f = fut_snap["funding"][0]
        assert f["symbol"] == "CNYRUBF"
        assert f["legIndex"] == 2
        assert f["lotSize"] == 1000
        assert f["statusPhase"] in {
            "intraday_forecast",
            "intraday_waiting",
            "settled_today",
            "settled_today_fri",
            "overnight",
            "overnight_mon",
            "weekend",
        }
        assert f["hasSpotForecast"] is True
        assert f["settledRubPerLot"] == 4.69
        assert "prevSettledRubPerLot" in f
        assert f["totalDays10d"] == 10
        assert f["avg10dRubPerLot"] > 0
        assert isinstance(f.get("events"), list) and len(f["events"]) >= 10
        assert "time" in f["events"][0] and "date" in f["events"][0] and "rubPerLot" in f["events"][0]

        fut_pane_id = r_fut.json()["pane"]["id"]
        r_f_alert = client.put(f"/api/panes/{fut_pane_id}", json={"funding_alerts_enabled": True})
        assert r_f_alert.status_code == 200
        assert r_f_alert.json()["pane"]["config"]["funding_alerts_enabled"] is True

        # Stock spread has no funding overlay
        r_stk = client.post(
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
        assert r_stk.status_code == 200
        assert r_stk.json()["snapshot"]["funding"] == []


def test_reorder_pane_swap_and_move_empty_slot(tmp_path: Path):
    settings = Settings(
        data_provider="mock",
        dev_auth_bypass=True,
        allowed_telegram_ids="",
        telegram_bot_token="",
        simulate_live_ticks=False,
        db_path=str(tmp_path / "reorder.db"),
        session_secret="test-secret",
    )
    provider = MoexIssProvider(simulate_live=False, force_mock=True)
    app = create_app(settings_override=settings, provider_override=provider)

    with TestClient(app) as client:
        assert client.post("/api/auth/dev", json={"username": "alex", "telegram_id": 555777}).status_code == 200
        panes_by_sym: dict[str, str] = {}
        for idx, sym in enumerate(("TATN", "SBER", "GAZP", "LKOH", "ROSN", "YDEX")):
            r = client.post("/api/panes", json={"mode": "single", "instrument1": sym, "slot_index": idx})
            assert r.status_code == 200
            panes_by_sym[sym] = r.json()["pane"]["id"]

        # Swap slot 5 (YDEX) onto slot 4 (ROSN)
        r_swap = client.put("/api/panes/reorder", json={"pane_id": panes_by_sym["YDEX"], "target_slot": 4})
        assert r_swap.status_code == 200
        slot_map = {p["config"]["instrument1"]: p["slotIndex"] for p in r_swap.json()["panes"]}
        assert slot_map["YDEX"] == 4
        assert slot_map["ROSN"] == 5

        # Verify persisted in workspace
        ws_map = {p["config"]["instrument1"]: p["slotIndex"] for p in client.get("/api/workspace").json()["panes"]}
        assert ws_map["YDEX"] == 4
        assert ws_map["ROSN"] == 5

        # Delete slot 5 (ROSN), then move slot 0 (TATN) into empty slot 5
        assert client.delete(f"/api/panes/{panes_by_sym['ROSN']}").status_code == 200
        r_move = client.put("/api/panes/reorder", json={"pane_id": panes_by_sym["TATN"], "target_slot": 5})
        assert r_move.status_code == 200
        moved_map = {p["config"]["instrument1"]: p["slotIndex"] for p in r_move.json()["panes"]}
        assert moved_map["TATN"] == 5

        # Invalid target_slot rejected with 422
        assert client.put("/api/panes/reorder", json={"pane_id": panes_by_sym["TATN"], "target_slot": 6}).status_code == 422


def test_bid_ask_quote_recording_and_three_mode_alerts(tmp_path: Path):
    import asyncio
    from app.candle_cache import CandleCache
    from app.db import Database, default_pane_config
    from app.hub import SpreadHub
    from app.lot_sizes import InstrumentRegistry
    from app.providers.base import Bar, MarketDataProvider, Quote
    from app.spread_engine import SpreadConfig, spread_pair_key

    class QuoteFakeProvider(MarketDataProvider):
        name = "quote_fake"

        def __init__(self, b1: list[Bar], b2: list[Bar]) -> None:
            self.b1 = b1
            self.b2 = b2
            self.quote_subs: dict[str, object] = {}

        async def get_history(self, symbol: str, tf_sec: int, bars_count: int = 1200, from_ts: int | None = None) -> list[Bar]:
            return list(self.b1 if symbol == "TATN" else self.b2)[-bars_count:]

        async def subscribe(self, symbol: str, tf_sec: int, callback) -> None:
            return None

        async def unsubscribe(self, symbol: str, tf_sec: int) -> None:
            return None

        async def subscribe_quotes(self, symbol: str, callback) -> None:
            self.quote_subs[symbol] = callback

        async def unsubscribe_quotes(self, symbol: str) -> None:
            self.quote_subs.pop(symbol, None)

        async def close(self) -> None:
            return None

    class SpyNotifier:
        def __init__(self) -> None:
            self.sent: list[tuple[int | None, str]] = []

        async def send_message(self, chat_id: int | None, text: str) -> bool:
            self.sent.append((chat_id, text))
            return True

        async def close(self) -> None:
            return None

    async def scenario() -> None:
        start_ts = ((int(time.time()) // 60) - 20) * 60
        b1 = [Bar(time=start_ts + i * 60, open=200.0, high=200.5, low=199.5, close=200.0) for i in range(10)]
        b2 = [Bar(time=start_ts + i * 60, open=100.0, high=100.2, low=99.8, close=100.0) for i in range(10)]

        provider = QuoteFakeProvider(b1, b2)
        notifier = SpyNotifier()
        cache = CandleCache(tmp_path / "quotes_cache.db")
        db = Database(tmp_path / "quotes_alerts.db")
        user = db.upsert_telegram_user(777999, "alex", "Alex")
        cfg = default_pane_config(instrument1="TATN", instrument2="TATNP", multiplier=100.0, spread_type="Divide")
        pane = db.create_pane(user.id, cfg)

        hub = SpreadHub(
            db=db,
            provider=provider,
            notifier=notifier,  # type: ignore[arg-type]
            candle_cache=cache,
            lot_registry=InstrumentRegistry(enable_network=False),
        )
        await hub.sync_pane_subscriptions(pane)
        assert "TATN" in provider.quote_subs and "TATNP" in provider.quote_subs

        # Initial quotes: TATN bid=200, ask=202; TATNP bid=100, ask=101
        # entry = 202/100*100 = 202.0, exit = 200/101*100 ≈ 198.0198, mid ≈ 200.0099
        q_ts = float(start_ts + 10 * 60 + 5)
        await hub._on_quote(Quote(symbol="TATN", bid=200.0, ask=202.0, ts=q_ts))
        await hub._on_quote(Quote(symbol="TATNP", bid=100.0, ask=101.0, ts=q_ts))

        # Create 3 alerts above current levels:
        # 1) entry alert at 203.0 (triggers only when entry >= 203.0)
        # 2) mid alert at 201.0 (triggers when mid >= 201.0)
        # 3) exit alert at 197.0 below (triggers only when exit <= 197.0)
        a_entry = db.create_alert(user.id, pane.id, price=203.0, direction="above", trigger_source="entry")
        a_mid = db.create_alert(user.id, pane.id, price=201.0, direction="above", trigger_source="mid")
        a_exit = db.create_alert(user.id, pane.id, price=197.0, direction="below", trigger_source="exit")
        assert a_entry.trigger_source == "entry"
        assert a_mid.trigger_source == "mid"
        assert a_exit.trigger_source == "exit"

        # Raise ask1 to 203.0 -> entry=203.0, exit=198.0198, mid=200.5099 -> ONLY a_entry fires!
        await hub._on_quote(Quote(symbol="TATN", bid=200.0, ask=203.0, ts=q_ts + 2))
        assert len(notifier.sent) == 1
        assert "(Купить)" in notifier.sent[0][1]

        # Raise bid1 to 201.5, ask1 to 203.5 -> entry=203.5, exit=199.505, mid=201.5025 -> a_mid fires!
        await hub._on_quote(Quote(symbol="TATN", bid=201.5, ask=203.5, ts=q_ts + 4))
        assert len(notifier.sent) == 2

        # Drop bid1 to 198.0 -> exit=198/101*100=196.0396 -> a_exit fires!
        await hub._on_quote(Quote(symbol="TATN", bid=198.0, ask=200.0, ts=q_ts + 6))
        assert len(notifier.sent) == 3
        assert "(Продать)" in notifier.sent[2][1]

        # Flush dirty quote bars to SQLite cache and verify persistence
        await hub._flush_dirty_bars_to_cache()
        pk = spread_pair_key(SpreadConfig.from_dict(cfg))
        cached_qbars = cache.get_spread_quote_bars(pk)
        assert len(cached_qbars) == 1
        assert cached_qbars[0].entry_high == 203.5
        assert cached_qbars[0].exit_low <= 196.04

        await hub.shutdown()
        cache.close()
        db.close()

    asyncio.run(scenario())


def test_load_more_history_endpoint(tmp_path: Path):
    settings = Settings(
        data_provider="mock",
        dev_auth_bypass=True,
        allowed_telegram_ids="",
        telegram_bot_token="",
        simulate_live_ticks=False,
        db_path=str(tmp_path / "history_more.db"),
        session_secret="test-secret",
    )
    provider = MoexIssProvider(simulate_live=False, force_mock=True)
    app = create_app(settings_override=settings, provider_override=provider)

    with TestClient(app) as client:
        assert client.post("/api/auth/dev", json={"username": "alex", "telegram_id": 555777}).status_code == 200
        r_create = client.post("/api/panes", json={"mode": "single", "instrument1": "SBER", "base_tf_sec": 60})
        assert r_create.status_code == 200
        pane_id = r_create.json()["pane"]["id"]
        initial_candles = r_create.json()["snapshot"]["candles"]
        assert len(initial_candles) > 100
        old_oldest = initial_candles[0]["time"]

        r_more = client.get(f"/api/panes/{pane_id}/history-more?before={old_oldest}")
        assert r_more.status_code == 200
        body = r_more.json()
        new_candles = body["snapshot"]["candles"]
        assert len(new_candles) > len(initial_candles)
        assert new_candles[0]["time"] < old_oldest
        assert body["hasMore"] is True


def test_usdrubf_eurrubf_two_stage_funding_formula():
    from app.funding import FundingMonitor, apply_moex_swap_caps
    from app.lot_sizes import InstrumentRegistry
    from app.spread_engine import SpreadConfig

    # Verify exact MOEX formula matches observed 2026-12-04 USDRUBF (-111.09 RUB) and EURRUBF (-134.90 RUB)
    usd_rate = apply_moex_swap_caps(83.1846 - 83.3782, 82.84, 0.001, 0.0015)
    assert round(usd_rate * 1000, 1) == -110.8  # -0.11076 * 1000
    eur_rate = apply_moex_swap_caps(89.999 - 90.2736, 89.93, 0.001, 0.0015)
    assert round(eur_rate * 1000, 1) == -134.9  # capped at -0.15% * 89.93 = -134.895

    reg = InstrumentRegistry(enable_network=False)
    mon = FundingMonitor(reg, enable_network=False)
    import asyncio
    asyncio.run(mon.ensure_initial(["USDRUBF", "EURRUBF"]))
    cfg = SpreadConfig(mode="spread", instrument1="USDRUBF", instrument2="EURRUBF")
    items = mon.build_pane_funding(cfg, 83.05, 90.07)
    assert len(items) == 2
    assert all(it["hasSpotForecast"] is True for it in items)
    assert all(it["forecastSource"] == "cbrf_exact" for it in items)
    assert all(it["forecastRubPerLot"] is not None for it in items)


def test_workspace_tabs_crud_and_active_pane_filtering(tmp_path: Path):
    settings = Settings(
        data_provider="mock",
        dev_auth_bypass=True,
        allowed_telegram_ids="",
        telegram_bot_token="",
        simulate_live_ticks=False,
        db_path=str(tmp_path / "tabs_test.db"),
        session_secret="test-secret",
    )
    provider = MoexIssProvider(simulate_live=False, force_mock=True)
    app = create_app(settings_override=settings, provider_override=provider)
    with TestClient(app) as client:
        assert client.post("/api/auth/dev", json={"username": "alex", "telegram_id": 555888}).status_code == 200
        ws = client.get("/api/workspace").json()
        assert len(ws["tabs"]) == 1
        tab1_id = ws["tabs"][0]["id"]

        # Create tab 2 and rename it
        r_tab2 = client.post("/api/tabs", json={"name": "Фьючерсы", "layout": "2x2"})
        assert r_tab2.status_code == 200
        tab2_id = r_tab2.json()["tab"]["id"]
        assert r_tab2.json()["tab"]["name"] == "Фьючерсы"

        r_ren = client.put(f"/api/tabs/{tab2_id}", json={"name": "Спреды 2"})
        assert r_ren.status_code == 200
        assert r_ren.json()["tab"]["name"] == "Спреды 2"

        # Create panes in tab1 and tab2 independently
        r_p1 = client.post("/api/panes", json={"mode": "single", "instrument1": "SBER", "tab_id": tab1_id})
        r_p2 = client.post("/api/panes", json={"mode": "single", "instrument1": "GAZP", "tab_id": tab2_id})
        assert r_p1.status_code == 200 and r_p2.status_code == 200
        p1_id = r_p1.json()["pane"]["id"]
        p2_id = r_p2.json()["pane"]["id"]
        assert r_p1.json()["pane"]["tabId"] == tab1_id
        assert r_p2.json()["pane"]["tabId"] == tab2_id

        # Active panes WS filter on Hub
        hub = app.state.hub
        fake_ws = object()
        hub._ws_clients[ws["user"]["id"]].add(fake_ws)
        hub.set_ws_active_panes(fake_ws, [p1_id])
        assert hub._is_pane_watched_by_user(ws["user"]["id"], p1_id) is True
        assert hub._is_pane_watched_by_user(ws["user"]["id"], p2_id) is False
        hub.unregister_ws(ws["user"]["id"], fake_ws)

        # Cannot delete last tab if only 1 left, but can delete tab2 (and it removes p2)
        r_del2 = client.delete(f"/api/tabs/{tab2_id}")
        assert r_del2.status_code == 200
        assert len(r_del2.json()["tabs"]) == 1
        assert [p["id"] for p in r_del2.json()["panes"]] == [p1_id]

        r_del1 = client.delete(f"/api/tabs/{tab1_id}")
        assert r_del1.status_code == 400


def test_funding_cbrf_forecast_alert_dedup(tmp_path: Path):
    settings = Settings(
        data_provider="mock",
        dev_auth_bypass=True,
        allowed_telegram_ids="",
        telegram_bot_token="",
        simulate_live_ticks=False,
        db_path=str(tmp_path / "cbrf_alert.db"),
        session_secret="test-secret-cbrf",
    )
    provider = MoexIssProvider(simulate_live=False, force_mock=True)
    app = create_app(settings_override=settings, provider_override=provider)
    with TestClient(app) as client:
        assert client.post("/api/auth/dev", json={"username": "alex", "telegram_id": 555999}).status_code == 200
        r_p = client.post("/api/panes", json={"mode": "single", "instrument1": "USDRUBF"})
        assert r_p.status_code == 200
        pane = r_p.json()["pane"]
        assert pane["config"]["funding_cbrf_alerts_enabled"] is False

        r_up = client.put(f"/api/panes/{pane['id']}", json={"funding_cbrf_alerts_enabled": True})
        assert r_up.status_code == 200
        assert r_up.json()["pane"]["config"]["funding_cbrf_alerts_enabled"] is True

        # Hub tracks and cleans up CBRF alert dedup map on pane removal
        hub = app.state.hub
        hub._sent_funding_cbrf_alerts[(pane["id"], "USDRUBF")] = "2026-12-23"
        assert (pane["id"], "USDRUBF") in hub._sent_funding_cbrf_alerts
        assert client.delete(f"/api/panes/{pane['id']}").status_code == 200
        assert (pane["id"], "USDRUBF") not in hub._sent_funding_cbrf_alerts
