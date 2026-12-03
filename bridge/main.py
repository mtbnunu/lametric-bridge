"""Application entry point: the Bridge holds the live config and everything built from it."""

from __future__ import annotations

import asyncio
import logging
import os
import re
import threading
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Callable, Optional
from zoneinfo import ZoneInfo

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from . import __version__
from .api import router
from .config import Config, parse_config
from .dispatcher import Dispatcher
from .lametric import LaMetricClient
from .models import Notification
from .settings import read_raw, strip_nulls, write_raw
from .tts import Speaker
from .ui_api import router as ui_router
from .webhooks import check_template

log = logging.getLogger("bridge")

STATIC_DIR = Path(__file__).parent / "static"


def validate(raw: dict[str, Any]) -> Config:
    """Parse and check a raw config. Raises ValueError with a readable message."""
    cfg = parse_config(strip_nulls(raw))
    try:
        ZoneInfo(cfg.timezone)
    except Exception as exc:
        raise ValueError(f"timezone: unknown time zone {cfg.timezone!r}") from exc
    for name, hook in cfg.webhooks.items():
        for template in (hook.title, hook.message, hook.when or ""):
            try:
                check_template(template)
            except Exception as exc:
                raise ValueError(f"webhooks.{name}: bad template {template!r}: {exc}") from exc
    if not cfg.lametric.host.strip() or not cfg.lametric.api_key.strip():
        raise ValueError("lametric: the clock's IP address and API key are both needed")
    for i, acct in enumerate(cfg.imap):
        for field in ("host", "username", "password"):
            if not getattr(acct, field).strip():
                raise ValueError(f"imap[{i}] {acct.name}: {field} is empty")
    for i, feed in enumerate(cfg.calendars):
        if not feed.url.strip():
            raise ValueError(f"calendars[{i}] {feed.name}: the calendar link is empty")
    for i, rule in enumerate(cfg.rules):
        for field in ("source", "app", "sender", "title", "message"):
            pattern = getattr(rule.match, field)
            if pattern is not None:
                try:
                    re.compile(pattern)
                except re.error as exc:
                    raise ValueError(f"rules[{i}] {rule.name or ''}: bad pattern in {field}: {exc}") from exc
    return cfg


class Bridge:
    """Owns the config file and rebuilds the clients and sources when it changes."""

    def __init__(
        self,
        config_path: Path,
        lametric_factory: Callable[[Any], Any] = LaMetricClient,
        start_sources: bool = True,
    ):
        self.path = config_path
        self.lametric_factory = lametric_factory
        self.autostart = start_sources
        self.raw: Optional[dict[str, Any]] = None
        self.cfg: Optional[Config] = None
        self.lametric: Any = None
        self.dispatcher: Optional[Dispatcher] = None
        self.speaker: Optional[Speaker] = None
        self.tasks: dict[str, asyncio.Task] = {}
        self.threads: dict[str, dict[str, Any]] = {}
        self.history: deque[Notification] = deque(maxlen=200)
        self.error: Optional[str] = None
        self._lock = asyncio.Lock()

    @property
    def configured(self) -> bool:
        return self.cfg is not None

    def running_sources(self) -> dict[str, bool]:
        out = {name: not t.done() for name, t in self.tasks.items()}
        out.update({name: w["thread"].is_alive() for name, w in self.threads.items()})
        return out

    async def load(self) -> None:
        raw = read_raw(self.path)
        if raw is None:
            log.warning("no config at %s: open the web UI to set up the bridge", self.path)
            return
        try:
            await self.apply(raw, save=False)
        except ValueError as exc:
            # Keep serving the UI so the config can be fixed there.
            self.raw, self.error = raw, str(exc)
            log.error("config at %s is invalid: %s", self.path, exc)

    async def apply(self, raw: dict[str, Any], save: bool = True) -> Config:
        cfg = validate(raw)
        async with self._lock:
            if save:
                write_raw(self.path, raw)
            await self._teardown()
            self.raw, self.cfg, self.error = raw, cfg, None
            if self.history.maxlen != cfg.server.history_size:
                self.history = deque(self.history, maxlen=cfg.server.history_size)
            self.lametric = self.lametric_factory(cfg.lametric)
            self.speaker = Speaker(cfg.tts) if cfg.tts.enabled else None
            self.dispatcher = Dispatcher(cfg, self.lametric, self.speaker)
            self.dispatcher.history = self.history
            if not cfg.server.token:
                log.warning("server.token is empty: anyone on your network can use this API")
            if self.autostart:
                await self._start_sources()
            log.info("configuration applied")
        return cfg

    async def _start_sources(self) -> None:
        cfg, loop = self.cfg, asyncio.get_running_loop()
        assert cfg is not None

        async def emit(n: Notification) -> None:
            if self.dispatcher:
                await self.dispatcher.dispatch(n)

        def emit_threadsafe(n: Notification) -> None:
            asyncio.run_coroutine_threadsafe(emit(n), loop)

        if cfg.imap:
            from .sources.imap import ImapWatcher

            for account in cfg.imap:
                watcher = ImapWatcher(account, emit_threadsafe)
                thread = threading.Thread(target=watcher.run, name=f"imap-{account.name}", daemon=True)
                thread.start()
                self.threads[f"email:{account.name}"] = {"thread": thread, "watcher": watcher}

        if cfg.calendars:
            from .sources.calendar import CalendarWatcher

            tz = ZoneInfo(cfg.timezone)
            for feed in cfg.calendars:
                self.tasks[f"calendar:{feed.name}"] = asyncio.create_task(CalendarWatcher(feed, tz, emit).run())

        if cfg.discord.enabled and cfg.discord.token:
            from .sources.discord_bot import build_client

            client = build_client(cfg.discord, emit)
            task = asyncio.create_task(client.start(cfg.discord.token))
            task.client = client  # type: ignore[attr-defined]  # closed in _teardown
            self.tasks["discord"] = task

    async def _teardown(self) -> None:
        for item in self.threads.values():
            item["watcher"].stop()
        for task in self.tasks.values():
            client = getattr(task, "client", None)
            if client is not None:
                try:
                    await client.close()
                except Exception:
                    pass
            task.cancel()
        self.tasks, self.threads = {}, {}
        if self.lametric is not None and hasattr(self.lametric, "close"):
            await self.lametric.close()
        if self.speaker is not None:
            await self.speaker.close()
        self.lametric = self.speaker = self.dispatcher = None

    async def close(self) -> None:
        async with self._lock:
            await self._teardown()


def create_app(
    config_path: Optional[str | os.PathLike[str]] = None,
    lametric_factory: Callable[[Any], Any] = LaMetricClient,
    start_sources: bool = True,
) -> FastAPI:
    path = Path(config_path or os.environ.get("BRIDGE_CONFIG", "/config/config.yaml"))
    bridge = Bridge(path, lametric_factory, start_sources)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await bridge.load()
        try:
            yield
        finally:
            await bridge.close()

    app = FastAPI(title="LaMetric Bridge", version=__version__, lifespan=lifespan)
    app.state.bridge = bridge
    app.include_router(router)
    app.include_router(ui_router)
    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="ui")
    return app


def run() -> None:
    import uvicorn

    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    uvicorn.run(
        create_app(),
        host=os.environ.get("BRIDGE_HOST", "0.0.0.0"),
        port=int(os.environ.get("BRIDGE_PORT", "8787")),
        log_level=os.environ.get("LOG_LEVEL", "info").lower(),
    )


if __name__ == "__main__":
    run()
