"""Run the HTTP listener and gateway on the same event loop."""
import asyncio
import logging

from aiohttp import web

from .config import Config
from .gateway import Gateway
from .hub import Hub
from .media import Media
from .web import application


async def main():
    config = Config.load()
    hub = Hub()
    gateway = Gateway(config, hub)
    media = Media(config.cache_dir / "media", config.media_max_px, config.media_cache_mb * 2**20)
    runner = web.AppRunner(application(gateway, hub, media), handler_cancellation=True)
    await runner.setup()
    try:
        await gateway.login()
        await web.TCPSite(runner, config.host, config.port).start()
        await gateway.run()
    finally:
        await runner.cleanup()
        await gateway.close()
        await media.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
