from __future__ import annotations

from typing import Any, Optional

import pytest

from bridge.config import parse_config
from bridge.models import Notification


class FakeLaMetric:
    def __init__(self) -> None:
        self.sent: list[Notification] = []
        self.queue_items: list[dict[str, Any]] = []
        self.fail = False

    async def send(self, n: Notification) -> Optional[str]:
        if self.fail:
            raise ConnectionError("device offline")
        self.sent.append(n)
        self.queue_items.append({"id": str(len(self.sent))})
        return str(len(self.sent))

    async def queue(self) -> list[dict[str, Any]]:
        return list(self.queue_items)

    async def dismiss(self, notification_id: str) -> bool:
        before = len(self.queue_items)
        self.queue_items = [q for q in self.queue_items if q["id"] != notification_id]
        return len(self.queue_items) < before

    async def dismiss_all(self) -> int:
        count = len(self.queue_items)
        self.queue_items = []
        return count

    async def info(self) -> dict[str, Any]:
        return {"name": "fake"}


BASE = {
    "timezone": "America/Vancouver",
    "lametric": {"host": "127.0.0.1", "api_key": "k"},
    "server": {"token": "secret", "dedup_seconds": 60},
}


@pytest.fixture
def make_config():
    def make(**extra):
        data = {**BASE, **extra}
        return parse_config(data)

    return make


@pytest.fixture
def fake_lametric():
    return FakeLaMetric()
