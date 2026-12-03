"""Endpoints used by the web UI: setup, config editing and connection tests."""

from __future__ import annotations

import asyncio
import secrets
import zoneinfo
from datetime import datetime, timedelta
from typing import Any, Optional

import httpx
import yaml
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from . import __version__
from .config import CalendarFeed, ImapAccount, LaMetricConfig, TTSConfig, _expand
from .models import Notification
from .settings import MASK, SecretMissing, mask, unmask

router = APIRouter(prefix="/api/ui")

NOTIFICATION_SOUNDS = [
    "bicycle", "car", "cash", "cat", "dog", "dog2", "energy", "knock-knock", "letter_email",
    "lose1", "lose2", "negative1", "negative2", "negative3", "negative4", "negative5", "negative6",
    "notification", "notification2", "notification3", "notification4", "open_door",
    "positive1", "positive2", "positive3", "positive4", "positive5", "positive6",
    "statistic", "thunder", "water1", "water2", "win", "win2", "wind", "wind_short",
]
ALARM_SOUNDS = [f"alarm{i}" for i in range(1, 14)]


def _bridge(request: Request):
    return request.app.state.bridge


def _expected_token(bridge) -> Optional[str]:
    if bridge.cfg is not None:
        return bridge.cfg.server.token
    if bridge.raw is not None:  # config exists but is invalid: still let its owner in to fix it
        try:
            return _expand((bridge.raw.get("server") or {}).get("token", "")) or ""
        except ValueError:
            return ""
    return None  # not set up yet


async def require_admin(request: Request) -> None:
    expected = _expected_token(_bridge(request))
    if expected is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "not set up yet")
    if not expected:
        return
    auth = request.headers.get("authorization", "")
    supplied = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
    if not supplied or not secrets.compare_digest(supplied.encode(), expected.encode()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "wrong token")


admin = [Depends(require_admin)]


def _bad(exc: Exception) -> HTTPException:
    return HTTPException(422, str(exc))


async def _apply(request: Request, new_raw: dict[str, Any]) -> dict[str, Any]:
    bridge = _bridge(request)
    try:
        raw = unmask(new_raw, bridge.raw)
        await bridge.apply(raw)
    except (ValueError, SecretMissing) as exc:
        raise _bad(_pretty(exc)) from exc
    return {"config": mask(raw), "sources": bridge.running_sources()}


def _pretty(exc: Exception) -> Exception:
    """Shorten pydantic's validation errors to 'path: message' lines."""
    errors = getattr(exc, "errors", None)
    if callable(errors):
        try:
            lines = [".".join(str(p) for p in e["loc"]) + ": " + e["msg"] for e in errors()]
            return ValueError("\n".join(lines))
        except Exception:
            pass
    return exc


# ---- status & setup -------------------------------------------------------------------


@router.get("/status")
async def ui_status(request: Request) -> dict[str, Any]:
    bridge = _bridge(request)
    token = _expected_token(bridge)
    return {
        "version": __version__,
        "configured": bridge.configured,
        "needs_setup": token is None,
        "error": bridge.error,
        "auth_required": bool(token),
    }


class SetupIn(BaseModel):
    token: str = Field(min_length=8)
    timezone: str = "America/Vancouver"
    lametric_host: str
    lametric_api_key: str


@router.post("/setup")
async def setup(body: SetupIn, request: Request) -> dict[str, Any]:
    bridge = _bridge(request)
    if bridge.raw is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "already set up")
    raw = {
        "timezone": body.timezone,
        "lametric": {"host": body.lametric_host.strip(), "api_key": body.lametric_api_key.strip()},
        "server": {"token": body.token},
        "quiet_hours": {"enabled": False, "start": "23:00", "end": "07:00", "min_priority": "warning"},
        "sources": {"default": {"priority": "info", "sound": "", "lifetime_s": 3600}},
    }
    try:
        await bridge.apply(raw)
    except ValueError as exc:
        raise _bad(_pretty(exc)) from exc
    return {"ok": True}


# ---- config ----------------------------------------------------------------------------


@router.get("/config", dependencies=admin)
async def get_config(request: Request) -> dict[str, Any]:
    bridge = _bridge(request)
    return {"config": mask(bridge.raw or {}), "error": bridge.error, "sources": bridge.running_sources()}


class ConfigIn(BaseModel):
    config: dict[str, Any]


@router.put("/config", dependencies=admin)
async def put_config(body: ConfigIn, request: Request) -> dict[str, Any]:
    return await _apply(request, body.config)


@router.get("/yaml", dependencies=admin)
async def get_yaml(request: Request) -> dict[str, str]:
    raw = mask(_bridge(request).raw or {})
    return {"yaml": yaml.safe_dump(raw, sort_keys=False, allow_unicode=True)}


class YamlIn(BaseModel):
    yaml: str


@router.put("/yaml", dependencies=admin)
async def put_yaml(body: YamlIn, request: Request) -> dict[str, Any]:
    try:
        data = yaml.safe_load(body.yaml) or {}
    except yaml.YAMLError as exc:
        raise _bad(exc) from exc
    if not isinstance(data, dict):
        raise _bad(ValueError("the top level must be a mapping"))
    return await _apply(request, data)


