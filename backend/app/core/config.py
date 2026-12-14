"""Application settings.

All configuration comes from environment variables (12-factor style), prefixed with
``JOURNALY_``. Locally they can also be read from a ``.env`` file. On AWS, ECS injects them
into the container from the task definition and Secrets Manager.
"""

from enum import StrEnum
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Environment(StrEnum):
    LOCAL = "local"
    TEST = "test"
    DEV = "dev"
    PROD = "prod"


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
    database_url: str = "postgresql+asyncpg://journaly:journaly@localhost:5432/journaly"
    database_pool_size: int = 5

    @property
    def is_production(self) -> bool:
        return self.environment == Environment.PROD


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide settings, cached after the first call.

    Use it as a FastAPI dependency (``Depends(get_settings)``) so tests can override it.
    """
    return Settings()
