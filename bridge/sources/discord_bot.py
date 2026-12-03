"""Discord messages through a bot you add to your servers.

A bot only sees servers it has been added to and direct messages sent to the bot
itself. Your own account's DMs aren't reachable through Discord's API without
breaking its terms; forward those from your phone with /api/android instead.
"""

from __future__ import annotations

import logging
from typing import Awaitable, Callable

from ..config import DiscordConfig
from ..models import Notification

log = logging.getLogger(__name__)


def build_client(cfg: DiscordConfig, emit: Callable[[Notification], Awaitable]):
    import discord  # imported here so the dependency is only needed when enabled

    intents = discord.Intents.default()
    intents.message_content = True  # also switch this on in the Developer Portal
    intents.dm_messages = True
    client = discord.Client(intents=intents)

    @client.event
    async def on_ready() -> None:
        log.info("Discord bot logged in as %s", client.user)

    @client.event
    async def on_message(message: "discord.Message") -> None:
        if message.author == client.user or (cfg.ignore_bots and message.author.bot):
            return
        is_dm = message.guild is None
        if is_dm and not cfg.dms:
            return
        if not is_dm:
            if cfg.channels and message.channel.id not in cfg.channels:
                return
            if cfg.mentions_only:
                ids = {m.id for m in message.mentions}
                if client.user.id not in ids and (cfg.user_id is None or cfg.user_id not in ids):
                    return
        text = message.clean_content or ("[attachment]" if message.attachments else "")
        where = "DM" if is_dm else f"#{getattr(message.channel, 'name', '?')}"
        await emit(
            Notification(
                source=cfg.source,
                title=f"{message.author.display_name} ({where})",
                message=text,
                sender=str(message.author),
                meta={"channel_id": message.channel.id, "guild": message.guild.name if message.guild else None},
            )
        )

    return client
