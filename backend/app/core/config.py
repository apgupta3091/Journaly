"""Application settings.

All configuration comes from environment variables (12-factor style), prefixed with
``JOURNALY_``. Locally they can also be read from a ``.env`` file. On AWS, ECS injects them
into the container from the task definition and Secrets Manager.
"""

import re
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


class AuthMode(StrEnum):
    # Verify real Cognito access tokens. The only mode allowed in dev and prod.
    COGNITO = "cognito"
    # Local/test only: the bearer token IS the user's ID (e.g. "Bearer alice"). No signature.
    FAKE = "fake"


# Cognito user pool IDs look like "us-east-1_AbC123xyz": the region, "_", then an ID.
COGNITO_POOL_ID_PATTERN = re.compile(r"^(?P<region>[a-z]{2}(-[a-z]+)+-\d)_[0-9A-Za-z]+$")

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

    # Auth. Cognito mode is the default, so forgetting to configure auth fails startup
    # (missing pool ID) instead of silently letting everyone in.
    auth_mode: AuthMode = AuthMode.COGNITO
    cognito_user_pool_id: str | None = Field(default=None, pattern=COGNITO_POOL_ID_PATTERN.pattern)
    cognito_app_client_id: str | None = None
    # Signing keys (JWKS) are cached in memory. Refetch them after this many seconds so a
    # key Cognito has retired stops being accepted.
    jwks_cache_ttl_seconds: float = Field(default=3600, gt=0)
    # A token with an unknown key ID triggers a refetch, but at most this often. Otherwise
    # anyone could make us hammer Cognito by sending tokens with random key IDs.
    jwks_min_refresh_interval_seconds: float = Field(default=60, ge=0)
    jwks_fetch_timeout_seconds: float = Field(default=5, gt=0)

    @model_validator(mode="after")
    def _check_auth_config(self) -> Self:
        if self.auth_mode == AuthMode.FAKE:
            # Two separate settings must both be wrong before fake auth can reach AWS.
            if self.environment not in (Environment.LOCAL, Environment.TEST):
                raise ValueError(
                    f"JOURNALY_AUTH_MODE=fake is not allowed when environment is {self.environment}"
                )
        elif not (self.cognito_user_pool_id and self.cognito_app_client_id):
            raise ValueError(
                "JOURNALY_COGNITO_USER_POOL_ID and JOURNALY_COGNITO_APP_CLIENT_ID must be set"
                " when JOURNALY_AUTH_MODE is cognito (use JOURNALY_AUTH_MODE=fake locally)"
            )
        return self

    @property
    def cognito_issuer(self) -> str:
        """The ``iss`` claim Cognito puts in tokens. The JWKS lives under this URL too."""
        match = COGNITO_POOL_ID_PATTERN.match(self.cognito_user_pool_id or "")
        if match is None:  # only reachable in fake mode, where nothing should call this
            raise RuntimeError("cognito_user_pool_id is not set")
        region = match["region"]
        return f"https://cognito-idp.{region}.amazonaws.com/{self.cognito_user_pool_id}"

    @property
    def cognito_jwks_url(self) -> str:
        return f"{self.cognito_issuer}/.well-known/jwks.json"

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
