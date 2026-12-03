# Roadmap

| # | Milestone |
|---|--- |
| 1 | Config, `/healthz`, gateway lifecycle (unit tests first), picker page with `channels` |
| 2 | Watch mode: history and live text messages, the black/grey page |
| 3 | Edits, deletes, reactions |
| 4 | Media pipeline (unit tests first): images, then GIF/video |
| 5 | Page polish: replies, embeds, burn-in shift, Wake Lock, manifest |
| 6 | Container image published on tag (GHCR), first deploy on a LAN box, RSS/battery measured on the phone |

## Later, only if measurements say so

- Native Android client (a single `Activity`, no WebView) if Chrome's memory or battery cost is the bottleneck.
- Avatars (tiny greyscale), off by default.