@router.get("/meta", dependencies=admin)
async def meta() -> dict[str, Any]:
    return {
        "timezones": sorted(zoneinfo.available_timezones()),
        "sounds": {"notifications": NOTIFICATION_SOUNDS, "alarms": ALARM_SOUNDS},
        "mask": MASK,
    }


@router.get("/captured", dependencies=admin)
async def captured() -> dict[str, int]:
    from .api import _captured

    return {name: len(items) for name, items in _captured.items() if items}


# ---- connection tests (use the unsaved draft from the form) ---------------------------


class TestIn(BaseModel):
    config: dict[str, Any]
    index: int = 0


def _draft(request: Request, body: TestIn) -> dict[str, Any]:
    try:
        return _expand(unmask(body.config, _bridge(request).raw))
    except (ValueError, SecretMissing) as exc:
        raise _bad(exc) from exc


def _item(draft: dict[str, Any], key: str, index: int) -> dict[str, Any]:
    items = draft.get(key) or []
    if not 0 <= index < len(items):
        raise _bad(ValueError(f"{key}[{index}] doesn't exist"))
    return items[index]


@router.post("/test/lametric", dependencies=admin)
async def test_lametric(body: TestIn, request: Request) -> dict[str, Any]:
    from .lametric import LaMetricClient

    try:
        cfg = LaMetricConfig.model_validate(_draft(request, body).get("lametric") or {})
    except ValueError as exc:
        raise _bad(_pretty(exc)) from exc
    client = LaMetricClient(cfg)
    try:
        info = await client.info()
        await client.send(Notification(title="lametric-bridge", message="Connection works", sound="notifications:positive1"))
    except httpx.HTTPStatusError as exc:
        hint = " (check the API key)" if exc.response.status_code == 401 else ""
        raise _bad(ValueError(f"the clock answered {exc.response.status_code}{hint}")) from exc
    except httpx.HTTPError as exc:
        raise _bad(ValueError(f"can't reach {cfg.host}:{cfg.port}: {exc or type(exc).__name__}")) from exc
    finally:
        await client.close()
    return {"ok": True, "message": f"Connected to {info.get('name', 'LaMetric')} ({info.get('model', '?')}, OS {info.get('os_version', '?')}). A test alert was sent."}


@router.post("/test/imap", dependencies=admin)
async def test_imap(body: TestIn, request: Request) -> dict[str, Any]:
    from .sources.imap import ImapWatcher

    try:
        account = ImapAccount.model_validate(_item(_draft(request, body), "imap", body.index))
    except ValueError as exc:
        raise _bad(_pretty(exc)) from exc

    def check() -> int:
        client = ImapWatcher(account, lambda n: None)._connect()
        try:
            return int(client.folder_status(account.folder, ["MESSAGES"]).get(b"MESSAGES", 0))
        finally:
            client.logout()

    try:
        count = await asyncio.wait_for(asyncio.to_thread(check), timeout=30)
    except Exception as exc:
        raise _bad(ValueError(f"{account.host}: {exc or type(exc).__name__}")) from exc
    return {"ok": True, "message": f"Logged in. {account.folder} has {count} messages."}


@router.post("/test/calendar", dependencies=admin)
async def test_calendar(body: TestIn, request: Request) -> dict[str, Any]:
    import icalendar
    import recurring_ical_events

    try:
        feed = CalendarFeed.model_validate(_item(_draft(request, body), "calendars", body.index))
    except ValueError as exc:
        raise _bad(_pretty(exc)) from exc
    tz = zoneinfo.ZoneInfo(_bridge(request).cfg.timezone if _bridge(request).cfg else "UTC")
    try:
        async with httpx.AsyncClient(timeout=20, follow_redirects=True) as client:
            r = await client.get(feed.url)
            r.raise_for_status()
        cal = icalendar.Calendar.from_ical(r.content)
        now = datetime.now(tz)
        events = recurring_ical_events.of(cal).between(now, now + timedelta(days=7))
    except Exception as exc:
        raise _bad(ValueError(f"couldn't read the calendar: {exc or type(exc).__name__}")) from exc
    upcoming = sorted(events, key=lambda e: str(e.get("DTSTART").dt))[:3]
    names = ", ".join(str(e.get("SUMMARY", "?")) for e in upcoming)
    return {"ok": True, "message": f"{len(events)} events in the next 7 days" + (f": {names}…" if names else ".")}


@router.post("/test/tts", dependencies=admin)
async def test_tts(body: TestIn, request: Request) -> dict[str, Any]:
    try:
        cfg = TTSConfig.model_validate({**(_draft(request, body).get("tts") or {}), "enabled": True})
    except ValueError as exc:
        raise _bad(_pretty(exc)) from exc
    if not (cfg.ha_url and cfg.ha_token and cfg.tts_entity and cfg.media_player):
        raise _bad(ValueError("fill in the Home Assistant URL, token, TTS entity and media player"))
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.post(
                cfg.ha_url.rstrip("/") + "/api/services/tts/speak",
                headers={"Authorization": f"Bearer {cfg.ha_token}"},
                json={"entity_id": cfg.tts_entity, "media_player_entity_id": cfg.media_player, "message": "This is a test from the LaMetric bridge."},
            )
            r.raise_for_status()
    except httpx.HTTPError as exc:
        raise _bad(ValueError(f"Home Assistant: {exc or type(exc).__name__}")) from exc
    return {"ok": True, "message": "Home Assistant accepted the request. You should hear it now."}
