"""Core data types shared by every part of the bridge."""

from __future__ import annotations

import time
import uuid
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

Priority = Literal["info", "warning", "critical"]


class Notification(BaseModel):
    """One alert, produced by a source and consumed by the dispatcher.

    Fields left as ``None`` are filled from the per-source defaults and then
    from the rules, so a source only has to say what it knows.
    """

    id: str = Field(default_factory=lambda: uuid.uuid4().hex[:12])
    created: float = Field(default_factory=time.time)

    source: str = "api"
    title: str = ""
    message: str = ""

    # Who/what produced it. Rules can match on these.
    app: Optional[str] = None  # Android package name
    sender: Optional[str] = None  # email address, Discord user, etc.

    # Presentation. None = "use the default".
    priority: Optional[Priority] = None
    icon: Optional[str] = None  # LaMetric icon id, e.g. "i123" or "a456"
    sound: Optional[str] = None  # "category:id", e.g. "notifications:cash"; "" = silent
    sticky: Optional[bool] = None  # stay on screen until the button is pressed
    speak: Optional[bool] = None  # read aloud through text-to-speech
    lifetime_s: Optional[int] = None  # how long the device keeps it queued

    meta: dict[str, Any] = Field(default_factory=dict)

    # Filled in by the dispatcher.
    delivered: bool = False
    dropped_reason: Optional[str] = None
    lametric_id: Optional[str] = None
