# syntax=docker/dockerfile:1

# ---------- Stage 1: builder ----------
# Installs dependencies into a virtualenv. The tooling (uv, caches) stays in this stage
# and never ships in the final image.
FROM python:3.12-slim AS builder

# Copy a pinned uv binary from its official image instead of pip-installing it.
COPY --from=ghcr.io/astral-sh/uv:0.13.15 /uv /bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=0

WORKDIR /app

# Install dependencies BEFORE copying source code. Docker caches each layer, so this
# expensive step only re-runs when pyproject.toml or uv.lock change, not on every code edit.
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    uv sync --locked --no-dev

# ---------- Stage 2: runtime ----------
# Same base image (so the venv's python symlinks still resolve), minus build tooling.
FROM python:3.12-slim AS runtime

# Run as an unprivileged user: if the app is compromised, the attacker isn't root.
RUN groupadd --system app && useradd --system --gid app --no-create-home app

WORKDIR /app
COPY --from=builder --chown=app:app /app/.venv /app/.venv
COPY --chown=app:app app ./app
# Migrations ship in the image so the deploy pipeline can run `alembic upgrade head` as a
# one-off task using the exact code being deployed.
COPY --chown=app:app alembic.ini ./
COPY --chown=app:app alembic ./alembic

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

USER app
EXPOSE 8000

# Used by docker / docker-compose. (On AWS, the load balancer does its own health check.)
HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8000/health', timeout=2)"]

# Exec form (a JSON list) makes uvicorn PID 1, so it receives SIGTERM directly and shuts
# down gracefully when ECS stops the task.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
# The Lambda workers reuse this same image (one build, one set of dependencies) and only
# override the command to point at app.workers.lambda_handler.handler. PR 13 adds the
# Lambda runtime interface client and that override alongside the Terraform for the queue.

