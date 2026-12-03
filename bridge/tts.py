"""Read alerts aloud through Home Assistant's tts.speak service."""

from __future__ import annotations

import logging

import httpx

from .config import TTSConfig
from .lametric import truncate
from .models import Notification

log = logging.getLogger(__name__)


class _SafeDict(dict):
    def __missing__(self, key: str) -> str:
        return ""


def speech_text(n: Notification, cfg: TTSConfig) -> str:
    text = cfg.template.format_map(
        _SafeDict(
            label=n.meta.get("label", ""),
            title=n.title,
            message=n.message,
            sender=n.sender or "",
            source=n.source,
        )
    )
    return truncate(text.strip(" ."), cfg.max_chars)


class Speaker:
    def __init__(self, cfg: TTSConfig, transport: httpx.AsyncBaseTransport | None = None):
        self.cfg = cfg
        self._client = httpx.AsyncClient(timeout=10, transport=transport)

    @property
    def ready(self) -> bool:
        c = self.cfg
        return c.enabled and bool(c.ha_url and c.ha_token and c.tts_entity and c.media_player)

    async def close(self) -> None:
        await self._client.aclose()

    async def speak(self, n: Notification) -> None:
        if not self.ready:
            return
        url = self.cfg.ha_url.rstrip("/") + "/api/services/tts/speak"
        body = {
            "entity_id": self.cfg.tts_entity,
            "media_player_entity_id": self.cfg.media_player,
            "message": speech_text(n, self.cfg),
        }
        try:
            r = await self._client.post(
                url, json=body, headers={"Authorization": f"Bearer {self.cfg.ha_token}"}
            )
            r.raise_for_status()
        except httpx.HTTPError as exc:
            log.warning("text-to-speech through Home Assistant failed: %s", exc)
