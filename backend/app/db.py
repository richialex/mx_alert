from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


DEFAULT_PAIRS: list[tuple[str, str, float, str]] = [
    ("TATN", "TATNP", 100.0, "Divide"),
    ("SBER", "SBERP", 100.0, "Divide"),
    ("SNGS", "SNGSP", 100.0, "Divide"),
    ("RTKM", "RTKMP", 100.0, "Divide"),
    ("MTLR", "MTLRP", 100.0, "Divide"),
    ("GAZP", "LKOH", 100.0, "Divide"),
]


def default_pane_config(
    instrument1: str = "TATN",
    instrument2: str = "TATNP",
    multiplier: float = 100.0,
    spread_type: str = "Divide",
    mode: str = "spread",
) -> dict[str, Any]:
    return {
        "mode": mode,
        "instrument1": instrument1,
        "instrument2": instrument2,
        "multiplier": multiplier,
        "spread_type": spread_type,
        "base_tf_sec": 60,
        "len1": 50,
        "mult1": 2.0,
        "line1": True,
        "len2": 50,
        "mult2": 3.0,
        "line2": True,
        "len3": 50,
        "mult3": 4.0,
        "line3": True,
        "show_main": True,
        "main_col": "#14b8a6",
        "show_mid": True,
        "show1": True,
        "tf1_sec": 300,
        "up1": "rgba(156, 163, 175, 0.25)",
        "dn1": "rgba(156, 163, 175, 0.15)",
        "show2": True,
        "tf2_sec": 900,
        "up2": "rgba(59, 130, 246, 0.20)",
        "dn2": "rgba(59, 130, 246, 0.10)",
        "show3": True,
        "tf3_sec": 3600,
        "up3": "rgba(249, 115, 22, 0.20)",
        "dn3": "rgba(249, 115, 22, 0.10)",
        "bb_t1": False,
        "bcol1": "#9ca3af",
        "bb_t2": True,
        "bcol2": "#3b82f6",
        "bb_t3": True,
        "bcol3": "#f97316",
        "use_bg": True,
        "up_col": "#ef4444",
        "dn_col": "#22c55e",
        "op1": 25,
        "op2": 50,
        "op3": 100,
        "mtf_alerts_enabled": False,
        "mtf_alert_lvl1": True,
        "mtf_alert_lvl2": True,
        "mtf_alert_lvl3": True,
        "show_bid_ask": True,
        "funding_alerts_enabled": False,
    }


@dataclass
class UserRecord:
    id: str
    username: str
    first_name: str
    telegram_id: int | None
    layout: str
    created_at: int


@dataclass
class PaneRecord:
    id: str
    user_id: str
    slot_index: int
    config: dict[str, Any]


@dataclass
class AlertRecord:
    id: str
    user_id: str
    pane_id: str
    price: float
    direction: str
    active: bool
    created_at: int
    triggered_at: int | None
    style: dict[str, Any] = field(default_factory=dict)
    trigger_source: str = "mid"


@dataclass
class DrawingRecord:
    id: str
    user_id: str
    pane_id: str
    kind: str
    data: dict[str, Any]
    created_at: int


