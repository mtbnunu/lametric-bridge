"""The pipeline every notification goes through on its way to the clock."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from collections import deque
from datetime import datetime, time as dtime
from typing import Optional, Protocol
from zoneinfo import ZoneInfo

from .config import Config
from .models import Notification
from .rules import apply_defaults, apply_rules

log = logging.getLogger(__name__)

_RANK = {"info": 0, "warning": 1, "critical": 2}


class Sender(Protocol):
    async def send(self, n: Notification) -> Optional[str]: ...


class TTS(Protocol):
    async def speak(self, n: Notification) -> None: ...


def _parse_hhmm(value: str) -> dtime:
    h, m = value.split(":")
    return dtime(int(h), int(m))


def in_quiet_hours(now: datetime, start: str, end: str) -> bool:
    s, e, t = _parse_hhmm(start), _parse_hhmm(end), now.time()
    if s == e:
        return False
    if s < e:
        return s <= t < e
    return t >= s or t < e  # window crosses midnight


class Dispatcher:
    def __init__(self, cfg: Config, sender: Sender, tts: Optional[TTS] = None):
        self.cfg = cfg
        self.sender = sender
        self.tts = tts
        self.history: deque[Notification] = deque(maxlen=cfg.server.history_size)
        self._recent: dict[str, float] = {}
        self._lock = asyncio.Lock()

    def _now(self) -> datetime:
        return datetime.now(ZoneInfo(self.cfg.timezone))

    def _is_duplicate(self, n: Notification) -> bool:
        window = self.cfg.server.dedup_seconds
        if window <= 0:
            return False
        key = hashlib.sha1(f"{n.source}\0{n.title}\0{n.message}".encode()).hexdigest()
        now = time.monotonic()
        self._recent = {k: t for k, t in self._recent.items() if now - t < window}
        if key in self._recent:
            return True
        self._recent[key] = now
        return False

    def prepare(self, n: Notification) -> Notification:
        """Defaults, rules, de-duplication and quiet hours. Doesn't send anything."""
        apply_defaults(n, self.cfg.sources)
        apply_rules(n, self.cfg.rules)
        if n.dropped_reason:
            return n
        # A rule may have moved it to another source: pick up that source's defaults too.
        apply_defaults(n, self.cfg.sources)
        if n.meta.get("label") and n.title and not n.meta.get("label_applied"):
            n.title = f"{n.meta['label']}: {n.title}"
            n.meta["label_applied"] = True
        elif n.meta.get("label") and not n.title:
            n.title = n.meta["label"]
        n.priority = n.priority or "info"

        if self._is_duplicate(n):
            n.dropped_reason = "duplicate"
            return n

        q = self.cfg.quiet_hours
        if q.enabled and in_quiet_hours(self._now(), q.start, q.end):
            n.meta["quiet"] = True
            if _RANK[n.priority] < _RANK[q.min_priority]:
                n.dropped_reason = "quiet hours"
                return n
            if n.priority != "critical":
                n.sound = ""
                n.speak = False
        return n

    async def dispatch(self, n: Notification) -> Notification:
        async with self._lock:
            self.prepare(n)
            self.history.appendleft(n)
        if n.dropped_reason:
            log.info("dropped %s/%s (%s)", n.source, n.id, n.dropped_reason)
            return n
        try:
            n.lametric_id = await self.sender.send(n)
            n.delivered = True
            log.info("sent %s/%s to LaMetric: %s", n.source, n.id, n.title or n.message)
        except Exception as exc:  # the device may be offline; keep running
            n.meta["error"] = str(exc)
            log.warning("could not send %s/%s to LaMetric: %s", n.source, n.id, exc)
        if n.speak and self.tts:
            asyncio.create_task(self.tts.speak(n))
        return n
