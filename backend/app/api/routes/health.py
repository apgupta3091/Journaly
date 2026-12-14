"""Health check endpoints.

- ``/health`` (liveness): is the process up? The AWS load balancer calls this, so it must
  stay cheap and must NOT touch the database. If it did, a database blip would make the
  load balancer kill every healthy container at once.
- ``/health/ready`` (readiness): can we actually serve requests, i.e. reach Postgres?
  Useful for deploy checks and debugging.
"""

import logging
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Environment, Settings, get_settings
from app.db.session import get_db_session

logger = logging.getLogger(__name__)

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: Literal["ok"]
    environment: Environment


class ReadinessResponse(BaseModel):
    status: Literal["ok"]
    database: Literal["ok"]


@router.get("/health")
def health(settings: Annotated[Settings, Depends(get_settings)]) -> HealthResponse:
    return HealthResponse(status="ok", environment=settings.environment)


@router.get(
    "/health/ready",
    responses={status.HTTP_503_SERVICE_UNAVAILABLE: {"description": "Database unreachable"}},
)
async def readiness(session: Annotated[AsyncSession, Depends(get_db_session)]) -> ReadinessResponse:
    try:
        await session.execute(text("SELECT 1"))
    except (SQLAlchemyError, OSError) as exc:
        # Log the details server-side; don't leak connection info to the caller.
        logger.warning("Readiness check failed: %s", exc)
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Database unavailable") from exc
    return ReadinessResponse(status="ok", database="ok")
