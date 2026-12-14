"""FastAPI application factory.

Run locally with:  uv run uvicorn app.main:app --reload
"""

import logging

from fastapi import FastAPI

from app.api.router import api_router
from app.api.routes import health
from app.core.config import Settings, get_settings


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    logging.basicConfig(level=settings.log_level)

    app = FastAPI(
        title=settings.app_name,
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
