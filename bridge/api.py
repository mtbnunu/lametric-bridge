"""HTTP API: send notifications, receive webhooks, dismiss alerts."""

from __future__ import annotations

import json
import secrets
from collections import defaultdict, deque
from typing import Any, Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel

from .android import from_android
from .models import Notification, Priority
from .webhooks import from_webhook

router = APIRouter()

# Raw bodies seen per webhook name, so you can write a template for a new service.
_captured: dict[str, deque[dict[str, Any]]] = defaultdict(lambda: deque(maxlen=10))


def _state(request: Request):
    """The live bridge; 503 until the first-run setup has been done in the web UI."""
    bridge = request.app.state.bridge
    if not bridge.configured:
        detail = bridge.error or "not set up yet: open the web UI"
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail)
    return bridge


async def _device(call):
    """Run a call to the clock, turning connection problems into a 502."""
    try:
        return await call
    except httpx.HTTPError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"LaMetric: {exc or type(exc).__name__}") from exc


async def require_token(request: Request, token: Optional[str] = Query(default=None)) -> None:
    expected = _state(request).cfg.server.token
    if not expected:
        return  # no token configured: open API (the start-up log warns about this)
    supplied = token or request.headers.get("x-bridge-token", "")
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        supplied = auth[7:].strip()
    if not supplied or not secrets.compare_digest(supplied.encode(), expected.encode()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "missing or wrong token")


class NotifyIn(BaseModel):
    """Body of POST /api/notify. Also accepts Home Assistant's notify.rest shape,
    where extra fields sit under ``data``."""

    message: str = ""
    title: str = ""
    source: str = "api"
    priority: Optional[Priority] = None
    icon: Optional[str] = None
    sound: Optional[str] = None
    sticky: Optional[bool] = None
    speak: Optional[bool] = None
    lifetime_s: Optional[int] = None
    sender: Optional[str] = None
    data: Optional[dict[str, Any]] = None


async def _body(request: Request) -> Any:
    raw = await request.body()
    if not raw:
        return {}
    # JSON first, whatever the content type says: many senders label JSON as a form.
    try:
        return json.loads(raw)
    except ValueError:
        pass
    if "form" in request.headers.get("content-type", ""):
        form = await request.form()
        return {k: v for k, v in form.items() if isinstance(v, str)}
    return {"text": raw.decode("utf-8", "replace")}


@router.get("/health")
async def health(request: Request) -> dict[str, Any]:
    bridge = request.app.state.bridge
    return {"ok": True, "configured": bridge.configured, "sources": bridge.running_sources()}


@router.post("/api/notify", dependencies=[Depends(require_token)])
async def notify(body: NotifyIn, request: Request) -> Notification:
    fields = body.model_dump(exclude={"data"}, exclude_none=True)
    for key, value in (body.data or {}).items():
        if key in NotifyIn.model_fields and key != "data" and value is not None:
            fields[key] = value
    if not fields.get("message") and not fields.get("title"):
        raise HTTPException(422, "message or title is required")
    return await _state(request).dispatcher.dispatch(Notification(**fields))


@router.post("/api/android", dependencies=[Depends(require_token)])
async def android(request: Request) -> dict[str, Any]:
    body = await _body(request)
    if not isinstance(body, dict):
        raise HTTPException(422, "expected a JSON object")
    _captured["android"].appendleft(body)
    n = from_android(body, _state(request).cfg.android)
    if n is None:
        return {"ignored": True, "reason": "app not listed in android.apps, or empty"}
    return (await _state(request).dispatcher.dispatch(n)).model_dump()


@router.post("/api/webhooks/{name}", dependencies=[Depends(require_token)])
async def webhook(name: str, request: Request) -> dict[str, Any]:
    body = await _body(request)
    query = {k: v for k, v in request.query_params.items() if k != "token"}
    headers = {k: v for k, v in request.headers.items() if k not in ("authorization", "x-bridge-token")}
    _captured[name].appendleft({"body": body, "query": query, "headers": headers})
    cfg = _state(request).cfg.webhooks.get(name)
    if cfg is None:
        # Not configured yet: keep the payload so you can look at it and write a template.
        return {"captured": True, "configured": False, "see": f"/api/webhooks/{name}/last"}
    n = from_webhook(name, cfg, body, query, headers)
    if n is None:
        return {"ignored": True, "reason": "'when' condition was false"}
    return (await _state(request).dispatcher.dispatch(n)).model_dump()


@router.get("/api/webhooks/{name}/last", dependencies=[Depends(require_token)])
async def webhook_last(name: str) -> list[dict[str, Any]]:
    return list(_captured.get(name, []))


@router.get("/api/history", dependencies=[Depends(require_token)])
async def history(request: Request, limit: int = 50) -> list[Notification]:
    return list(_state(request).history)[:limit]


@router.get("/api/device", dependencies=[Depends(require_token)])
async def device(request: Request) -> dict[str, Any]:
    return await _device(_state(request).lametric.info())


@router.get("/api/notifications", dependencies=[Depends(require_token)])
async def queue(request: Request) -> list[dict[str, Any]]:
    """What is waiting on the clock right now."""
    return await _device(_state(request).lametric.queue())


@router.delete("/api/notifications", dependencies=[Depends(require_token)])
async def dismiss_all(request: Request) -> dict[str, int]:
    return {"dismissed": await _device(_state(request).lametric.dismiss_all())}


@router.post("/api/dismiss", dependencies=[Depends(require_token)])
async def dismiss_all_post(request: Request) -> dict[str, int]:
    """Same as DELETE /api/notifications, for senders that can only POST."""
    return {"dismissed": await _device(_state(request).lametric.dismiss_all())}


@router.delete("/api/notifications/{notification_id}", dependencies=[Depends(require_token)])
async def dismiss(notification_id: str, request: Request) -> dict[str, bool]:
    return {"dismissed": await _device(_state(request).lametric.dismiss(notification_id))}
