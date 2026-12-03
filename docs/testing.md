# Testing

Run `uv run pytest tests/unit`.

## Unit tests: only for isolated systems, written before the code

The two systems that qualify are the **gateway lifecycle** (pure transition function, no Discord) and
the **media converter** (file in, file out). For each one, list every way it can fail, write the tests,
then write the code. The lists to start from:

### Gateway lifecycle

- Every row of the transition table in [`architecture.md`](architecture.md#gateway-lifecycle) produces its target state.
- An event not in the table leaves the state unchanged and is reported.
- `demand_down` during `Connecting` followed by `ready` ends in `Grace`, not `Live`.
- `demand_up` during `Stopping` ends in `Connecting` after `closed`, not `Idle`.
- `demand_down` during `Backoff` cancels the retry.
- Backoff delay grows and caps, and resets after a `ready`.
- `grace_expired` arriving after `demand_up` (a stale timer) is ignored.
- Demand counting: N opens and N closes leave zero, and a close without an open never goes negative.

### Media converter

- Static image → `L` mode WebP, width ≤ max, aspect ratio kept. A smaller image is not upscaled.
- PNG with alpha → composited on black, not white.
- Animated GIF → MP4 with no audio stream, ≤ 12 fps, ≤ 10 s, grey.
- Corrupt or truncated file → placeholder result, no exception escapes.
- Source over the size cap → not downloaded in full, placeholder.
- Source URL 403/404 (expired CDN link) → placeholder, nothing cached.
- Two requests for the same key at once → one conversion.
- Cache over `RELAY_MEDIA_CACHE_MB` → least recently used files evicted.
- ffmpeg missing → images still work, video gets a placeholder, warning logged once.
- JPEG with an EXIF rotation → output is upright.
- Static GIF, or an animated GIF sent as an image → WebP of the first frame.
- Very tall image → height capped at WebP's 16383 px limit, still converts.
- Image whose pixel count is a decompression bomb → placeholder, never decoded.
- Video longer than 10 s, with audio, odd dimensions → MP4 trimmed to 10 s, no audio, even size, square pixels.
- ffmpeg hangs past its timeout → process killed, placeholder.
- Unreachable or slow source → placeholder, nothing cached.
- A failed conversion leaves no partial or temp file in the cache.
- Unknown key, malformed key (path traversal) → not found, nothing fetched.
- Source map over its bound → oldest unconverted source forgotten, its key is not found.
- Same Discord CDN file with a refreshed signature (`ex`/`is`/`hm` query) → same key.
- Restart → cached files are counted toward the cap and still served.
