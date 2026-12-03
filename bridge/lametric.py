"""Client for the LaMetric Time local Device API (v2)."""

from __future__ import annotations

import logging
from typing import Any, Optional

import httpx

from .config import LaMetricConfig
from .models import Notification

log = logging.getLogger(__name__)


def truncate(text: str, limit: int) -> str:
    text = " ".join(text.split())  # the display is one line; collapse whitespace
    if len(text) <= limit:
        return text
    return text[: max(limit - 1, 0)].rstrip() + "…"


def build_payload(n: Notification, cfg: LaMetricConfig) -> dict[str, Any]:
    """Turn a Notification into the JSON body the device expects."""
    icon = n.icon or None
    title = truncate(n.title, cfg.max_text)
    message = truncate(n.message, cfg.max_text)

    frames: list[dict[str, Any]] = []
    if cfg.title_frame and title and message:
        frames.append({"icon": icon, "text": title})
        frames.append({"icon": icon, "text": message})
    else:
        text = message or title or " "
        if not cfg.title_frame and title and message:
            text = truncate(f"{n.title}: {n.message}", cfg.max_text)
        frames.append({"icon": icon, "text": text})
    for f in frames:
        if f["icon"] is None:
            del f["icon"]

    model: dict[str, Any] = {
        "frames": frames,
        # cycles 0 = repeat until the button is pressed
        "cycles": 0 if n.sticky else 1,
    }
    if n.sound:
        category, _, sound_id = n.sound.partition(":")
        if not sound_id:
            category, sound_id = "notifications", category
        model["sound"] = {"category": category, "id": sound_id, "repeat": 1}

    priority = n.priority or "info"
    payload: dict[str, Any] = {
        "priority": priority,
        "icon_type": {"info": "info", "warning": "alert", "critical": "alert"}[priority],
        "model": model,
    }
    if n.lifetime_s:
        payload["lifeTime"] = int(n.lifetime_s * 1000)
    return payload


class LaMetricClient:
    def __init__(self, cfg: LaMetricConfig, transport: Optional[httpx.AsyncBaseTransport] = None):
        self.cfg = cfg
        scheme = "https" if cfg.https else "http"
        self._client = httpx.AsyncClient(
            base_url=f"{scheme}://{cfg.host}:{cfg.port}/api/v2",
            auth=("dev", cfg.api_key),
            timeout=cfg.timeout_s,
            verify=False if cfg.https else True,  # the device's certificate is self-signed
            transport=transport,
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def info(self) -> dict[str, Any]:
        r = await self._client.get("/device")
        r.raise_for_status()
        return r.json()

    async def send(self, n: Notification) -> Optional[str]:
        r = await self._client.post("/device/notifications", json=build_payload(n, self.cfg))
        r.raise_for_status()
        return str(r.json().get("success", {}).get("id", "")) or None

    async def queue(self) -> list[dict[str, Any]]:
        r = await self._client.get("/device/notifications")
        r.raise_for_status()
        return r.json()

    async def dismiss(self, notification_id: str) -> bool:
        r = await self._client.delete(f"/device/notifications/{notification_id}")
        if r.status_code == 404:
            return False
        r.raise_for_status()
        return True

    async def dismiss_all(self) -> int:
        count = 0
        for item in await self.queue():
            if await self.dismiss(str(item.get("id"))):
                count += 1
        return count
