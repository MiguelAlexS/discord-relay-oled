"""Demand-driven Discord gateway lifecycle and its I/O adapter."""
import asyncio
import logging
from dataclasses import dataclass

import aiohttp
import discord

from . import events

log = logging.getLogger(__name__)
TRANSITIONS = {
    ("Idle", "demand_up"): "Connecting",
    ("Connecting", "demand_down"): "Connecting",
    ("Connecting", "demand_up"): "Connecting",
    ("Backoff", "demand_down"): "Idle",
    ("Backoff", "retry_due"): "Connecting",
    ("Live", "demand_down"): "Grace",
    ("Live", "gateway_lost"): "Connecting",
    ("Grace", "gateway_lost"): "Stopping",
    ("Grace", "demand_up"): "Live",
    ("Grace", "grace_expired"): "Stopping",
    ("Stopping", "demand_up"): "Stopping",
    ("Stopping", "demand_down"): "Stopping",
}


def transition(state, event, demand):
    if state == "Connecting":
        if event == "ready":
            return "Live" if demand else "Grace"
        if event == "connect_failed":
            return "Backoff" if demand else "Idle"
    if state == "Stopping" and event == "closed":
        return "Connecting" if demand else "Idle"
    target = TRANSITIONS.get((state, event))
    if target and not (event == "retry_due" and not demand):
        return target
    log.warning("Ignoring %s in %s", event, state)
    return state


@dataclass
class Lifecycle:
    state: str = "Idle"
    streams: int = 0
    retry_delay: int = 0

    def event(self, event):
        previous = self.state
        self.state = transition(previous, event, self.streams)
        if previous == "Connecting" and event == "ready":
            self.retry_delay = 0
        elif previous != self.state and self.state == "Backoff":
            self.retry_delay = min(60, max(1, self.retry_delay * 2))

    def open(self):
        self.streams += 1
        if self.streams == 1:
            self.event("demand_up")

    def close(self):
        if self.streams:
            self.streams -= 1
            if not self.streams:
                self.event("demand_down")


class RelayClient(discord.Client):
    """Report socket lifecycle synchronously, including successful session resumes."""

    def __init__(self, gateway):
        super().__init__(
            intents=discord.Intents(guilds=True, guild_messages=True, message_content=True,
                                    guild_reactions=True),
            max_messages=None,
            member_cache_flags=discord.MemberCacheFlags.none(),
            chunk_guilds_at_startup=False,
        )
        self.gateway = gateway

    def dispatch(self, event, /, *args, **kwargs):
        super().dispatch(event, *args, **kwargs)
        gateway = self.gateway
        if self is not gateway.client:
            return
        state = gateway.lifecycle.state
        if event in ("ready", "resumed") and state == "Connecting":
            gateway.signal("ready")
        elif event == "message" and state == "Live":
            gateway.receive(args[0])
        elif state == "Live" and event in (
            "raw_message_edit", "raw_message_delete", "raw_bulk_message_delete",
            "raw_reaction_add", "raw_reaction_remove", "raw_reaction_clear", "raw_reaction_clear_emoji",
        ):
            raw = args[0]
            if gateway.hub.watching(str(raw.channel_id)):
                channel = self.get_channel(raw.channel_id)
                if isinstance(channel, discord.TextChannel) and gateway.readable(channel):
                    change = events.raw_event(event, raw)
                    if change:
                        gateway.hub.publish(change)
        elif event == "disconnect":
            if state in ("Live", "Grace"):
                gateway.signal("gateway_lost")
            elif state == "Connecting":
                gateway.signal("connect_failed")


class Gateway:
    def __init__(self, config, hub):
        self.config = config
        self.hub = hub
        self.lifecycle = Lifecycle()
        self.timer = None
        self.client = None
        self.connection = None
        self.changed = asyncio.Event()

    def demand(self, opening):
        old = self.lifecycle.state
        if opening:
            self.lifecycle.open()
        else:
            self.lifecycle.close()
        self._changed(old)

    def signal(self, event):
        old = self.lifecycle.state
        self.lifecycle.event(event)
        self._changed(old)
        if event == "ready" and old == "Connecting":
            self.hub.ready()

    def _changed(self, old):
        state = self.lifecycle.state
        if old == state:
            return
        self.changed.set()
        if self.timer:
            self.timer.cancel()
            self.timer = None
        if state == "Grace":
            self.timer = asyncio.get_running_loop().call_later(
                self.config.idle_grace_s, self.signal, "grace_expired")
        elif state == "Backoff":
            self.timer = asyncio.get_running_loop().call_later(
                self.lifecycle.retry_delay, self.signal, "retry_due")

    async def login(self):
        self.client = RelayClient(self)
        await self.client.login(self.config.token)

    async def _release(self):
        client, self.client = self.client, None
        if self.connection:
            self.connection.cancel()
            await asyncio.gather(self.connection, return_exceptions=True)
            self.connection = None
        if client:
            await client.close()

    async def close(self):
        if self.timer:
            self.timer.cancel()
        await self._release()

    async def run(self):
        while True:
            self.changed.clear()
            task = self.connection
            if task and task.done():
                error = task.exception()
                if error and not isinstance(error, (OSError, aiohttp.ClientError, discord.HTTPException,
                                                     discord.GatewayNotFound, discord.ConnectionClosed)):
                    raise error
                if error:
                    log.warning("Gateway connection ended (%s)", type(error).__name__)
                if self.lifecycle.state in ("Live", "Grace"):
                    self.signal("gateway_lost")
                if self.lifecycle.state == "Connecting":
                    self.signal("connect_failed")
                await self._release()
            state = self.lifecycle.state
            if state in ("Stopping", "Idle", "Backoff") and self.connection:
                await self._release()
            if state == "Stopping":
                self.signal("closed")
                continue
            if self.client is None:
                try:
                    await self.login()
                except (OSError, aiohttp.ClientError, discord.HTTPException) as exc:
                    log.warning("Discord login unavailable (%s)", type(exc).__name__)
                    await self._release()
                    if self.lifecycle.state == "Connecting":
                        self.signal("connect_failed")
                    await asyncio.sleep(max(1, self.lifecycle.retry_delay))
                continue
            if state == "Connecting" and self.connection is None:
                self.connection = asyncio.create_task(self.client.connect())
                self.connection.add_done_callback(lambda _: self.changed.set())
            await self.changed.wait()

    def readable(self, channel):
        guild = channel.guild
        if guild.unavailable or (self.config.guilds and guild.id not in self.config.guilds):
            return False
        if guild.me is None:
            return False
        perms = channel.permissions_for(guild.me)
        return perms.view_channel and perms.read_message_history

    def receive(self, item):
        channel = item.channel
        if (self.hub.watching(str(channel.id)) and isinstance(channel, discord.TextChannel)
                and self.readable(channel)):
            self.hub.publish(events.new_message(item))

    def readable_channels(self):
        for guild in self.client.guilds:
            for channel in guild.text_channels:
                if self.readable(channel):
                    yield channel

    async def snapshot(self, channel_id):
        channels = self.readable_channels()
        if channel_id is None:
            return events.channels(channels)
        channel = next((c for c in channels if str(c.id) == channel_id), None)
        if channel is None:
            return events.error("not_found", "Channel unavailable")
        try:
            recent = [m async for m in channel.history(limit=self.config.history)]
        except discord.Forbidden:
            return events.error("forbidden", "Cannot read channel history")
        except discord.NotFound:
            return events.error("not_found", "Channel unavailable")
        return events.history(channel_id, recent[::-1])
