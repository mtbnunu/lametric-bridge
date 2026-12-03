"""Notifications forwarded from an Android phone.

Two senders are supported, and both post JSON to /api/android:

* Home Assistant Companion app: an automation on the phone's "Last notification"
  sensor forwards its attributes (``package``, ``android.title``, ``android.text``,
  ``android.bigText``...).
* MacroDroid / Tasker: an HTTP request with ``app``, ``title`` and ``text``.
"""

from __future__ import annotations

from typing import Any, Optional

from .config import AndroidConfig
from .models import Notification

_APP_KEYS = ("app", "package", "package_name", "pkg")
_TITLE_KEYS = ("title", "android.title", "android.title.big", "notification_title")
_TEXT_KEYS = ("android.bigText", "text", "message", "android.text", "notification_text")


def _first(body: dict[str, Any], keys: tuple[str, ...]) -> str:
    for key in keys:
        value = body.get(key)
        if value not in (None, "", "None", "null"):
            return str(value)
    return ""


def from_android(body: dict[str, Any], cfg: AndroidConfig) -> Optional[Notification]:
    # The HA Companion sensor nests its attributes when posted as a whole state object.
    if isinstance(body.get("attributes"), dict):
        body = {**body["attributes"], **{k: v for k, v in body.items() if k != "attributes"}}

    app = _first(body, _APP_KEYS)
    source = cfg.apps.get(app)
    if source is None:
        if cfg.only_listed:
            return None
        source = app.rsplit(".", 1)[-1] if app else "android"

    title = _first(body, _TITLE_KEYS)
    text = _first(body, _TEXT_KEYS)
    if not title and not text:
        return None
    return Notification(
        source=source,
        app=app or None,
        title=title,
        message=text,
        sender=title or None,
        meta={"via": "android"},
    )
