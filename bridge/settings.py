"""Reading and writing the config file for the web UI.

The UI edits the *raw* config (before ${ENV} substitution), so env references
survive a round trip. Secrets are never sent to the browser: they're replaced by
MASK, and a MASK sent back means "keep what's stored".
"""

from __future__ import annotations

import copy
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Iterator, Optional

import yaml

MASK = "********"

# Paths to secret values. "*" = every item of a list.
SECRET_PATHS: list[tuple[str, ...]] = [
    ("lametric", "api_key"),
    ("server", "token"),
    ("tts", "ha_token"),
    ("imap", "*", "password"),
    ("discord", "token"),
    ("calendars", "*", "url"),  # a calendar's secret iCal address is a credential
]

_ENV_ONLY = re.compile(r"\$\{[A-Za-z_][A-Za-z0-9_]*(:-[^}]*)?\}")
_JS_SAFE = 2**53 - 1


class SecretMissing(ValueError):
    pass


def read_raw(path: Path) -> Optional[dict[str, Any]]:
    if not path.exists():
        return None
    with path.open(encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    return data if isinstance(data, dict) else {}


def write_raw(path: Path, raw: dict[str, Any]) -> None:
    """Write atomically and readable only by the owner (the file holds secrets)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "# Managed by the lametric-bridge web UI. Hand edits are kept, comments are not.\n"
    text += yaml.safe_dump(raw, sort_keys=False, allow_unicode=True, default_flow_style=False)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".config-", suffix=".yaml")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _walk(node: Any, path: tuple[str, ...], trail: tuple = ()) -> Iterator[tuple[Any, Any, tuple]]:
    """Yield (container, key, trail) for every location matching path."""
    if not path:
        return
    head, rest = path[0], path[1:]
    if head == "*":
        if isinstance(node, list):
            for i, item in enumerate(node):
                if rest:
                    yield from _walk(item, rest, trail + (i,))
                else:
                    yield node, i, trail + (i,)
        return
    if not isinstance(node, dict) or head not in node:
        return
    if rest:
        yield from _walk(node[head], rest, trail + (head,))
    else:
        yield node, head, trail + (head,)


def _is_secret_value(value: Any) -> bool:
    return isinstance(value, str) and value != "" and not _ENV_ONLY.fullmatch(value)


def _js_safe(node: Any) -> Any:
    """Big ints (Discord ids) would lose precision in JavaScript: send them as strings."""
    if isinstance(node, dict):
        return {k: _js_safe(v) for k, v in node.items()}
    if isinstance(node, list):
        return [_js_safe(v) for v in node]
    if isinstance(node, int) and not isinstance(node, bool) and abs(node) > _JS_SAFE:
        return str(node)
    return node


def mask(raw: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(raw)
    for path in SECRET_PATHS:
        for container, key, _ in _walk(out, path):
            if _is_secret_value(container[key]):
                container[key] = MASK
    return _js_safe(out)


def _old_value(old: dict[str, Any], new: dict[str, Any], trail: tuple) -> Any:
    """Find the stored value for a masked field. List items are matched by `name`."""
    o, n = old, new
    for step in trail:
        if isinstance(step, int):
            item = n[step] if isinstance(n, list) and step < len(n) else None
            name = item.get("name") if isinstance(item, dict) else None
            candidates = o if isinstance(o, list) else []
            match = next((c for c in candidates if isinstance(c, dict) and name and c.get("name") == name), None)
            if match is None and step < len(candidates):
                match = candidates[step]
            o, n = match, item
        else:
            o = o.get(step) if isinstance(o, dict) else None
            n = n.get(step) if isinstance(n, dict) else None
        if o is None:
            return None
    return o


def unmask(new: dict[str, Any], old: Optional[dict[str, Any]]) -> dict[str, Any]:
    """Put stored secrets back where the browser sent MASK."""
    out = copy.deepcopy(new)
    for path in SECRET_PATHS:
        for container, key, trail in list(_walk(out, path)):
            if container[key] != MASK:
                continue
            value = _old_value(old or {}, out, trail)
            if not isinstance(value, str) or value == MASK:
                where = ".".join(str(t) for t in trail)
                raise SecretMissing(f"{where}: no stored value, please enter it again")
            container[key] = value
    return out


def strip_nulls(node: Any) -> Any:
    """Drop null values so model defaults apply. Empty strings are kept ("" = silent sound)."""
    if isinstance(node, dict):
        return {k: strip_nulls(v) for k, v in node.items() if v is not None}
    if isinstance(node, list):
        return [strip_nulls(v) for v in node if v is not None]
    return node