class Database:
    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            cur = self._conn.cursor()
            cur.executescript(
                """
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY,
                    username TEXT NOT NULL,
                    first_name TEXT NOT NULL,
                    telegram_id INTEGER,
                    layout TEXT NOT NULL DEFAULT '2x2',
                    created_at INTEGER NOT NULL
                );
                CREATE UNIQUE INDEX IF NOT EXISTS idx_users_tg_id
                    ON users(telegram_id) WHERE telegram_id IS NOT NULL;

                CREATE TABLE IF NOT EXISTS panes (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    slot_index INTEGER NOT NULL,
                    config_json TEXT NOT NULL,
                    FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
                );
                CREATE UNIQUE INDEX IF NOT EXISTS idx_panes_user_slot
                    ON panes(user_id, slot_index);

                CREATE TABLE IF NOT EXISTS alerts (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    pane_id TEXT NOT NULL,
                    price REAL NOT NULL,
                    direction TEXT NOT NULL,
                    active INTEGER NOT NULL DEFAULT 1,
                    created_at INTEGER NOT NULL,
                    triggered_at INTEGER,
                    style_json TEXT,
                    FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
                    FOREIGN KEY(pane_id) REFERENCES panes(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_alerts_pane_active
                    ON alerts(pane_id, active);

                CREATE TABLE IF NOT EXISTS drawings (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    pane_id TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    data_json TEXT NOT NULL,
                    created_at INTEGER NOT NULL,
                    FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
                    FOREIGN KEY(pane_id) REFERENCES panes(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_drawings_pane
                    ON drawings(pane_id);
                """
            )
            alert_cols = {r["name"] for r in cur.execute("PRAGMA table_info(alerts)").fetchall()}
            if "style_json" not in alert_cols:
                cur.execute("ALTER TABLE alerts ADD COLUMN style_json TEXT")
            if "trigger_source" not in alert_cols:
                cur.execute("ALTER TABLE alerts ADD COLUMN trigger_source TEXT NOT NULL DEFAULT 'mid'")
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _row_to_user(self, row: sqlite3.Row) -> UserRecord:
        return UserRecord(
            id=row["id"],
            username=row["username"],
            first_name=row["first_name"],
            telegram_id=row["telegram_id"],
            layout=row["layout"],
            created_at=row["created_at"],
        )

    def _row_to_pane(self, row: sqlite3.Row) -> PaneRecord:
        return PaneRecord(
            id=row["id"],
            user_id=row["user_id"],
            slot_index=row["slot_index"],
            config=json.loads(row["config_json"]),
        )

    def _row_to_alert(self, row: sqlite3.Row) -> AlertRecord:
        keys = row.keys()
        raw_style = row["style_json"] if "style_json" in keys else None
        raw_source = row["trigger_source"] if "trigger_source" in keys else None
        trigger_source = str(raw_source) if raw_source in ("mid", "entry", "exit") else "mid"
        return AlertRecord(
            id=row["id"],
            user_id=row["user_id"],
            pane_id=row["pane_id"],
            price=float(row["price"]),
            direction=row["direction"],
            active=bool(row["active"]),
            created_at=row["created_at"],
            triggered_at=row["triggered_at"],
            style=json.loads(raw_style) if raw_style else {},
            trigger_source=trigger_source,
        )

    def _row_to_drawing(self, row: sqlite3.Row) -> DrawingRecord:
        return DrawingRecord(
            id=row["id"],
            user_id=row["user_id"],
            pane_id=row["pane_id"],
            kind=row["kind"],
            data=json.loads(row["data_json"]),
            created_at=row["created_at"],
        )

    def _seed_user_panes(self, cur: sqlite3.Cursor, user_id: str) -> None:
        for idx, (inst1, inst2, mult, spread_type) in enumerate(DEFAULT_PAIRS):
            cfg = default_pane_config(inst1, inst2, mult, spread_type)
            cur.execute(
                "INSERT INTO panes (id, user_id, slot_index, config_json) VALUES (?, ?, ?, ?)",
                (uuid.uuid4().hex, user_id, idx, json.dumps(cfg)),
            )

    def get_user(self, user_id: str) -> UserRecord | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            return self._row_to_user(row) if row else None

    def upsert_telegram_user(
        self,
        telegram_id: int,
        username: str,
        first_name: str,
    ) -> UserRecord:
        now = int(time.time())
        with self._lock:
            cur = self._conn.cursor()
            row = cur.execute("SELECT * FROM users WHERE telegram_id = ?", (telegram_id,)).fetchone()
            if row:
                cur.execute(
                    "UPDATE users SET username = ?, first_name = ? WHERE id = ?",
                    (username, first_name, row["id"]),
                )
                self._conn.commit()
                updated = cur.execute("SELECT * FROM users WHERE id = ?", (row["id"],)).fetchone()
                return self._row_to_user(updated)

            user_id = f"tg_{telegram_id}"
            cur.execute(
                "INSERT INTO users (id, username, first_name, telegram_id, layout, created_at) VALUES (?, ?, ?, ?, '1x1', ?)",
                (user_id, username, first_name, telegram_id, now),
            )
            self._conn.commit()
            created = cur.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            return self._row_to_user(created)

    def upsert_dev_user(
        self,
        username: str = "trader",
        telegram_id: int | None = None,
    ) -> UserRecord:
        clean_name = (username or "trader").strip()[:32] or "trader"
        if telegram_id is not None:
            return self.upsert_telegram_user(telegram_id, clean_name, clean_name)

        user_id = f"dev_{clean_name.lower()}"
        now = int(time.time())
        with self._lock:
            cur = self._conn.cursor()
            row = cur.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            if row:
                return self._row_to_user(row)
            cur.execute(
                "INSERT INTO users (id, username, first_name, telegram_id, layout, created_at) VALUES (?, ?, ?, NULL, '1x1', ?)",
                (user_id, clean_name, clean_name, now),
            )
            self._conn.commit()
            created = cur.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            return self._row_to_user(created)

    def upsert_static_user(self, username: str, telegram_id: int | None) -> UserRecord:
        clean_name = username.strip()[:32]
        user_id = f"user_{clean_name.lower()}"
        now = int(time.time())
        with self._lock:
            cur = self._conn.cursor()
            row = cur.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            if row:
                cur.execute(
                    "UPDATE users SET username = ?, first_name = ?, telegram_id = ? WHERE id = ?",
                    (clean_name, clean_name, telegram_id, user_id),
                )
                self._conn.commit()
                updated = cur.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
                return self._row_to_user(updated)
            cur.execute(
                "INSERT INTO users (id, username, first_name, telegram_id, layout, created_at) VALUES (?, ?, ?, ?, '1x1', ?)",
                (user_id, clean_name, clean_name, telegram_id, now),
            )
            self._conn.commit()
            created = cur.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            return self._row_to_user(created)

    def update_user_layout(self, user_id: str, layout: str) -> None:
        with self._lock:
            self._conn.execute("UPDATE users SET layout = ? WHERE id = ?", (layout, user_id))
            self._conn.commit()

    def update_user_telegram_id(self, user_id: str, telegram_id: int) -> UserRecord | None:
        with self._lock:
            cur = self._conn.cursor()
            conflict = cur.execute(
                "SELECT id FROM users WHERE telegram_id = ? AND id != ?",
                (telegram_id, user_id),
            ).fetchone()
            if conflict:
                raise ValueError("Этот Telegram ID уже привязан к другому аккаунту")
            cur.execute("UPDATE users SET telegram_id = ? WHERE id = ?", (telegram_id, user_id))
            self._conn.commit()
            row = cur.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            return self._row_to_user(row) if row else None

    def get_user_panes(self, user_id: str) -> list[PaneRecord]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM panes WHERE user_id = ? ORDER BY slot_index ASC",
                (user_id,),
            ).fetchall()
            return [self._row_to_pane(r) for r in rows]

    def get_all_panes(self) -> list[PaneRecord]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM panes ORDER BY user_id, slot_index ASC").fetchall()
            return [self._row_to_pane(r) for r in rows]

    def get_pane(self, pane_id: str) -> PaneRecord | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM panes WHERE id = ?", (pane_id,)).fetchone()
            return self._row_to_pane(row) if row else None

    def update_pane_config(self, pane_id: str, config: dict[str, Any]) -> PaneRecord | None:
        with self._lock:
            cur = self._conn.cursor()
            cur.execute(
                "UPDATE panes SET config_json = ? WHERE id = ?",
                (json.dumps(config), pane_id),
            )
            self._conn.commit()
            row = cur.execute("SELECT * FROM panes WHERE id = ?", (pane_id,)).fetchone()
            return self._row_to_pane(row) if row else None

    def create_pane(
        self,
        user_id: str,
        config: dict[str, Any],
        slot_index: int | None = None,
    ) -> PaneRecord:
        with self._lock:
            cur = self._conn.cursor()
            rows = cur.execute(
                "SELECT slot_index FROM panes WHERE user_id = ? ORDER BY slot_index ASC",
                (user_id,),
            ).fetchall()
            if len(rows) >= 6:
                raise ValueError("Maximum 6 panes allowed")
            used = {int(r["slot_index"]) for r in rows}
            if slot_index is not None:
                if slot_index < 0 or slot_index >= 6:
                    raise ValueError("slot_index must be between 0 and 5")
                if slot_index in used:
                    raise ValueError(f"Slot {slot_index} is already occupied")
                chosen_slot = slot_index
            else:
                chosen_slot = next((i for i in range(6) if i not in used), len(rows))
            pane_id = uuid.uuid4().hex
            cur.execute(
                "INSERT INTO panes (id, user_id, slot_index, config_json) VALUES (?, ?, ?, ?)",
                (pane_id, user_id, chosen_slot, json.dumps(config)),
            )
            self._conn.commit()
            row = cur.execute("SELECT * FROM panes WHERE id = ?", (pane_id,)).fetchone()
            return self._row_to_pane(row)

    def delete_pane(self, pane_id: str, user_id: str) -> bool:
        with self._lock:
            cur = self._conn.cursor()
            cur.execute("DELETE FROM drawings WHERE pane_id = ? AND user_id = ?", (pane_id, user_id))
            cur.execute("DELETE FROM alerts WHERE pane_id = ? AND user_id = ?", (pane_id, user_id))
            cur.execute("DELETE FROM panes WHERE id = ? AND user_id = ?", (pane_id, user_id))
            deleted = cur.rowcount > 0
            if deleted:
                rows = cur.execute(
                    "SELECT id, slot_index FROM panes WHERE user_id = ? ORDER BY slot_index ASC",
                    (user_id,),
                ).fetchall()
                for new_idx, r in enumerate(rows):
                    if int(r["slot_index"]) != new_idx:
                        cur.execute(
                            "UPDATE panes SET slot_index = ? WHERE id = ?",
                            (new_idx, r["id"]),
                        )
            self._conn.commit()
            return deleted

    def move_or_swap_pane_slot(self, user_id: str, pane_id: str, target_slot: int) -> list[PaneRecord]:
        if target_slot < 0 or target_slot >= 6:
            raise ValueError("slot_index must be between 0 and 5")
        with self._lock:
            cur = self._conn.cursor()
            pane_a = cur.execute(
                "SELECT id, slot_index FROM panes WHERE id = ? AND user_id = ?",
                (pane_id, user_id),
            ).fetchone()
            if not pane_a:
                raise KeyError("Pane not found")
            old_slot = int(pane_a["slot_index"])
            if old_slot == target_slot:
                return self.get_user_panes(user_id)

            pane_b = cur.execute(
                "SELECT id FROM panes WHERE user_id = ? AND slot_index = ?",
                (user_id, target_slot),
            ).fetchone()
            if pane_b:
                cur.execute("UPDATE panes SET slot_index = -1 WHERE id = ?", (pane_id,))
                cur.execute("UPDATE panes SET slot_index = ? WHERE id = ?", (old_slot, pane_b["id"]))
                cur.execute("UPDATE panes SET slot_index = ? WHERE id = ?", (target_slot, pane_id))
            else:
                cur.execute("UPDATE panes SET slot_index = ? WHERE id = ?", (target_slot, pane_id))
            self._conn.commit()
            return self.get_user_panes(user_id)

    def create_alert(
        self,
        user_id: str,
        pane_id: str,
        price: float,
        direction: str,
        style: dict[str, Any] | None = None,
        trigger_source: str = "mid",
    ) -> AlertRecord:
        alert_id = uuid.uuid4().hex
        now = int(time.time())
        style_json = json.dumps(style) if style else None
        src = trigger_source if trigger_source in ("mid", "entry", "exit") else "mid"
        with self._lock:
            cur = self._conn.cursor()
            cur.execute(
                """
                INSERT INTO alerts (id, user_id, pane_id, price, direction, active, created_at, triggered_at, style_json, trigger_source)
                VALUES (?, ?, ?, ?, ?, 1, ?, NULL, ?, ?)
                """,
                (alert_id, user_id, pane_id, float(price), direction, now, style_json, src),
            )
            self._conn.commit()
            row = cur.execute("SELECT * FROM alerts WHERE id = ?", (alert_id,)).fetchone()
            return self._row_to_alert(row)

    def get_user_active_alerts(self, user_id: str) -> list[AlertRecord]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM alerts WHERE user_id = ? AND active = 1 ORDER BY created_at ASC",
                (user_id,),
            ).fetchall()
            return [self._row_to_alert(r) for r in rows]

    def get_pane_active_alerts(self, pane_id: str) -> list[AlertRecord]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM alerts WHERE pane_id = ? AND active = 1 ORDER BY created_at ASC",
                (pane_id,),
            ).fetchall()
            return [self._row_to_alert(r) for r in rows]

    def get_alert(self, alert_id: str) -> AlertRecord | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM alerts WHERE id = ?", (alert_id,)).fetchone()
            return self._row_to_alert(row) if row else None

    def delete_alert(self, alert_id: str, user_id: str) -> bool:
        with self._lock:
            cur = self._conn.cursor()
            cur.execute("DELETE FROM alerts WHERE id = ? AND user_id = ?", (alert_id, user_id))
            self._conn.commit()
            return cur.rowcount > 0

    def update_alert(
        self,
        alert_id: str,
        user_id: str,
        price: float,
        direction: str,
        style: dict[str, Any] | None = None,
        trigger_source: str | None = None,
    ) -> AlertRecord | None:
        with self._lock:
            cur = self._conn.cursor()
            sets = ["price = ?", "direction = ?"]
            params: list[Any] = [float(price), direction]
            if style is not None:
                sets.append("style_json = ?")
                params.append(json.dumps(style) if style else None)
            if trigger_source in ("mid", "entry", "exit"):
                sets.append("trigger_source = ?")
                params.append(trigger_source)
            params.extend([alert_id, user_id])
            cur.execute(
                f"UPDATE alerts SET {', '.join(sets)} WHERE id = ? AND user_id = ? AND active = 1",
                params,
            )
            self._conn.commit()
            if cur.rowcount == 0:
                return None
            row = cur.execute("SELECT * FROM alerts WHERE id = ?", (alert_id,)).fetchone()
            return self._row_to_alert(row) if row else None

    def mark_alert_triggered(self, alert_id: str) -> None:
        now = int(time.time())
        with self._lock:
            self._conn.execute(
                "UPDATE alerts SET active = 0, triggered_at = ? WHERE id = ?",
                (now, alert_id),
            )
            self._conn.commit()

    def clear_pane_alerts(self, pane_id: str, user_id: str) -> list[str]:
        with self._lock:
            cur = self._conn.cursor()
            rows = cur.execute(
                "SELECT id FROM alerts WHERE pane_id = ? AND user_id = ? AND active = 1",
                (pane_id, user_id),
            ).fetchall()
            cur.execute("DELETE FROM alerts WHERE pane_id = ? AND user_id = ?", (pane_id, user_id))
            self._conn.commit()
            return [str(r["id"]) for r in rows]

    def create_drawing(
        self,
        user_id: str,
        pane_id: str,
        kind: str,
        data: dict[str, Any],
    ) -> DrawingRecord:
        drawing_id = uuid.uuid4().hex
        now = int(time.time())
        with self._lock:
            cur = self._conn.cursor()
            cur.execute(
                "INSERT INTO drawings (id, user_id, pane_id, kind, data_json, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (drawing_id, user_id, pane_id, kind, json.dumps(data), now),
            )
            self._conn.commit()
            row = cur.execute("SELECT * FROM drawings WHERE id = ?", (drawing_id,)).fetchone()
            return self._row_to_drawing(row)

    def get_user_drawings(self, user_id: str) -> list[DrawingRecord]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM drawings WHERE user_id = ? ORDER BY created_at ASC",
                (user_id,),
            ).fetchall()
            return [self._row_to_drawing(r) for r in rows]

    def get_drawing(self, drawing_id: str) -> DrawingRecord | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM drawings WHERE id = ?", (drawing_id,)).fetchone()
            return self._row_to_drawing(row) if row else None

    def delete_drawing(self, drawing_id: str, user_id: str) -> bool:
        with self._lock:
            cur = self._conn.cursor()
            cur.execute("DELETE FROM drawings WHERE id = ? AND user_id = ?", (drawing_id, user_id))
            self._conn.commit()
            return cur.rowcount > 0

    def update_drawing(
        self,
        drawing_id: str,
        user_id: str,
        data: dict[str, Any],
    ) -> DrawingRecord | None:
        with self._lock:
            cur = self._conn.cursor()
            cur.execute(
                "UPDATE drawings SET data_json = ? WHERE id = ? AND user_id = ?",
                (json.dumps(data), drawing_id, user_id),
            )
            self._conn.commit()
            if cur.rowcount == 0:
                return None
            row = cur.execute("SELECT * FROM drawings WHERE id = ?", (drawing_id,)).fetchone()
            return self._row_to_drawing(row) if row else None

    def clear_pane_drawings(self, pane_id: str, user_id: str) -> int:
        with self._lock:
            cur = self._conn.cursor()
            cur.execute("DELETE FROM drawings WHERE pane_id = ? AND user_id = ?", (pane_id, user_id))
            self._conn.commit()
            return cur.rowcount
