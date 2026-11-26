from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from typing import Any

from fastapi import HTTPException, Request, status

from .config import Settings

SESSION_COOKIE_NAME = "spread_session"
SESSION_TTL_SECONDS = 30 * 24 * 3600


def verify_telegram_login(data: dict[str, Any], bot_token: str, max_age_sec: int = 86400) -> bool:
    """Verify Telegram Login Widget HMAC-SHA256 signature."""
    if not bot_token:
        return False
    received_hash = str(data.get("hash", "")).strip()
    if not received_hash:
        return False

    try:
        auth_date = int(data.get("auth_date", 0))
    except (TypeError, ValueError):
        return False

    now = int(time.time())
    if auth_date <= 0 or abs(now - auth_date) > max_age_sec:
        return False

    pairs: list[str] = []
    for key in sorted(data.keys()):
        if key == "hash":
            continue
        val = data[key]
        if val is None or val == "":
            continue
        pairs.append(f"{key}={val}")

    data_check_string = "\n".join(pairs).encode("utf-8")
    secret_key = hashlib.sha256(bot_token.encode("utf-8")).digest()
    expected_hash = hmac.new(secret_key, data_check_string, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected_hash, received_hash)


def create_session_token(user_id: str, secret: str) -> str:
    payload = {"uid": user_id, "exp": int(time.time()) + SESSION_TTL_SECONDS}
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    b64 = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    sig = hmac.new(secret.encode("utf-8"), b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{b64}.{sig}"


def verify_session_token(token: str | None, secret: str) -> str | None:
    if not token or "." not in token:
        return None
    b64, sig = token.split(".", 1)
    expected = hmac.new(secret.encode("utf-8"), b64.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, sig):
        return None
    padding = "=" * (-len(b64) % 4)
    try:
        raw = base64.urlsafe_b64decode(b64 + padding)
        payload = json.loads(raw.decode("utf-8"))
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        uid = payload.get("uid")
        return str(uid) if uid else None
    except Exception:
        return None


def get_current_user_id(request: Request, settings: Settings) -> str:
    token = request.cookies.get(SESSION_COOKIE_NAME)
    user_id = verify_session_token(token, settings.session_secret)
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
        )
    return user_id
