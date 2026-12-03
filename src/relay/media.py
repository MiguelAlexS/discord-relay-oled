"""Fetch, downscale, greyscale and encode media; bounded on-disk LRU cache.

`convert` is the pure part (file in, file out) and runs in a worker thread. `Media` owns the
in-memory source map (key → CDN URL, until converted), single-flight conversions and the cache.
"""
import asyncio
import hashlib
import logging
import os
import re
import shutil
import subprocess
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import aiohttp
from PIL import Image, ImageOps

log = logging.getLogger(__name__)

WEBP_MAX_SIDE = 16383
WEBP_QUALITY = 60
DECODE_MAX_PIXELS = 24_000_000    # pixels actually decoded (after JPEG draft scaling)
VIDEO_MAX_FPS = 12
VIDEO_MAX_SECONDS = 10
FFMPEG_TIMEOUT_S = 60
FETCH_MAX_BYTES = 25 * 2**20
SUFFIX = {"image": ".webp", "video": ".mp4"}
MIME = {".webp": "image/webp", ".mp4": "video/mp4"}
KEY = re.compile(r"[0-9a-f]{32}")
# Discord's CDN signs attachment URLs with expiring query params; the file behind them is the same.
DISCORD_HOSTS = ("discordapp.com", "discordapp.net")
DISCORD_SIGNATURE = {"ex", "is", "hm"}

# JPEG draft mode decodes at up to 1/8 scale, so a large photo is cheap; our own limit applies after it.
Image.MAX_IMAGE_PIXELS = DECODE_MAX_PIXELS * 64


def key(url, kind):
    parts = urlsplit(url)
    query = parts.query
    if (parts.hostname or "").endswith(DISCORD_HOSTS):
        query = urlencode([(k, v) for k, v in parse_qsl(query, keep_blank_values=True)
                           if k not in DISCORD_SIGNATURE])
    stable = urlunsplit(parts._replace(query=query, fragment=""))
    return hashlib.sha256(f"{kind} {stable}".encode()).hexdigest()[:32]


def mime(path):
    return MIME[path.suffix]


# --- converter (blocking; called in a worker thread) ---------------------------------------------

def convert(source, kind, target, max_px, ffmpeg, timeout=FFMPEG_TIMEOUT_S):
    """Convert `source` to `target` + .webp/.mp4. Returns the output path, or None for a placeholder."""
    source, target = Path(source), Path(target)
    if kind not in SUFFIX or (kind == "video" and not ffmpeg):
        return None
    out = target.with_name(target.name + SUFFIX[kind])
    part = target.with_name(target.name + ".part" + SUFFIX[kind])
    try:
        if kind == "image":
            _image(source, part, max_px)
        else:
            _video(source, part, max_px, ffmpeg, timeout)
        if not part.exists() or not part.stat().st_size:
            raise ValueError("empty output")
        os.replace(part, out)
        return out
    except subprocess.TimeoutExpired:
        log.warning("ffmpeg timed out on %s", source.name)
    except subprocess.CalledProcessError as exc:
        detail = exc.stderr.decode(errors="replace").strip().splitlines()[-1:] if exc.stderr else []
        log.warning("ffmpeg failed on %s: %s", source.name, " ".join(detail) or exc.returncode)
    except Exception as exc:  # Pillow raises a wide range of types for bad input
        log.warning("Cannot convert %s as %s: %s: %s", source.name, kind, type(exc).__name__, exc)
    finally:
        part.unlink(missing_ok=True)
    return None


def _image(source, part, max_px):
    with Image.open(source) as image:
        width, height = image.size
        rotated = image.getexif().get(0x0112) in (5, 6, 7, 8)
        shown_w, shown_h = (height, width) if rotated else (width, height)
        scale = min(1, max_px / shown_w, WEBP_MAX_SIDE / shown_h)
        size = (max(1, round(shown_w * scale)), max(1, round(shown_h * scale)))
        image.draft("L", (round(width * scale), round(height * scale)))  # JPEG only; others ignore it
        if image.size[0] * image.size[1] > DECODE_MAX_PIXELS:
            raise ValueError(f"{width}x{height} exceeds the decode limit")
        image = ImageOps.exif_transpose(image)
        if image.has_transparency_data:
            alpha = image.convert("RGBA").convert("LA")
            grey = Image.new("L", image.size, 0)
            grey.paste(alpha.getchannel("L"), mask=alpha.getchannel("A"))
        else:
            grey = image.convert("L")
    if grey.size != size:
        grey = grey.resize(size, Image.Resampling.LANCZOS, reducing_gap=3.0)
    grey.save(part, "WEBP", quality=WEBP_QUALITY, method=4)


def _video(source, part, max_px, ffmpeg, timeout):
    vf = (f"fps=fps='min(source_fps,{VIDEO_MAX_FPS})',"
          f"scale=w='min(iw,{max_px})':h='min(ih,{2 * max_px})'"
          ":force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1,"
          # Grey, then back to 4:2:0 with neutral chroma: phone decoders reject 4:0:0 H.264.
          "format=gray,format=yuv420p")
    subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-y", "-i", str(source),
                    "-map", "0:v:0", "-an", "-sn", "-dn", "-t", str(VIDEO_MAX_SECONDS), "-vf", vf,
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "30", "-profile:v", "main",
                    "-pix_fmt", "yuv420p", "-threads", "2", "-movflags", "+faststart", "-f", "mp4", str(part)],
                   capture_output=True, check=True, timeout=timeout)


