"""Environment configuration. Explicit environment variables take precedence over .env."""
import os
from dataclasses import dataclass, field
from pathlib import Path


def env_file(path):
    values = {}
    if Path(path).exists():
        for number, line in enumerate(Path(path).read_text(encoding="utf-8-sig").splitlines(), 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            key, sep, value = line.partition("=")
            if not sep or not key.strip().isidentifier():
                raise ValueError(f"{path} line {number}: expected NAME=value")
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
                value = value[1:-1]
            values[key.strip()] = value
    return values


@dataclass(frozen=True)
class Config:
    token: str = field(repr=False)
    guilds: frozenset[int]
    host: str
    port: int
    history: int
    idle_grace_s: int
    media_max_px: int
    media_cache_mb: int
    cache_dir: Path

    @classmethod
    def load(cls):
        values = env_file(".env") | os.environ.copy()
        token = values.get("DISCORD_TOKEN", "").strip()
        if not token:
            raise ValueError("Set DISCORD_TOKEN in .env or the environment")

        def integer(key, default, minimum=1, maximum=None):
            value = int(values.get(key, default))
            if value < minimum or (maximum is not None and value > maximum):
                raise ValueError(f"{key} outside supported range")
            return value

        return cls(token, frozenset(int(x) for x in values.get("RELAY_GUILDS", "").split(",") if x.strip()),
                   values.get("RELAY_HOST", "0.0.0.0"), integer("RELAY_PORT", 8790, maximum=65535),
                   integer("RELAY_HISTORY", 10), integer("RELAY_IDLE_GRACE_S", 60, 0),
                   integer("RELAY_MEDIA_MAX_PX", 720), integer("RELAY_MEDIA_CACHE_MB", 200),
                   Path(values.get("RELAY_CACHE_DIR", "./cache")))
