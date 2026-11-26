from __future__ import annotations

import logging
import httpx

logger = logging.getLogger(__name__)


class TelegramNotifier:
    def __init__(self, bot_token: str) -> None:
        self._bot_token = bot_token.strip()
        self._client: httpx.AsyncClient | None = None

    @property
    def is_configured(self) -> bool:
        return bool(self._bot_token)

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=10.0)
        return self._client

    async def send_message_detailed(self, chat_id: int | None, text: str) -> tuple[bool, str]:
        if not self._bot_token:
            return False, "TELEGRAM_BOT_TOKEN не задан в .env"
        if not chat_id:
            return False, "Telegram Chat ID не привязан к пользователю"

        url = f"https://api.telegram.org/bot{self._bot_token}/sendMessage"
        payload = {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        try:
            client = await self._get_client()
            resp = await client.post(url, json=payload)
            if resp.status_code != 200:
                desc = resp.text
                try:
                    desc = str(resp.json().get("description") or desc)
                except Exception:
                    pass
                logger.warning("Telegram sendMessage failed (%s): %s", resp.status_code, desc)
                return False, f"Telegram API ({resp.status_code}): {desc}"
            return True, "Отправлено в Telegram"
        except Exception as exc:
            logger.warning("Telegram sendMessage error: %s", exc)
            return False, f"Ошибка сети: {exc}"

    async def send_message(self, chat_id: int | None, text: str) -> bool:
        ok, detail = await self.send_message_detailed(chat_id, text)
        if not ok and (not self._bot_token or not chat_id):
            logger.info("[TG SKIP -> chat=%s (%s)] %s", chat_id, detail, text)
        return ok

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None
