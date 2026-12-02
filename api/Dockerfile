# Tracebase API image for Cloud Run. Build from api/:  docker build -t tracebase-api .
# The same image runs the server (default CMD) and the migration job (python -m app.migrate).
FROM python:3.13-slim AS base

# uv, pinned to the version the lockfile was made with.
COPY --from=ghcr.io/astral-sh/uv:0.7.18 /uv /usr/local/bin/uv

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH"

WORKDIR /srv

# Dependencies first: this layer is reused until pyproject.toml or uv.lock change.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

COPY app ./app
COPY migrations ./migrations

# Never run as root in the container.
RUN useradd --system --uid 10001 tracebase
USER tracebase

# Cloud Run sends traffic to $PORT (8080 by default). Linux uses uvicorn's default event
# loop, which psycopg's async driver supports (the Windows-only app.serve isn't needed).
EXPOSE 8080
CMD ["sh", "-c", "exec uvicorn app.server:app --host 0.0.0.0 --port ${PORT:-8080} --proxy-headers --forwarded-allow-ips='*'"]
