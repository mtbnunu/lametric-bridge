"""Per-source defaults and user rules: filter, rename, re-prioritise."""

from __future__ import annotations

import re
from typing import Optional

from .config import Rule, SourceDefaults
from .models import Notification

_FIELDS = ("priority", "icon", "sound", "sticky", "speak", "lifetime_s")


class _SafeDict(dict):
    def __missing__(self, key: str) -> str:
        return ""


def _render(template: str, n: Notification, match: Optional[re.Match[str]]) -> str:
    groups = {}
    if match:
        # str.format turns {match[1]} into an int lookup, so store int keys
        groups = {i: g or "" for i, g in enumerate([match.group(0), *match.groups()])}
        groups.update({k: v or "" for k, v in match.groupdict().items()})
    ctx = _SafeDict(
        title=n.title,
        message=n.message,
        sender=n.sender or "",
        source=n.source,
        app=n.app or "",
        match=_SafeDict(groups),
    )
    try:
        return template.format_map(ctx)
    except (KeyError, IndexError, ValueError, AttributeError):
        return template


def _matches(rule: Rule, n: Notification) -> tuple[bool, Optional[re.Match[str]]]:
    last: Optional[re.Match[str]] = None
    m = rule.match
    if m.source is not None and not re.fullmatch(m.source, n.source, re.I):
        return False, None
    for field in ("app", "sender", "title", "message"):
        pattern = getattr(m, field)
        if pattern is None:
            continue
        found = re.search(pattern, getattr(n, field) or "", re.I | re.S)
        if not found:
            return False, None
        last = found
    return True, last


def apply_rules(n: Notification, rules: list[Rule]) -> Notification:
    """Apply rules in order. Sets ``dropped_reason`` when a rule drops it."""
    for rule in rules:
        ok, match = _matches(rule, n)
        if not ok:
            continue
        if rule.drop:
            n.dropped_reason = f"rule {rule.name or '(unnamed)'}"
            return n
        s = rule.set
        if s.source:
            n.source = s.source
        if s.title is not None:
            n.title = _render(s.title, n, match)
        if s.message is not None:
            n.message = _render(s.message, n, match)
        for field in _FIELDS:
            value = getattr(s, field)
            if value is not None:
                setattr(n, field, value)
        if rule.stop:
            break
    return n


def apply_defaults(n: Notification, defaults: dict[str, SourceDefaults]) -> Notification:
    """Fill fields the source left unset from ``sources.<name>``, then ``sources.default``."""
    label = None
    for key in (n.source, "default"):
        d = defaults.get(key)
        if not d:
            continue
        for field in _FIELDS:
            if getattr(n, field) is None and getattr(d, field) is not None:
                setattr(n, field, getattr(d, field))
        label = label or d.label
    if label:
        n.meta["label"] = label  # re-evaluated if a rule moves it to another source
    return n
