"""Application settings.

All configuration comes from environment variables (12-factor style), prefixed with
``JOURNALY_``. Locally they can also be read from a ``.env`` file. On AWS, ECS injects them
into the container from the task definition and Secrets Manager.
"""

import re
from enum import StrEnum
from functools import lru_cache
from typing import Self

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL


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
        # A validation error's message normally echoes the input values ("input_value=...").
        # Ours include DB passwords (and URLs containing them), and a failed start prints that
        # message straight into the container logs.
        hide_input_in_errors=True,
    )

    app_name: str = "Journaly API"
    environment: Environment = Environment.LOCAL
    log_level: str = "INFO"
    api_prefix: str = "/api/v1"

    # SQLAlchemy URL. "+asyncpg" picks the async driver. The default matches docker-compose
    # (Postgres published on localhost). On AWS it is built from the JOURNALY_DB_* parts below.
    # repr=False: it usually contains the password, so keep it out of repr(settings).
    database_url: str = Field(default=LOCAL_DATABASE_URL, repr=False)

    # Database URL parts. ECS injects these instead of a ready-made URL: RDS keeps the
    # generated user/password in Secrets Manager, and ECS can only copy a secret's JSON keys
    # into separate env vars (it can't template them into one string). When they're set and
    # JOURNALY_DATABASE_URL isn't, `_assemble_database_url` builds database_url from them.
    # SecretStr shows "**********" in repr/logs; call .get_secret_value() to read it.
    db_host: str | None = None
    db_port: int = Field(default=5432, ge=1, le=65535)
    db_name: str | None = None
    db_user: str | None = None
    db_password: SecretStr | None = None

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

    # Audio uploads (S3). AWS credentials are NOT settings: boto3 finds them itself (the ECS
    # task role on AWS, your ~/.aws profile or env vars locally), so no keys live in config.
    # Required in dev/prod. Unset locally means audio routes answer 503; text entries work.
    audio_bucket: str | None = None
    aws_region: str = "us-east-1"
    # Point S3 calls at LocalStack (e.g. http://localhost:4566). Local/test only.
    s3_endpoint_url: str | None = None
    # How long a presigned upload URL stays valid. Short, because anyone holding the URL can
    # upload with it; long enough to record-then-upload on a slow connection.
    audio_upload_url_expiry_seconds: int = Field(default=900, ge=60, le=3600)
    # 10 minutes of m4a at a typical 64-128 kbps is 5-10 MB. 50 MiB leaves room for WAV
    # while stopping someone from parking huge files in our bucket.
    audio_max_upload_bytes: int = Field(default=50 * 1024 * 1024, gt=0)

    # Background work (SQS). The queue `make worker` long-polls locally. On AWS, Lambda reads
    # the queue itself and hands us the messages, so the worker never needs this URL there.
    worker_queue_url: str | None = None
    # Point SQS calls at LocalStack (e.g. http://localhost:4566). Local/test only.
    sqs_endpoint_url: str | None = None

    # --- Claude on Amazon Bedrock (PR 14) ---
    # Per-task models and effort live in code (app/ai/tasks.py), where they're reviewed with
    # the prompts they serve. These settings only cover what differs per deployment. AWS
    # credentials are not settings here either: the SDK signs requests with the task role.
    # Region of the Bedrock endpoint. Unset = aws_region.
    bedrock_region: str | None = None
    # Force every task onto one model, e.g. to try a cheaper one in dev. Bedrock IDs carry an
    # "anthropic." prefix; a first-party ID ("claude-...") would be rejected with a 400.
    llm_model_override: str | None = Field(default=None, pattern=r"^anthropic\.[a-z0-9.-]+$")
    # Seconds per attempt. The SDK retries connection errors, 429s and 5xx by itself.
    llm_timeout_seconds: float = Field(default=120, gt=0)
    llm_max_retries: int = Field(default=2, ge=0, le=5)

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

    # Must stay defined BEFORE _require_real_database_outside_local: "after" validators run
    # in definition order, and that guard has to see the assembled URL.
    @model_validator(mode="after")
    def _assemble_database_url(self) -> Self:
        parts = {
            "JOURNALY_DB_HOST": self.db_host,
            "JOURNALY_DB_NAME": self.db_name,
            "JOURNALY_DB_USER": self.db_user,
            "JOURNALY_DB_PASSWORD": self.db_password,
        }
        # An explicitly set URL wins (it's in model_fields_set even when it came from an env
        # var), so local .env files and the test suite keep working unchanged.
        if "database_url" in self.model_fields_set or not any(parts.values()):
            return self
        # Half a config (say the secret failed to inject) should stop startup with a clear
        # message, not fall back to the local default. Only names are reported, never values.
        missing = [name for name, value in parts.items() if not value]
        if missing:
            raise ValueError(f"Incomplete database settings, missing: {', '.join(missing)}")
        assert self.db_password is not None  # for mypy; checked just above

        # TLS: Postgres 17 on RDS refuses unencrypted connections (rds.force_ssl=1), and the
        # traffic carries journal text. ssl=require encrypts without checking the server
        # certificate; verify-full would also need the RDS CA bundle baked into the image,
        # which is a later hardening step. Local/test Postgres in Docker has no TLS, so only
        # deployed environments ask for it. The option rides in the URL (asyncpg receives URL
        # query params as connect() arguments), so the app engine and Alembic both get it.
        deployed = self.environment in (Environment.DEV, Environment.PROD)
        # URL.create percent-escapes each part. RDS-generated passwords can contain "@", "/",
        # ":" or "%", which would corrupt a URL glued together with an f-string.
        url = URL.create(
            drivername="postgresql+asyncpg",
            username=self.db_user,
            password=self.db_password.get_secret_value(),
            host=self.db_host,
            port=self.db_port,
            database=self.db_name,
            query={"ssl": "require"} if deployed else {},
        )
        self.database_url = url.render_as_string(hide_password=False)
        return self

    @model_validator(mode="after")
    def _require_real_database_outside_local(self) -> Self:
        # On AWS, a missing JOURNALY_DATABASE_URL should stop the container at startup, not
        # surface later as a confusing failure on the first request.
        deployed = self.environment in (Environment.DEV, Environment.PROD)
        if deployed and self.database_url == LOCAL_DATABASE_URL:
            raise ValueError(
                f"JOURNALY_DATABASE_URL must be set when environment is {self.environment}"
                " (or JOURNALY_DB_HOST, _NAME, _USER and _PASSWORD)"
            )
        return self

    @model_validator(mode="after")
    def _check_audio_config(self) -> Self:
        deployed = self.environment in (Environment.DEV, Environment.PROD)
        if deployed and not self.audio_bucket:
            raise ValueError(
                f"JOURNALY_AUDIO_BUCKET must be set when environment is {self.environment}"
            )
        # An endpoint override sends users' audio, and requests signed with our AWS
        # credentials, to whatever host it names. On AWS the real S3 endpoint is always
        # right, so a value here can only be a mistake (or tampering): refuse to start.
        if deployed and self.s3_endpoint_url:
            raise ValueError(
                f"JOURNALY_S3_ENDPOINT_URL is not allowed when environment is {self.environment}"
            )
        return self

    @model_validator(mode="after")
    def _check_queue_config(self) -> Self:
        # Same reasoning as the S3 override: queue messages (and our signed requests) would go
        # to whatever host this names, so on AWS it can only be a mistake or tampering.
        deployed = self.environment in (Environment.DEV, Environment.PROD)
        if deployed and self.sqs_endpoint_url:
            raise ValueError(
                f"JOURNALY_SQS_ENDPOINT_URL is not allowed when environment is {self.environment}"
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
