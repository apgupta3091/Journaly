"""Health check endpoint.

The AWS load balancer (ALB) calls this to decide whether a container should receive
traffic. Keep it cheap: no database or network calls here. A deeper readiness check
comes later, once there is a database.
"""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.core.config import Environment, Settings, get_settings

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: Literal["ok"]
    environment: Environment


@router.get("/health")
def health(settings: Annotated[Settings, Depends(get_settings)]) -> HealthResponse:
    return HealthResponse(status="ok", environment=settings.environment)
