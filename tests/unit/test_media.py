"""Media converter failure list from docs/testing.md, one test (or more) per line."""
import asyncio
import io
import json
import logging
import shutil
import struct
import subprocess
import zlib

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from PIL import Image

from relay.media import WEBP_MAX_SIDE, Media, convert, key

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")
needs_ffmpeg = pytest.mark.skipif(not (FFMPEG and FFPROBE), reason="ffmpeg/ffprobe not installed")


# --- fixtures and helpers -------------------------------------------------------------------------

def colourful(size, seed=0):
    """Saturated RGB noise-free gradient: grey output must have come from a real conversion."""
    w, h = size
    image = Image.new("RGB", size)
    image.putdata([((x * 7 + seed) % 256, (y * 5 + seed) % 256, ((x + y) * 3) % 256)
                   for y in range(h) for x in range(w)])
    return image


def noise(size, seed):
    import random
    rng = random.Random(seed)
    return Image.frombytes("RGB", size, bytes(rng.randrange(256) for _ in range(size[0] * size[1] * 3)))


def save(image, path, **params):
    image.save(path, **params)
    return path


def assert_grey_webp(path):
    assert path.suffix == ".webp"
    with Image.open(path) as out:
        assert out.format == "WEBP"
        rgb = out.convert("RGB")
    assert spread(rgb.tobytes()) <= 3, "not greyscale"
    return rgb.size


def spread(rgb):
    """Largest R/G/B difference over packed rgb24 pixels: 0 for perfect grey."""
    return max(max(rgb[i:i + 3]) - min(rgb[i:i + 3]) for i in range(0, len(rgb), 3))


def animated_gif(path, size, frames, ms):
    images = [colourful(size, seed=i * 17) for i in range(frames)]
    images[0].save(path, save_all=True, append_images=images[1:], duration=ms, loop=0)
    return path


