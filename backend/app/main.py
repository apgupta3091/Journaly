"""FastAPI application factory.

Run locally with:  uv run uvicorn app.main:app --reload
"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx2
from fastapi import FastAPI

from app.ai.client import build_llm_client
from app.api.router import api_router
from app.api.routes import health
from app.auth.dependencies import build_token_verifier
from app.core.config import Settings, get_settings
from app.db.session import create_engine, create_sessionmaker
from app.storage.audio import build_audio_storage


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    logging.basicConfig(level=settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # Startup: create the connection pool once per process. The engine connects lazily,
        # so the app still starts if the database is briefly unavailable.
        engine = create_engine(settings)
        app.state.sessionmaker = create_sessionmaker(engine)
        # One S3 client per process: boto3 clients are thread-safe and pool connections, and
        # building one is slow enough (it loads API models) that per-request would hurt.
        app.state.audio_storage = build_audio_storage(settings)
        # One Claude client per process, for the same reason (it pools HTTPS connections).
        llm_client = build_llm_client(settings)
        app.state.llm_client = llm_client
        # One HTTP client (its own connection pool) for fetching Cognito's signing keys.
        async with httpx2.AsyncClient(timeout=settings.jwks_fetch_timeout_seconds) as http:
            app.state.token_verifier = build_token_verifier(settings, http)
            yield
        # Shutdown: close pooled connections cleanly (ECS sends SIGTERM before stopping).
        await engine.dispose()
        await llm_client.aclose()

    app = FastAPI(
        title=settings.app_name,
        lifespan=lifespan,
        # Interactive docs are handy locally; don't publish them in production.
        docs_url=None if settings.is_production else "/docs",
        redoc_url=None,
        openapi_url=None if settings.is_production else "/openapi.json",
    )

    # /health sits outside the versioned prefix so load balancer config never has to change.
    app.include_router(health.router)
    app.include_router(api_router, prefix=settings.api_prefix)
    return app


app = create_app()
