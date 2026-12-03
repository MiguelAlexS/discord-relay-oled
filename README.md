# discord-relay-oled

Turn a spare Android phone with an OLED screen into a read-only, always-on Discord channel display.

A small Python bot sits in a Discord server and relays the channel you pick to a web page on the
phone: text, images, GIFs, authors, reactions, edits and deletions, live. Everything is greyscale
on a pure black background. On OLED, black pixels are off, so the screen draws very little power.

```
Discord server ──gateway──▶ relay (Python, LAN box) ──SSE──▶ phone browser (one page, no framework)
```

- **Light:** one Python process (discord.py + its own aiohttp server + Pillow). No message cache, no
  member list, and no gateway connection at all while no screen is watching.
- **Greyscale on the server:** images are downscaled and converted before they reach the phone.
  GIFs become short muted greyscale MP4s, which the phone decodes in hardware.
- **Read-only:** the bot never posts, and the page has no input.
- **LAN-only:** there's no auth. Don't expose it to the internet.

The channel picker, live messages, edits, deletes, reactions, images and GIFs/videos work. Page
polish (replies, embed text, burn-in shift) is next on the [roadmap](docs/roadmap.md).

## Docs

| | |
|---|---|
| How it works, state machines, Discord setup | [`docs/architecture.md`](docs/architecture.md) |
| HTTP endpoints and SSE events | [`docs/protocol.md`](docs/protocol.md) |
| Unit test coverage | [`docs/testing.md`](docs/testing.md) |
| Phone setup (always-on, burn-in) | [`docs/phone.md`](docs/phone.md) |
| Deploy on a LAN box, update, logs | [`docs/deploy.md`](docs/deploy.md) |

## Quick start

1. Create a bot at <https://discord.com/developers/applications>, enable the **Message Content**
   intent, and invite it with the *View Channels* and *Read Message History* permissions
   ([details](docs/architecture.md#discord-setup)).
2. `cp .env.example .env` and set `DISCORD_TOKEN`.
3. `docker compose pull && docker compose up -d` ([deploy](docs/deploy.md); `--build` builds locally instead)
4. On the phone, open `http://<lan-box>:8790` and pick a channel.

Development: `uv sync`, then `uv run python -m relay`.

## License

[MIT](LICENSE)
