from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


ROOT_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ROOT_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    data_provider: Literal["auto", "alor", "moex_iss", "mock"] = "auto"
    alor_refresh_token: str = ""
    alor_exchange: str = "MOEX"
    alor_board: str = "TQBR"

    telegram_bot_token: str = ""
    telegram_bot_username: str = ""
    allowed_telegram_ids: str = ""
    static_users: str = ""

    session_secret: str = "dev-spread-mtf-secret-change-me"
    dev_auth_bypass: bool = True
    simulate_live_ticks: bool = True
    db_path: str = "./data/spread_mtf.db"

    @property
    def resolved_provider(self) -> str:
        if self.data_provider == "auto":
            return "alor" if self.alor_refresh_token.strip() else "moex_iss"
        return self.data_provider

    @property
    def static_users_map(self) -> dict[str, tuple[str, int | None]]:
        """Parse STATIC_USERS='login:password:tg_id,login2:pass2:tg_id2'."""
        raw = self.static_users.strip()
        if not raw:
            return {}
        users: dict[str, tuple[str, int | None]] = {}
        for entry in raw.split(","):
            entry = entry.strip()
            if not entry:
                continue
            parts = entry.split(":")
            if len(parts) < 2:
                continue
            login = parts[0].strip()
            password = parts[1].strip()
            tg_id: int | None = None
            if len(parts) >= 3 and parts[2].strip():
                try:
                    tg_id = int(parts[2].strip())
                except ValueError:
                    tg_id = None
            if login and password:
                users[login.lower()] = (password, tg_id)
        return users

    @property
    def allow_dev_auth(self) -> bool:
        return self.dev_auth_bypass or (not self.telegram_bot_token.strip() and not self.static_users_map)

    @property
    def allowed_tg_id_set(self) -> set[int]:
        raw = self.allowed_telegram_ids.strip()
        if not raw:
            return set()
        result: set[int] = set()
        for part in raw.split(","):
            part = part.strip()
            if part:
                try:
                    result.add(int(part))
                except ValueError:
                    continue
        return result

    @property
    def resolved_db_path(self) -> Path:
        p = Path(self.db_path)
        if not p.is_absolute():
            p = (ROOT_DIR / p).resolve()
        p.parent.mkdir(parents=True, exist_ok=True)
        return p


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
