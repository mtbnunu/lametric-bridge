"""Upcoming-event alerts from any ICS (iCal) calendar link."""

from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timedelta
from typing import Awaitable, Callable, Iterable
from zoneinfo import ZoneInfo

import httpx
import icalendar
import recurring_ical_events

from ..config import CalendarFeed
from ..models import Notification

log = logging.getLogger(__name__)

CHECK_SECONDS = 30


def _as_datetime(value, tz: ZoneInfo) -> tuple[datetime, bool]:
    if isinstance(value, datetime):
        return (value if value.tzinfo else value.replace(tzinfo=tz)), False
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=tz), True
    raise TypeError(value)


def due_alerts(
    ics: bytes, feed: CalendarFeed, tz: ZoneInfo, since: datetime, until: datetime
) -> Iterable[tuple[str, Notification]]:
    """Alerts whose fire time (start - lead) falls in (since, until]."""
    cal = icalendar.Calendar.from_ical(ics)
    horizon = until + timedelta(minutes=max(feed.lead_minutes or [0]) + 1)
    for event in recurring_ical_events.of(cal).between(since - timedelta(days=1), horizon):
        start, all_day = _as_datetime(event.get("DTSTART").dt, tz)
        if all_day and not feed.include_all_day:
            continue
        if str(event.get("STATUS", "")).upper() == "CANCELLED":
            continue
        summary = str(event.get("SUMMARY", "")) or "(untitled event)"
        location = str(event.get("LOCATION", "") or "")
        for lead in feed.lead_minutes:
            fire = start - timedelta(minutes=lead)
            if not (since < fire <= until):
                continue
            local = start.astimezone(tz)
            when = "now" if lead == 0 else (f"in {lead} min" if lead < 60 else local.strftime("at %H:%M"))
            if all_day:
                when = "today"
            message = f"{when}" + (f" · {location}" if location else "")
            key = f"{feed.name}|{event.get('UID')}|{start.isoformat()}|{lead}"
            yield key, Notification(
                source=feed.source,
                title=summary,
                message=message,
                meta={"calendar": feed.name, "start": start.isoformat(), "lead_minutes": lead},
            )


class CalendarWatcher:
    def __init__(self, feed: CalendarFeed, tz: ZoneInfo, emit: Callable[[Notification], Awaitable]):
        self.feed = feed
        self.tz = tz
        self.emit = emit
        self._sent: dict[str, datetime] = {}

    async def run(self) -> None:
        ics: bytes | None = None
        fetched_at = datetime.min.replace(tzinfo=self.tz)
        last_check = datetime.now(self.tz)
        async with httpx.AsyncClient(timeout=30, follow_redirects=True) as client:
            while True:
                now = datetime.now(self.tz)
                if ics is None or (now - fetched_at).total_seconds() >= self.feed.refresh_seconds:
                    try:
                        r = await client.get(self.feed.url)
                        r.raise_for_status()
                        ics, fetched_at = r.content, now
                    except httpx.HTTPError as exc:
                        log.warning("[calendar %s] fetch failed: %s", self.feed.name, exc)
                if ics is not None:
                    try:
                        for key, n in due_alerts(ics, self.feed, self.tz, last_check, now):
                            if key not in self._sent:
                                self._sent[key] = now
                                await self.emit(n)
                    except Exception:
                        log.exception("[calendar %s] could not read the calendar", self.feed.name)
                    last_check = now
                    cutoff = now - timedelta(days=2)
                    self._sent = {k: t for k, t in self._sent.items() if t > cutoff}
                await asyncio.sleep(CHECK_SECONDS)
