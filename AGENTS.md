# AGENTS.md

Read-only Discord → OLED phone relay. Start at [`docs/roadmap.md`](docs/roadmap.md) for what comes
next, and [`docs/architecture.md`](docs/architecture.md) for where code goes.

## Rules

- **Lightweight is the feature.** No new runtime dependency without a reason that saves the phone or
  the box something. Python side: `discord.py`, `Pillow`, ffmpeg (binary). Page: plain HTML/CSS/JS,
  no framework, no build step, no external assets.
- **Greyscale and black are done on the server.** The page never uses CSS `filter`.
- **Read-only.** The bot never sends, edits or reacts. It gets no write permissions.
- **One module per concern**, as in the architecture table. A feature that doesn't fit the table
  means the table changes first.
- **Explicit state machines.** Gateway lifecycle and page states are named states with a transition
  table in `architecture.md`. Code mirrors the table, with no flag combinations.
- Write unit tests only for the gateway lifecycle and the media converter, written before the code from the failure lists in
  `docs/testing.md`.
- Protocol changes update [`docs/protocol.md`](docs/protocol.md) in the same commit.

## Commands

| | |
|---|---|
| Install | `uv sync` |
| Run | `uv run python -m relay` (reads `.env`) |
| Unit tests | `uv run pytest tests/unit` |
| Container | `docker compose up -d --build` |
