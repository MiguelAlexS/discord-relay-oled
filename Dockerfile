# Build stage: install the locked dependencies and the package into a venv.
FROM python:3.12-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock README.md LICENSE ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
RUN uv sync --frozen --no-dev --no-editable

# Runtime stage: Python, ffmpeg and the venv. No uv, no sources, no .env.
FROM python:3.12-slim
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg \
 && rm -rf /var/lib/apt/lists/*

COPY --from=build /app/.venv /app/.venv
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1

# A new named volume copies this directory's ownership on first mount.
RUN mkdir /cache && chown nobody:nogroup /cache
ENV RELAY_CACHE_DIR=/cache
WORKDIR /app
EXPOSE 8790
USER nobody
CMD ["python", "-m", "relay"]