# --- cache, fetch and single flight (event loop) --------------------------------------------------

class Media:
    def __init__(self, cache_dir, max_px, cache_bytes, *, ffmpeg="ffmpeg", fetch_max_bytes=FETCH_MAX_BYTES,
                 fetch_timeout=30, sources_max=1024, workers=2):
        self.dir = Path(cache_dir)
        self.tmp = self.dir / "tmp"
        self.max_px = max_px
        self.cache_bytes = cache_bytes
        self.fetch_max_bytes = fetch_max_bytes
        self.fetch_timeout = fetch_timeout
        self.sources_max = sources_max
        self.ffmpeg = shutil.which(ffmpeg) if ffmpeg else None
        if not self.ffmpeg:
            log.warning("ffmpeg not found: GIFs and videos will show as placeholders")
        self.sources = OrderedDict()   # key → (url, kind), until converted
        self.files = OrderedDict()     # key → (path, size), least recently used first
        self.size = 0
        self.pending = {}              # key → conversion task
        self.pool = ThreadPoolExecutor(workers, thread_name_prefix="media")
        self.session = None
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True, exist_ok=True)
        existing = [p for p in self.dir.iterdir()
                    if p.is_file() and KEY.fullmatch(p.stem) and p.suffix in MIME]
        for path in sorted(existing, key=lambda p: p.stat().st_mtime):
            self._add(path.stem, path)

    def register(self, url, kind):
        """Remember where a key's source lives. Returns the key."""
        k = key(url, kind)
        if k not in self.files:
            self.sources[k] = (url, kind)
            self.sources.move_to_end(k)
            while len(self.sources) > self.sources_max:
                self.sources.popitem(last=False)
        return k

    async def get(self, k):
        """Path of the converted file, or None if the key is unknown, expired or not convertible."""
        if not isinstance(k, str) or not KEY.fullmatch(k):
            return None
        cached = self.files.get(k)
        if cached:
            path = cached[0]
            try:
                os.utime(path)
            except OSError:
                self._drop(k)
            else:
                self.files.move_to_end(k)
                return path
        task = self.pending.get(k)
        if task is None:
            source = self.sources.get(k)
            if source is None or (source[1] == "video" and not self.ffmpeg):
                return None
            task = asyncio.create_task(self._produce(k, *source))
            self.pending[k] = task
            task.add_done_callback(lambda _: self.pending.pop(k, None))
        # One requester going away (page closed) must not cancel the conversion for the others.
        return await asyncio.shield(task)

    async def _produce(self, k, url, kind):
        download = self.tmp / (k + ".src")
        try:
            out = None
            if await self._fetch(url, download):
                out = await asyncio.get_running_loop().run_in_executor(
                    self.pool, convert, download, kind, self.tmp / k, self.max_px, self.ffmpeg)
            self.sources.pop(k, None)  # converted or failed: either way the URL is no longer needed
            if out is None:
                return None
            final = self.dir / out.name
            os.replace(out, final)
            self._add(k, final)
            return final
        finally:
            download.unlink(missing_ok=True)

    async def _fetch(self, url, dest):
        if self.session is None:
            self.session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=self.fetch_timeout))
        try:
            async with self.session.get(url) as response:
                if response.status != 200:
                    log.info("Media source answered %s", response.status)
                    return False
                if (response.content_length or 0) > self.fetch_max_bytes:
                    log.info("Media source too large (%s bytes)", response.content_length)
                    return False
                received = 0
                with open(dest, "wb") as file:
                    async for chunk in response.content.iter_chunked(65536):
                        received += len(chunk)
                        if received > self.fetch_max_bytes:
                            log.info("Media source too large (over %s bytes)", self.fetch_max_bytes)
                            return False
                        file.write(chunk)
                return True
        except (aiohttp.ClientError, TimeoutError, OSError) as exc:
            log.info("Media source unavailable (%s)", type(exc).__name__)
            return False

    def _add(self, k, path):
        self._forget(k)
        size = path.stat().st_size
        self.files[k] = (path, size)
        self.size += size
        for old in list(self.files):
            if self.size <= self.cache_bytes:
                break
            if old != k:
                self._drop(old)

    def _forget(self, k):
        entry = self.files.pop(k, None)
        if entry:
            self.size -= entry[1]

    def _drop(self, k):
        try:
            self.files[k][0].unlink(missing_ok=True)
        except OSError:
            return  # in use (Windows); retried on the next eviction
        self._forget(k)

    async def close(self):
        for task in list(self.pending.values()):
            task.cancel()
        await asyncio.gather(*self.pending.values(), return_exceptions=True)
        if self.session:
            await self.session.close()
            self.session = None
        self.pool.shutdown(wait=False, cancel_futures=True)
