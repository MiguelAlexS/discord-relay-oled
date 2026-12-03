# Protocol

Read-only, server → page. All JSON, IDs as strings (Discord snowflakes overflow JS numbers).

## HTTP

| Route | Returns |
|---|---|
| `GET /` | `index.html` |
| `GET /static/*` | `relay.css`, `relay.js`, `manifest.webmanifest`, `icon-192.png`, `icon-512.png` |
| `GET /favicon.ico` | the favicon |
| `GET /events` | SSE stream, picker mode: one `channels` event, then keep-alives |
| `GET /events?channel=<id>` | SSE stream, watch mode: `history`, then live events for that channel |
| `GET /media/<key>` | converted media (`image/webp` or `video/mp4`, cacheable for a week); `404` if unknown, expired or not convertible |
| `GET /healthz` | `{"gateway": "<state>", "streams": <n>}` |

Keep-alive: an SSE comment (`: ka`) every 15 s.

Health state names are case-sensitive: `Idle`, `Connecting`, `Live`, `Grace`, `Backoff`, `Stopping`.
In the picker payload, an uncategorized channel has `"category": null`.

## SSE events

`event:` is the type name, and `data:` is the JSON payload.

```jsonc
// channels
{"guilds": [{"id": "…", "name": "…", "channels": [{"id": "…", "name": "general", "category": "Text"}]}]}

// history — oldest first
{"channel": "…", "messages": [Message, …]}

// message
Message

// edit — also sent when Discord adds a link preview later (Tenor/Giphy/Klipy); then edited is false
{"id": "…", "channel": "…", "content": "…", "edited": true, "attachments": [Attachment], "embeds": [Embed]}

// delete
{"ids": ["…"], "channel": "…"}            // single and bulk deletes

// reaction — count is the new total; 0 removes the chip
{"message": "…", "channel": "…", "emoji": "👍" | ":name:", "count": 3}

// reaction_clear
{"message": "…", "channel": "…", "emoji": null | "…"}   // null = all

// error — e.g. channel not readable
{"code": "forbidden" | "not_found", "detail": "…"}
```

```jsonc
// Message
{
  "id": "…", "channel": "…", "ts": "2026-12-03T21:04:05Z",
  "author": {"id": "…", "name": "display name", "bot": false},
  "content": "clean text, mentions resolved",   // "" when it is only the URL of a gifv embed
  "reply_to": {"author": "…" | null, "snippet": "…"} | null,
  "attachments": [Attachment],
  "embeds": [Embed],
  "stickers": ["name"],
  "reactions": [{"emoji": "…", "count": 2}],
  "edited": false
}
// Attachment
{"kind": "image" | "video" | "file", "media": "/media/<key>" | null, "name": "…", "size": 3355443,
 "w": 720, "h": 540}                     // size in bytes; w/h are the original's, null if unknown
// Embed (link previews, Tenor/Giphy/Klipy)
{"title": "…" | null, "description": "…" | null, "media": "/media/<key>" | null, "kind": "image" | "video" | null}
```

Replies: `reply_to` is `null` unless the message is a reply. Discord sends the replied-to message
inside the reply, so it works for messages outside the history. `snippet` is the replied-to text on one
line, cut to 60 characters plus `…`, or `[GIF]`, `[file name]`, `[sticker: name]`, `[embed]` when it has
no text. When the original is gone, `author` is `null` and `snippet` says so (`Original message was
deleted` or `Original message could not be loaded`).

Gifv (Tenor/Giphy/Klipy): as in Discord, a message whose content is only the gifv embed's URL has
`content: ""` (in `message`, `history` and `edit`), and a gifv embed has `title` and `description` `null`.

Media: `kind` is decided from Discord's metadata. Animated GIF/APNG uploads (Discord's `animated`
flag), videos, and gifv embeds are `video`. Other images are `image`. Spoilers, files over 25 MB and
everything else are `file` with `media: null`. The page shows `[file: name, size]` for a `file`, and
for any `/media` URL that answers 404.

Reaction totals: raw gateway reaction events carry no count, so the hub keeps
`(message, emoji) → count` for messages it has sent this session, seeded from history and live
messages. Unicode emoji use their literal text and custom emoji use `:name:`. A zero total removes
the chip. The hub drops changes for unseen messages, and each page ignores changes for absent rows.
