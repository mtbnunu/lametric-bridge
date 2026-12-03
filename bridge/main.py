"""Application entry point: wires config, the LaMetric client, the API and the sources."""

from __future__ import annotations

import asyncio
import logging
import os
import threading
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any, Optional
from zoneinfo import ZoneInfo

from fastapi import FastAPI

from . import __version__
from .api import router
from .config import Config, load_config
from .dispatcher import Dispatcher
from .lametric import LaMetricClient
from .models import Notification
from .tts import Speaker
from .webhooks import check_template

log = logging.getLogger("bridge")


@dataclass
class BridgeState:
    cfg: Config
    lametric: Any
    dispatcher: Dispatcher
    speaker: Optional[Speaker] = None
    tasks: dict[str, asyncio.Task] = field(default_factory=dict)
    threads: dict[str, Any] = field(default_factory=dict)

    def running_sources(self) -> dict[str, bool]:
        out = {name: not t.done() for name, t in self.tasks.items()}
        out.update({name: w["thread"].is_alive() for name, w in self.threads.items()})
        return out


def _validate(cfg: Config) -> None:
    ZoneInfo(cfg.timezone)  # raises for an unknown zone name
    for name, hook in cfg.webhooks.items():
        for template in (hook.title, hook.message, hook.when or ""):
            try:
                check_template(template)
            except Exception as exc:
                raise ValueError(f"webhooks.{name}: bad template {template!r}: {exc}") from exc
    if not cfg.server.token:
        log.warning("server.token is empty: anyone on your network can use this API")


async def start_sources(state: BridgeState) -> None:
    cfg, loop = state.cfg, asyncio.get_running_loop()

    async def emit(n: Notification) -> None:
        await state.dispatcher.dispatch(n)

    def emit_threadsafe(n: Notification) -> None:
        asyncio.run_coroutine_threadsafe(state.dispatcher.dispatch(n), loop)

    if cfg.imap:
        from .sources.imap import ImapWatcher

        for account in cfg.imap:
            watcher = ImapWatcher(account, emit_threadsafe)
            thread = threading.Thread(target=watcher.run, name=f"imap-{account.name}", daemon=True)
            thread.start()
            state.threads[f"imap:{account.name}"] = {"thread": thread, "watcher": watcher}

    if cfg.calendars:
        from .sources.calendar import CalendarWatcher

        tz = ZoneInfo(cfg.timezone)
        for feed in cfg.calendars:
            state.tasks[f"calendar:{feed.name}"] = asyncio.create_task(CalendarWatcher(feed, tz, emit).run())

    if cfg.discord.enabled and cfg.discord.token:
        from .sources.discord_bot import build_client

        client = build_client(cfg.discord, emit)
        task = asyncio.create_task(client.start(cfg.discord.token))
        task.client = client  # type: ignore[attr-defined]  # closed in stop_sources
        state.tasks["discord"] = task


async def stop_sources(state: BridgeState) -> None:
    for item in state.threads.values():
        item["watcher"].stop()
    for name, task in state.tasks.items():
        client = getattr(task, "client", None)
        if client is not None:
            await client.close()
        task.cancel()


def create_app(cfg: Optional[Config] = None, lametric: Any = None, start: bool = True) -> FastAPI:
    if cfg is None:
        cfg = load_config(os.environ.get("BRIDGE_CONFIG", "/config/config.yaml"))
    _validate(cfg)
    lametric = lametric or LaMetricClient(cfg.lametric)
    speaker = Speaker(cfg.tts) if cfg.tts.enabled else None
    state = BridgeState(cfg=cfg, lametric=lametric, dispatcher=Dispatcher(cfg, lametric, speaker), speaker=speaker)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if start:
            await start_sources(state)
        try:
            yield
        finally:
            await stop_sources(state)
            if hasattr(lametric, "close"):
                await lametric.close()
            if speaker:
                await speaker.close()

    app = FastAPI(title="LaMetric Bridge", version=__version__, lifespan=lifespan)
    app.state.bridge = state
    app.include_router(router)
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
