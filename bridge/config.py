"""Configuration: a YAML file with ${ENV_VAR} substitution for secrets."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Literal, Optional

import yaml
from pydantic import BaseModel, Field

from .models import Priority


class LaMetricConfig(BaseModel):
    host: str
    api_key: str
    port: int = 8080
    https: bool = False  # port 4343 with the device's self-signed certificate
    timeout_s: float = 5.0
    max_text: int = 140  # longer text is cut with an ellipsis
    title_frame: bool = True  # show the title and the message as two frames


class ServerConfig(BaseModel):
    # Required on every API call (Authorization: Bearer, X-Bridge-Token, or ?token=).
    token: str = ""
    history_size: int = 200
    dedup_seconds: int = 60


class QuietHours(BaseModel):
    enabled: bool = False
    start: str = "23:00"
    end: str = "07:00"
    # During quiet hours: no sound, and anything below this priority is held back.
    min_priority: Priority = "warning"


class SourceDefaults(BaseModel):
    priority: Optional[Priority] = None
    icon: Optional[str] = None
    sound: Optional[str] = None
    sticky: Optional[bool] = None
    speak: Optional[bool] = None
    lifetime_s: Optional[int] = None
    label: Optional[str] = None  # prefix shown before the title, e.g. "Gmail"


class RuleMatch(BaseModel):
    """Every field given must match. Text fields are case-insensitive regexes."""

    source: Optional[str] = None
    app: Optional[str] = None
    sender: Optional[str] = None
    title: Optional[str] = None
    message: Optional[str] = None


class RuleSet(BaseModel):
    source: Optional[str] = None
    title: Optional[str] = None  # template: {title}, {message}, {sender}, {source}, {app}, {match[1]}
    message: Optional[str] = None
    priority: Optional[Priority] = None
    icon: Optional[str] = None
    sound: Optional[str] = None
    sticky: Optional[bool] = None
    speak: Optional[bool] = None
    lifetime_s: Optional[int] = None


class Rule(BaseModel):
    name: str = ""
    match: RuleMatch = Field(default_factory=RuleMatch)
    set: RuleSet = Field(default_factory=RuleSet)
    drop: bool = False
    stop: bool = False  # don't evaluate later rules after this one matches


class TTSConfig(BaseModel):
    enabled: bool = False
    # Home Assistant does the speaking: tts.speak on a TTS entity to a media player.
    ha_url: str = ""
    ha_token: str = ""
    tts_entity: str = ""  # e.g. tts.piper or tts.google_translate_en_com
    media_player: str = ""  # e.g. media_player.kitchen_speaker
    template: str = "{label} {title}. {message}"
    max_chars: int = 300


class ImapAccount(BaseModel):
    name: str
    host: str
    port: int = 993
    username: str
    password: str
    tls: Literal["ssl", "starttls", "none"] = "ssl"
    verify_tls: bool = True  # Proton Mail Bridge uses a self-signed certificate
    folder: str = "INBOX"
    source: str = "email"
    mode: Literal["idle", "poll"] = "idle"
    poll_seconds: int = 60
    preview: Literal["subject", "body", "both"] = "both"
    preview_chars: int = 120


class CalendarFeed(BaseModel):
    name: str
    url: str  # ICS / iCal link (Google: "Secret address in iCal format")
    source: str = "calendar"
    lead_minutes: list[int] = Field(default_factory=lambda: [10])
    refresh_seconds: int = 300
    include_all_day: bool = False


class DiscordConfig(BaseModel):
    enabled: bool = False
    token: str = ""
    source: str = "discord"
    dms: bool = True  # direct messages sent to the bot
    channels: list[int] = Field(default_factory=list)  # empty = every channel the bot can read
    mentions_only: bool = False  # in channels, only messages that mention the bot or you
    user_id: Optional[int] = None  # your own Discord user id, for mentions_only
    ignore_bots: bool = True


class AndroidConfig(BaseModel):
    # Android package name -> source name, e.g. com.instagram.android: instagram
    apps: dict[str, str] = Field(default_factory=dict)
    # Drop notifications from packages that aren't listed in `apps`.
    only_listed: bool = True


class WebhookConfig(BaseModel):
    """A named endpoint at POST /api/webhooks/<name> for services that push JSON.

    title/message are Jinja2 templates over the request: {{ body }}, {{ query }}, {{ headers }}.
    """

    source: Optional[str] = None
    title: str = "{{ body.title | default('') }}"
    message: str = "{{ body.message | default(body | tojson) }}"
    priority: Optional[Priority] = None
    icon: Optional[str] = None
    sound: Optional[str] = None
    sticky: Optional[bool] = None
    speak: Optional[bool] = None
    # Optional Jinja2 expression; when it renders empty/false the call is ignored.
    when: Optional[str] = None


class Config(BaseModel):
    timezone: str = Field(default_factory=lambda: os.environ.get("TZ", "UTC"))
    lametric: LaMetricConfig
    server: ServerConfig = Field(default_factory=ServerConfig)
    quiet_hours: QuietHours = Field(default_factory=QuietHours)
    sources: dict[str, SourceDefaults] = Field(default_factory=dict)
    rules: list[Rule] = Field(default_factory=list)
    tts: TTSConfig = Field(default_factory=TTSConfig)
    imap: list[ImapAccount] = Field(default_factory=list)
    calendars: list[CalendarFeed] = Field(default_factory=list)
    discord: DiscordConfig = Field(default_factory=DiscordConfig)
    android: AndroidConfig = Field(default_factory=AndroidConfig)
    webhooks: dict[str, WebhookConfig] = Field(default_factory=dict)


_ENV = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")


def _expand(value: Any) -> Any:
    if isinstance(value, str):
        def sub(m: re.Match[str]) -> str:
            name, default = m.group(1), m.group(2)
            if name in os.environ:
                return os.environ[name]
            if default is not None:
                return default
            raise ValueError(f"environment variable {name} is not set (used in config)")

        return _ENV.sub(sub, value)
    if isinstance(value, dict):
        return {k: _expand(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_expand(v) for v in value]
    return value


def parse_config(data: dict[str, Any]) -> Config:
    return Config.model_validate(_expand(data or {}))


def load_config(path: str | os.PathLike[str]) -> Config:
    with Path(path).open(encoding="utf-8") as fh:
        return parse_config(yaml.safe_load(fh))
