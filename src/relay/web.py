"""Stateless HTTP routes."""
import asyncio
import json
from pathlib import Path

from aiohttp import web

from .hub import OVERFLOW, SNAPSHOT
from .media import mime

STATIC = Path(__file__).with_name("static")


def application(gateway, hub, media):
    async def index(request):
        return web.FileResponse(STATIC / "index.html")

    async def favicon(request):
        return web.FileResponse(STATIC / "favicon.ico", headers={"Cache-Control": "public, max-age=604800"})

    async def health(request):
        lifecycle = gateway.lifecycle
        return web.json_response({"gateway": lifecycle.state, "streams": lifecycle.streams})

    async def stream(request):
        channel = request.query.get("channel")
        response = web.StreamResponse(headers={
            "Content-Type": "text/event-stream", "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no"})
        await response.prepare(request)
        with hub.subscribe(gateway, channel) as queue:
            snapshot_type = None
            history_ids = set()
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15)
                except TimeoutError:
                    await response.write(b": ka\n\n")
                    continue
                if event is OVERFLOW:
                    return response
                if event is SNAPSHOT:
                    if snapshot_type == "channels" or gateway.lifecycle.state != "Live":
                        continue
                    event = await gateway.snapshot(channel)
                    snapshot_type = event.name
                    if snapshot_type == "history":
                        hub.seed_history(event)
                    history_ids = {m["id"] for m in event.payload.get("messages", ())}
                elif snapshot_type != "history" or (event.name == "message" and event.payload["id"] in history_ids):
                    continue
                for url, kind in event.sources:
                    media.register(url, kind)
                await response.write(encode(event))
                del event

    async def media_file(request):
        path = await media.get(request.match_info["key"])
        if path is None:
            raise web.HTTPNotFound()
        # A key names one source converted one way, so the bytes behind it never change.
        return web.FileResponse(path, headers={"Content-Type": mime(path),
                                               "Cache-Control": "public, max-age=604800, immutable"})

    app = web.Application()
    app.router.add_get("/", index)
    app.router.add_get("/favicon.ico", favicon)
    app.router.add_get("/events", stream)
    app.router.add_get("/healthz", health)
    app.router.add_get("/media/{key}", media_file)
    app.router.add_static("/static", STATIC)
    return app


def encode(event):
    data = json.dumps(event.payload, separators=(",", ":"))
    return f"event: {event.name}\ndata: {data}\n\n".encode()
