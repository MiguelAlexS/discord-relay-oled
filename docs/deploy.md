# Deploy

The relay runs on a LAN box with Docker and Compose v2. A `v*` tag publishes the image to
`ghcr.io/miguelalexs/discord-relay-oled` (`:<version>` and `:latest`, linux/amd64). The repo is
public, so pulling needs no login.

## First deploy

```sh
git clone https://github.com/MiguelAlexS/discord-relay-oled.git ~/discord-relay-oled
cd ~/discord-relay-oled
cp .env.example .env && chmod 600 .env    # set DISCORD_TOKEN (and RELAY_GUILDS if wanted)
docker compose pull
docker compose up -d
curl -s http://<lan-box>:8790/healthz     # from another machine: {"gateway": "Idle", "streams": 0}
```

`compose.yaml` fixes the port the container listens on (8790) and its cache dir (`/cache`, a named
volume). `RELAY_PORT` and `RELAY_BIND` in `.env` only change the host side of the port mapping.

## Update

```sh
cd ~/discord-relay-oled
git pull                      # picks up compose.yaml changes
docker compose pull && docker compose up -d
docker image prune -f
```

Pin a version with `RELAY_TAG=0.1.0` in `.env`. Without it, compose pulls `latest`.

## Build on the box instead

If GHCR is unreachable, or you want to run an untagged commit:

```sh
docker compose up -d --build
```

## Logs and state

```sh
docker compose logs -f --tail 100
docker compose ps
curl -s http://<lan-box>:8790/healthz
docker compose exec relay grep -E 'VmRSS|VmHWM' /proc/1/status    # relay memory
```

## Release

Push a tag; the `image` workflow builds and pushes it. Plain pushes publish nothing.

```sh
git tag -a v0.1.1 -m v0.1.1 && git push origin v0.1.1
```