def probe(path):
    out = subprocess.run([FFPROBE, "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
                         capture_output=True, check=True, text=True).stdout
    return json.loads(out)


def assert_grey_mp4(path, max_px):
    assert path.suffix == ".mp4"
    info = probe(path)
    kinds = [s["codec_type"] for s in info["streams"]]
    assert kinds == ["video"], f"expected one video stream, got {kinds}"
    video = info["streams"][0]
    assert video["codec_name"] == "h264"
    assert video["width"] <= max_px and video["width"] % 2 == 0 and video["height"] % 2 == 0
    # Square pixels, or players stretch the frame (720×406 shown as 722×406).
    assert video.get("sample_aspect_ratio", "1:1") in ("1:1", "0:1")
    num, den = map(int, video["avg_frame_rate"].split("/"))
    assert num / den <= 12.01
    assert float(info["format"]["duration"]) <= 10.1
    frame = subprocess.run([FFMPEG, "-v", "error", "-ss", "0.5", "-i", str(path), "-frames:v", "1",
                            "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
    assert frame, "no decodable frame"
    assert spread(frame) <= 3, "not greyscale"
    return info


@pytest.fixture(scope="session")
def long_video(tmp_path_factory):
    if not FFMPEG:
        pytest.skip("ffmpeg not installed")
    path = tmp_path_factory.mktemp("video") / "long.mp4"
    subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=321x241:rate=30",
                    "-f", "lavfi", "-i", "sine=frequency=440", "-t", "15", "-c:v", "libx264",
                    "-pix_fmt", "yuv444p", "-c:a", "aac", "-shortest", str(path)], check=True)
    return path


# --- converter: images ----------------------------------------------------------------------------

def test_static_image_fits_width_keeps_aspect(tmp_path):
    source = save(colourful((1600, 900)), tmp_path / "in.png")
    out = convert(source, "image", tmp_path / "out", 720, FFMPEG)
    assert out is not None
    w, h = assert_grey_webp(out)
    assert w == 720 and abs(h - 405) <= 1


def test_small_image_not_upscaled(tmp_path):
    source = save(colourful((300, 200)), tmp_path / "in.jpg", quality=90)
    w, h = assert_grey_webp(convert(source, "image", tmp_path / "out", 720, FFMPEG))
    assert (w, h) == (300, 200)


def test_alpha_composited_on_black(tmp_path):
    image = Image.new("RGBA", (64, 64), (255, 255, 255, 0))  # fully transparent white
    image.paste((255, 255, 255, 255), (0, 0, 32, 64))        # opaque white left half
    out = convert(save(image, tmp_path / "in.png"), "image", tmp_path / "out", 720, FFMPEG)
    assert_grey_webp(out)
    with Image.open(out) as result:
        grey = result.convert("L")
    assert grey.getpixel((48, 32)) <= 8, "transparent area must be black"
    assert grey.getpixel((16, 32)) >= 240, "opaque white stays white"


def test_palette_transparency_composited_on_black(tmp_path):
    image = Image.new("P", (32, 32), 1)
    image.putpalette([0, 0, 0, 255, 255, 255] + [0] * 762)
    image.info["transparency"] = 1
    out = convert(save(image, tmp_path / "in.png", transparency=1), "image", tmp_path / "out", 720, FFMPEG)
    with Image.open(out) as result:
        assert result.convert("L").getpixel((16, 16)) <= 8


def test_exif_rotation_upright(tmp_path):
    image = colourful((200, 100))
    exif = Image.Exif()
    exif[0x0112] = 6  # rotate 90° clockwise on display
    source = save(image, tmp_path / "in.jpg", exif=exif.tobytes())
    w, h = assert_grey_webp(convert(source, "image", tmp_path / "out", 720, FFMPEG))
    assert (w, h) == (100, 200)


def test_static_gif_is_webp(tmp_path):
    source = save(colourful((120, 80)).convert("P"), tmp_path / "in.gif")
    assert assert_grey_webp(convert(source, "image", tmp_path / "out", 720, FFMPEG)) == (120, 80)


def test_animated_gif_as_image_is_first_frame_webp(tmp_path):
    source = animated_gif(tmp_path / "in.gif", (90, 60), 5, 100)
    assert assert_grey_webp(convert(source, "image", tmp_path / "out", 720, FFMPEG)) == (90, 60)


def test_very_tall_image_capped(tmp_path):
    source = save(Image.new("L", (100, 40000), 128), tmp_path / "in.png")
    w, h = assert_grey_webp(convert(source, "image", tmp_path / "out", 720, FFMPEG))
    assert h <= WEBP_MAX_SIDE and w >= 1


def test_decompression_bomb_placeholder(tmp_path):
    buffer = io.BytesIO()
    Image.new("L", (8, 8)).save(buffer, "PNG")
    data = bytearray(buffer.getvalue())
    # Rewrite IHDR to claim 60000×60000 pixels and fix its CRC.
    data[16:24] = struct.pack(">II", 60000, 60000)
    data[29:33] = struct.pack(">I", zlib.crc32(bytes(data[12:29])))
    source = tmp_path / "bomb.png"
    source.write_bytes(bytes(data))
    assert convert(source, "image", tmp_path / "out", 720, FFMPEG) is None
    assert list(tmp_path.iterdir()) == [source]


@pytest.mark.parametrize("kind", ["image", "video"])
def test_corrupt_or_truncated_placeholder(tmp_path, kind):
    whole = io.BytesIO()
    colourful((400, 300)).save(whole, "PNG")
    source = tmp_path / "broken"
    source.write_bytes(whole.getvalue()[:len(whole.getvalue()) // 2])
    assert convert(source, kind, tmp_path / "out", 720, FFMPEG) is None
    garbage = tmp_path / "garbage"
    garbage.write_bytes(b"\x00not media at all" * 100)
    assert convert(garbage, kind, tmp_path / "out", 720, FFMPEG) is None
    assert sorted(p.name for p in tmp_path.iterdir()) == ["broken", "garbage"], "partial output left behind"


# --- converter: video -----------------------------------------------------------------------------

@needs_ffmpeg
def test_animated_gif_to_grey_mp4(tmp_path):
    source = animated_gif(tmp_path / "in.gif", (200, 120), 300, 50)  # 15 s at 20 fps
    out = convert(source, "video", tmp_path / "out", 64, FFMPEG)
    assert out is not None
    assert_grey_mp4(out, 64)


@needs_ffmpeg
def test_long_video_trimmed_muted_even(tmp_path, long_video):
    out = convert(long_video, "video", tmp_path / "out", 720, FFMPEG)
    assert out is not None
    info = assert_grey_mp4(out, 720)
    video = info["streams"][0]
    assert (video["width"], video["height"]) == (320, 240)


@needs_ffmpeg
def test_downscaled_video_keeps_square_pixels(tmp_path):
    source = tmp_path / "wide.mp4"
    subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30", "-t", "2",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(source)], check=True)
    out = convert(source, "video", tmp_path / "out", 720, FFMPEG)
    assert out is not None
    video = assert_grey_mp4(out, 720)["streams"][0]
    assert video["width"] == 720 and video["height"] in (404, 406)


@needs_ffmpeg
def test_ffmpeg_timeout_placeholder(tmp_path, long_video):
    assert convert(long_video, "video", tmp_path / "out", 720, FFMPEG, timeout=0.01) is None
    assert list(tmp_path.iterdir()) == [], "partial output left behind"


def test_ffmpeg_missing_video_placeholder(tmp_path):
    source = animated_gif(tmp_path / "in.gif", (40, 40), 3, 100)
    assert convert(source, "video", tmp_path / "out", 720, None) is None


# --- keys -----------------------------------------------------------------------------------------

def test_key_ignores_discord_signature():
    base = "https://cdn.discordapp.com/attachments/1/2/cat.png"
    a = key(base + "?ex=6650&is=664f&hm=abc&", "image")
    b = key(base + "?ex=7777&is=7776&hm=def&", "image")
    assert a == b and len(a) == 32 and all(c in "0123456789abcdef" for c in a)
    assert key(base.replace("cat", "dog"), "image") != a
    assert key("https://media.tenor.com/x.mp4?size=2", "video") != key("https://media.tenor.com/x.mp4?size=3", "video")


# --- Media: fetch, single flight, cache ----------------------------------------------------------

class Source:
    """A local stand-in for Discord's CDN that counts requests per path."""

    def __init__(self):
        self.hits = {}
        self.bodies = {}
        self.streamed = 0
        self.app = web.Application()
        self.app.router.add_get("/{name}", self.handle)

    async def handle(self, request):
        name = request.match_info["name"]
        self.hits[name] = self.hits.get(name, 0) + 1
        if name == "missing":
            raise web.HTTPNotFound()
        if name == "expired":
            raise web.HTTPForbidden()
        if name == "slow":
            await asyncio.sleep(5)
        if name == "declared-huge":
            return web.Response(body=b"x" * 10, headers={"Content-Length": str(10**9)})
        if name == "endless":
            response = web.StreamResponse()
            await response.prepare(request)
            chunk = b"\0" * 65536
            try:
                for _ in range(1024):  # 64 MiB if read to the end
                    await response.write(chunk)
                    self.streamed += len(chunk)
            except (ConnectionResetError, ConnectionError):
                pass
            return response
        await asyncio.sleep(0.05)  # widen the window for concurrent requests
        return web.Response(body=self.bodies[name])


@pytest.fixture
async def source():
    stub = Source()
    server = TestServer(stub.app)
    await server.start_server()
    stub.url = lambda name: str(server.make_url("/" + name))
    yield stub
    await server.close()


def png_bytes(image):
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


def gif_bytes(tmp_path):
    return animated_gif(tmp_path / "anim.gif", (64, 48), 6, 100).read_bytes()


def files(path):
    return sorted(p.name for p in path.rglob("*") if p.is_file())


@pytest.fixture
async def make_media(tmp_path):
    made = []

    def factory(**options):
        options = {"max_px": 720, "cache_bytes": 50 * 2**20, "ffmpeg": FFMPEG, **options}
        media = Media(tmp_path / "cache", **options)
        made.append(media)
        return media

    yield factory
    for media in made:
        await media.close()


async def test_image_fetched_converted_served(source, make_media, tmp_path):
    source.bodies["a.png"] = png_bytes(colourful((1000, 500)))
    media = make_media()
    k = media.register(source.url("a.png"), "image")
    path = await media.get(k)
    assert path is not None and assert_grey_webp(path)[0] == 720
    assert await media.get(k) == path
    assert source.hits["a.png"] == 1, "second request must come from the cache"


@pytest.mark.parametrize("name", ["missing", "expired"])
async def test_expired_source_placeholder_nothing_cached(source, make_media, tmp_path, name):
    media = make_media()
    assert await media.get(media.register(source.url(name), "image")) is None
    assert files(tmp_path / "cache") == []


async def test_declared_oversize_not_downloaded(source, make_media, tmp_path):
    media = make_media(fetch_max_bytes=2**20)
    assert await media.get(media.register(source.url("declared-huge"), "image")) is None
    assert files(tmp_path / "cache") == []


async def test_streamed_oversize_aborted(source, make_media, tmp_path):
    media = make_media(fetch_max_bytes=2**20)
    assert await media.get(media.register(source.url("endless"), "image")) is None
    await asyncio.sleep(0.2)
    assert source.streamed < 1024 * 65536, "source was downloaded in full"
    assert files(tmp_path / "cache") == []


async def test_slow_source_placeholder(source, make_media, tmp_path):
    media = make_media(fetch_timeout=0.3)
    assert await media.get(media.register(source.url("slow"), "image")) is None
    assert files(tmp_path / "cache") == []


async def test_unreachable_source_placeholder(make_media, tmp_path):
    media = make_media(fetch_timeout=2)
    assert await media.get(media.register("http://127.0.0.1:9/nothing.png", "image")) is None
    assert files(tmp_path / "cache") == []


async def test_corrupt_source_leaves_nothing(source, make_media, tmp_path):
    source.bodies["bad.png"] = png_bytes(colourful((300, 300)))[:500]
    media = make_media()
    assert await media.get(media.register(source.url("bad.png"), "image")) is None
    assert files(tmp_path / "cache") == []


async def test_concurrent_requests_one_conversion(source, make_media):
    source.bodies["a.png"] = png_bytes(colourful((800, 600)))
    media = make_media()
    k = media.register(source.url("a.png"), "image")
    first, second, third = await asyncio.gather(media.get(k), media.get(k), media.get(k))
    assert first is not None and first == second == third
    assert source.hits["a.png"] == 1


async def test_conversion_runs_off_event_loop(source, make_media):
    source.bodies["big.png"] = png_bytes(noise((2400, 1800), 1))
    media = make_media()
    k = media.register(source.url("big.png"), "image")
    ticks = 0

    async def ticker():
        nonlocal ticks
        while True:
            await asyncio.sleep(0.005)
            ticks += 1

    task = asyncio.create_task(ticker())
    assert await media.get(k) is not None
    task.cancel()
    assert ticks >= 3, "event loop was blocked during conversion"


async def test_lru_eviction(source, make_media, tmp_path):
    for name, seed in (("a", 1), ("b", 2), ("c", 3)):
        source.bodies[name] = png_bytes(noise((300, 300), seed))
    probe_out = convert(save(noise((300, 300), 1), tmp_path / "p.png"), "image", tmp_path / "p", 720, FFMPEG)
    size = probe_out.stat().st_size
    media = make_media(cache_bytes=int(size * 2.5))
    a, b, c = (media.register(source.url(n), "image") for n in "abc")
    path_a = await media.get(a)
    path_b = await media.get(b)
    assert await media.get(a) == path_a  # touch a: b is now least recently used
    path_c = await media.get(c)
    assert path_a.exists() and path_c.exists() and not path_b.exists()
    assert await media.get(a) == path_a and source.hits["a"] == 1


async def test_restart_counts_and_serves_cache(source, make_media, tmp_path):
    for name, seed in (("a", 1), ("b", 2)):
        source.bodies[name] = png_bytes(noise((300, 300), seed))
    first = make_media()
    a = first.register(source.url("a"), "image")
    path_a = await first.get(a)
    size = path_a.stat().st_size
    await first.close()

    second = make_media(cache_bytes=int(size * 1.5))
    assert await second.get(a) == path_a, "cached file served without its source"
    assert source.hits["a"] == 1
    await second.get(second.register(source.url("b"), "image"))
    assert not path_a.exists(), "pre-existing file not counted toward the cap"


async def test_unknown_and_malformed_keys(source, make_media):
    media = make_media()
    for bad in ("0" * 32, "../../etc/passwd", "..%2f..%2fsecret", "", "A" * 32, "0" * 31):
        assert await media.get(bad) is None
    assert source.hits == {}


async def test_source_map_bounded(source, make_media):
    for name in ("a", "b", "c"):
        source.bodies[name] = png_bytes(colourful((50, 50)))
    media = make_media(sources_max=2)
    a, b, c = (media.register(source.url(n), "image") for n in "abc")
    assert await media.get(a) is None
    assert "a" not in source.hits
    assert await media.get(c) is not None


@needs_ffmpeg
async def test_gif_video_through_media(source, make_media, tmp_path):
    source.bodies["anim.gif"] = gif_bytes(tmp_path)
    media = make_media()
    path = await media.get(media.register(source.url("anim.gif"), "video"))
    assert path is not None
    assert_grey_mp4(path, 720)


async def test_ffmpeg_missing_images_work_video_placeholder(source, make_media, tmp_path, caplog):
    source.bodies["a.png"] = png_bytes(colourful((100, 100)))
    source.bodies["anim.gif"] = gif_bytes(tmp_path)
    caplog.set_level(logging.WARNING)
    media = make_media(ffmpeg="definitely-not-ffmpeg")
    assert await media.get(media.register(source.url("a.png"), "image")) is not None
    video = media.register(source.url("anim.gif"), "video")
    assert await media.get(video) is None
    assert await media.get(video) is None
    assert "anim.gif" not in source.hits, "video fetched although it cannot be converted"
    assert sum("ffmpeg" in r.getMessage() for r in caplog.records) == 1
