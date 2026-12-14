"""Application settings.

All configuration comes from environment variables (12-factor style), prefixed with
``JOURNALY_``. Locally they can also be read from a ``.env`` file. On AWS, ECS injects them
into the container from the task definition and Secrets Manager.
"""

from enum import StrEnum
from functools import lru_cache
from typing import Self

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Environment(StrEnum):
    LOCAL = "local"
    TEST = "test"
    DEV = "dev"
    PROD = "prod"


LOCAL_DATABASE_URL = "postgresql+asyncpg://journaly:journaly@localhost:5432/journaly"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="JOURNALY_",
        env_file=".env",
        extra="ignore",
    )

    app_name: str = "Journaly API"
    environment: Environment = Environment.LOCAL
    log_level: str = "INFO"
    api_prefix: str = "/api/v1"

    # SQLAlchemy URL. "+asyncpg" picks the async driver. The default matches docker-compose
    # (Postgres published on localhost); in AWS it comes from Secrets Manager.
    database_url: str = LOCAL_DATABASE_URL
    # Per process: up to pool_size + max_overflow connections. Size RDS max_connections
    # against (this total) x (number of ECS tasks).
    database_pool_size: int = Field(default=5, ge=1)
    database_max_overflow: int = Field(default=5, ge=0)
    # Seconds. Fail fast instead of hanging when Postgres is unreachable or a query is stuck.
    database_connect_timeout: float = Field(default=5.0, gt=0)
    database_command_timeout: float = Field(default=30.0, gt=0)

    @model_validator(mode="after")
    def _require_real_database_outside_local(self) -> Self:
        # On AWS, a missing JOURNALY_DATABASE_URL should stop the container at startup, not
        # surface later as a confusing failure on the first request.
        deployed = self.environment in (Environment.DEV, Environment.PROD)
        if deployed and self.database_url == LOCAL_DATABASE_URL:
            raise ValueError(
                f"JOURNALY_DATABASE_URL must be set when environment is {self.environment}"
            )
        return self

    @property
    def is_production(self) -> bool:
        return self.environment == Environment.PROD


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide settings, cached after the first call.

    Use it as a FastAPI dependency (``Depends(get_settings)``) so tests can override it.
    """
    return Settings()
