"""Turn arbitrary JSON pushed by other services into notifications."""

from __future__ import annotations

import json
from typing import Any, Optional

from jinja2 import StrictUndefined, Undefined
from jinja2.sandbox import SandboxedEnvironment

from .config import WebhookConfig
from .models import Notification

_env = SandboxedEnvironment(undefined=Undefined, autoescape=False)
_env.policies["json.dumps_kwargs"] = {"ensure_ascii": False, "sort_keys": False}
_strict = SandboxedEnvironment(undefined=StrictUndefined, autoescape=False)


class _Attr(dict):
    """Lets templates write body.booking.title as well as body['booking']['title']."""

    def __getattr__(self, item: str) -> Any:
        try:
            return self[item]
        except KeyError:
            raise AttributeError(item) from None


def _wrap(value: Any) -> Any:
    if isinstance(value, dict):
        return _Attr({k: _wrap(v) for k, v in value.items()})
    if isinstance(value, list):
        return [_wrap(v) for v in value]
    return value


def render(template: str, ctx: dict[str, Any]) -> str:
    return _env.from_string(template).render(**ctx).strip()


def build_context(body: Any, query: dict[str, str], headers: dict[str, str]) -> dict[str, Any]:
    return {"body": _wrap(body), "query": _wrap(query), "headers": _wrap(headers), "json": json}


def from_webhook(
    name: str, cfg: WebhookConfig, body: Any, query: dict[str, str], headers: dict[str, str]
) -> Optional[Notification]:
    ctx = build_context(body, query, headers)
    if cfg.when is not None:
        result = render(cfg.when, ctx)
        if result.lower() in ("", "false", "0", "none", "no"):
            return None
    return Notification(
        source=cfg.source or name,
        title=render(cfg.title, ctx),
        message=render(cfg.message, ctx),
        priority=cfg.priority,
        icon=cfg.icon,
        sound=cfg.sound,
        sticky=cfg.sticky,
        speak=cfg.speak,
        meta={"webhook": name},
    )


def check_template(template: str) -> None:
    """Raise if a template doesn't parse; used to validate config at start-up."""
    _strict.parse(template)
