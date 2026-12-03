# Architecture

## Components

One Python process, one module per concern:

| Module | Owns | Must not |
|---|---|---|
| `relay/config.py` | env vars → one frozen `Config` | read env anywhere else |
| `relay/gateway.py` | the discord.py client and the **gateway lifecycle** state machine | know about HTTP or SSE |
| `relay/events.py` | protocol dataclasses; discord objects / raw events → protocol events | do I/O |
| `relay/hub.py` | subscriptions (channel → open streams), fan-out, demand signal to `gateway` | touch discord.py types |
| `relay/media.py` | fetch, downscale, greyscale, encode, bounded disk cache | know about Discord beyond a CDN URL |
| `relay/web.py` | aiohttp routes: page, `/events` SSE, `/media/<key>` | hold state of its own |
| `relay/static/` | `index.html`, `relay.css`, `relay.js`: the whole client | load any framework or external asset |

Data flow: gateway event → `events` builds a protocol event (media URLs rewritten to `/media/<key>`)
→ `hub` sends it to every stream watching that channel → `web` registers the event's source URLs with
`media` as it writes the event → `media` converts on the first `/media` request.

## Discord setup

- **Intents:** `guilds`, `guild_messages`, `message_content` (privileged; a toggle in the Developer
  Portal, no review under 100 servers), `guild_reactions`. **Not** `members` or `presences`.
- **Invite permissions:** View Channels, Read Message History. Nothing else, because the bot never writes.
- The channel list shows every text channel the bot can read, in every guild it has joined
  (optionally limited by `RELAY_GUILDS`).
- A self-bot (a user token) is out: it breaks Discord's ToS.

## Memory levers

- `max_messages=None`: no message cache. Edits, deletes and reactions come in as `on_raw_*` events and
  are keyed by message ID, which is all the client needs.
- `member_cache_flags=MemberCacheFlags.none()`, `chunk_guilds_at_startup=False`. Author names come
  from the message payload (`author.display_name`).
- Media is stored on disk (LRU, `RELAY_MEDIA_CACHE_MB`), never in RAM.
- Target: under 80 MB RSS with the gateway live, under 50 MB idle.

## Gateway lifecycle

Demand means at least one open `/events` stream. The gateway connects only while there is demand.
History comes from REST on each subscribe, so a disconnect leaves no visible gap.

| State | Meaning |
|---|---|
| `Idle` | logged in over HTTP, no gateway connection |
| `Connecting` | gateway handshake in progress |
| `Live` | gateway ready, events flowing to the hub |
| `Grace` | no streams open, so the timer runs (`RELAY_IDLE_GRACE_S`). This covers channel switches and page reloads |
| `Backoff` | a connect attempt failed, waiting before the next try (exponential, capped) |
| `Stopping` | gateway closing |

| From | Event | To |
|---|---|---|
| `Idle` | `demand_up` | `Connecting` |
| `Connecting` | `ready` | `Live` |
| `Connecting` | `connect_failed` | `Backoff` |
| `Connecting` | `demand_down` | `Connecting` (on `ready` it goes straight to `Grace`) |
| `Connecting` | `demand_up` again during handshake | `Connecting` |
| `Connecting` | `connect_failed` after demand fell to zero | `Idle` |
| `Backoff` | `retry_due` and there is demand | `Connecting` |
| `Backoff` | `demand_down` | `Idle` |
| `Live` | `demand_down` | `Grace` |
| `Live` | `gateway_lost` | `Connecting` (discord.py resumes; history is re-sent to streams on `ready`) |
| `Grace` | `demand_up` | `Live` |
| `Grace` | `grace_expired` | `Stopping` |
| `Grace` | `gateway_lost` with no streams | `Stopping` |
| `Stopping` | `demand_up` or `demand_down` | `Stopping` (use latest demand on close) |
| `Stopping` | `closed` | `Idle`, or `Connecting` if demand came back meanwhile |

Any event not in the table is a bug: log it and keep the current state. A fatal auth error
(`LoginFailure`) ends the process, because restarting with a bad token can't help.

## Client (page) states

| State | Shows | Leaves on |
|---|---|---|
| `Picking` | guild/channel list (from the `channels` event) | tap a channel → `Watching` |
| `Watching(channel)` | last `RELAY_HISTORY` messages, then live | tap the header → `Picking` |
| `Reconnecting` | the last frame, dimmed | the stream reopens → the previous state |

### Wake Lock

The screen stays on only while the page is `Watching` and visible (`wanted`). The page mirrors the
state on `<html data-wake-lock>`.

| State | Meaning |
|---|---|
| `Unsupported` | no `navigator.wakeLock` (an insecure origin, see `docs/phone.md`); never leaves |
| `Off` | no lock |
| `Requesting` | `navigator.wakeLock.request("screen")` pending |
| `Held` | lock held |

| From | Event | To |
|---|---|---|
| `Off` | page state or visibility changes and `wanted` | `Requesting` |
| `Requesting` | granted | `Held` (then released at once if no longer `wanted`) |
| `Requesting` | rejected | `Off` (retried on the next page state or visibility change) |
| `Held` | page state or visibility changes and not `wanted` | `Off` (lock released) |
| `Held` | the browser releases it (page hidden) | `Off`, then `Requesting` if still `wanted` |

### Fullscreen

Chrome opens the installed app in a normal tab when the origin is only treated as secure through the
flag, so the page asks for fullscreen itself (address bar and status bar hidden). Browsers grant it
only on a user gesture, so every tap asks for it while it is off. Chrome exits fullscreen when the page
is hidden, and the next tap asks again. The page keeps no state for this: `document.fullscreenElement`
is the state.

The page remembers the last channel in `localStorage` and opens straight into `Watching`. Switching
channels closes the `EventSource` and opens a new one, so the server has no subscribe command.

## Media pipeline

| Source | Output |
|---|---|
| image (png/jpg/webp/static gif) | fit `RELAY_MEDIA_MAX_PX` wide, grey (`L`), WebP q≈60 |
| animated GIF/APNG, Tenor/Giphy/Klipy gifv, short video | ffmpeg: `format=gray`, scale, ≤12 fps, ≤10 s, H.264 MP4, no audio. The page plays it muted, looped, inline |
| anything else, spoilers, too large (25 MB), or a failed conversion | a placeholder line: `[file: name.ext, 3.2 MB]` |

The key is a hash of the kind and the source URL, ignoring the `ex`/`is`/`hm` signature that Discord's CDN
rotates. The source URL is held in a bounded in-memory map until it is converted, because CDN URLs expire.
A key converts once, however many pages ask at the same time. Conversions run in a two-thread worker pool,
so the event loop never blocks, and a failed fetch or conversion caches nothing. The cache is
`RELAY_CACHE_DIR/media`, evicted least recently used first; it survives restarts.

The page plays videos muted and looped, and only while they are on screen.

## Rendering rules

- `#000` background. Text `#9a9a9a`, author `#c8c8c8`, metadata `#5a5a5a`. No pure white anywhere.
- Images are shown at reduced brightness (CSS `opacity`, which is cheap, unlike `filter`).
- Edited: new text plus `(edited)`. Deleted: struck through and dimmed, kept in place.
- Reactions: `emoji count` chips, updated live. Custom emoji show as `:name:` text.
- Replies: one dim line `↪ author: first 60 chars` above the author.
- Embeds: the media, then the title (2 lines) and description (3 lines), dim and clamped. A bare gifv
  URL is hidden and the GIF shows alone, as in Discord.
- Burn-in: the whole view steps through a small orbit of offsets (≤ 4 px), one step every 3 minutes.
  The only fixed chrome, the channel header, is metadata grey.
