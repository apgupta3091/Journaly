import pytest
from pydantic import ValidationError
from sqlalchemy.engine import make_url

from app.core.config import AuthMode, Environment, Settings


@pytest.fixture(autouse=True)
def _cognito_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    """Most tests here are about other settings: start from a valid auth config."""
    monkeypatch.setenv("JOURNALY_AUTH_MODE", "cognito")
    for name, value in COGNITO_ENV.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("JOURNALY_AUDIO_BUCKET", "journaly-audio-test")
    monkeypatch.delenv("JOURNALY_S3_ENDPOINT_URL", raising=False)
    monkeypatch.delenv("JOURNALY_SQS_ENDPOINT_URL", raising=False)
    monkeypatch.delenv("JOURNALY_DATABASE_URL", raising=False)
    for name in DB_PARTS_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv("JOURNALY_DB_PORT", raising=False)


def test_settings_read_prefixed_env_vars(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JOURNALY_ENVIRONMENT", "dev")
    monkeypatch.setenv("JOURNALY_LOG_LEVEL", "DEBUG")
    monkeypatch.setenv("JOURNALY_DATABASE_URL", "postgresql+asyncpg://app:secret@db:5432/journaly")

    settings = Settings(_env_file=None)

    assert settings.environment == Environment.DEV
    assert settings.log_level == "DEBUG"


def test_invalid_environment_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JOURNALY_ENVIRONMENT", "staging")

    with pytest.raises(ValueError):
        Settings(_env_file=None)


@pytest.mark.parametrize("environment", ["dev", "prod"])
def test_deployed_environments_require_database_url(
    monkeypatch: pytest.MonkeyPatch, environment: str
) -> None:
    monkeypatch.setenv("JOURNALY_ENVIRONMENT", environment)
    monkeypatch.delenv("JOURNALY_DATABASE_URL", raising=False)

    with pytest.raises(ValueError, match="JOURNALY_DATABASE_URL must be set"):
        Settings(_env_file=None)


def test_deployed_environment_accepts_explicit_database_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("JOURNALY_ENVIRONMENT", "prod")
    monkeypatch.setenv("JOURNALY_DATABASE_URL", "postgresql+asyncpg://app:secret@rds:5432/journaly")

    assert Settings(_env_file=None).environment == Environment.PROD


# ---------------------------------------------------------------- database URL from parts

# Shaped like an RDS-generated password: every character that has a meaning inside a URL.
TRICKY_PASSWORD = "p@ss/w:rd%2F#?&=x"
DB_PARTS_ENV = {
    "JOURNALY_DB_HOST": "journaly-dev.abc123.us-east-1.rds.amazonaws.com",
    "JOURNALY_DB_NAME": "journaly",
    "JOURNALY_DB_USER": "journaly_admin",
    "JOURNALY_DB_PASSWORD": TRICKY_PASSWORD,
}


def assert_password_hidden(error: ValidationError) -> None:
    # str(error) is what a crashed startup prints to the logs. Pydantic would add the inputs
    # as "input_value=..." (only cut short by length, so a password can still slip through);
    # hide_input_in_errors drops them entirely.
    assert TRICKY_PASSWORD not in str(error)
    assert "input_value" not in str(error)


def set_db_parts(monkeypatch: pytest.MonkeyPatch, **overrides: str) -> None:
    for name, value in (DB_PARTS_ENV | overrides).items():
        monkeypatch.setenv(name, value)


def test_database_url_is_built_from_parts(monkeypatch: pytest.MonkeyPatch) -> None:
    set_db_parts(monkeypatch)
    monkeypatch.setenv("JOURNALY_DB_PORT", "6543")

    url = make_url(Settings(_env_file=None).database_url)

    assert url.drivername == "postgresql+asyncpg"
    assert url.host == DB_PARTS_ENV["JOURNALY_DB_HOST"]
    assert url.port == 6543
    assert url.database == "journaly"
    assert url.username == "journaly_admin"
    # Parsing the URL back yields the exact password: the special characters were escaped.
    assert url.password == TRICKY_PASSWORD
    # Local Postgres in Docker has no TLS, so TLS is only requested when deployed.
    assert "ssl" not in url.query


@pytest.mark.parametrize("environment", ["dev", "prod"])
def test_deployed_url_from_parts_requires_tls(
    monkeypatch: pytest.MonkeyPatch, environment: str
) -> None:
    # Also proves the deployed-env guard accepts a URL assembled from parts.
    monkeypatch.setenv("JOURNALY_ENVIRONMENT", environment)
    set_db_parts(monkeypatch)

    url = make_url(Settings(_env_file=None).database_url)

    assert url.port == 5432
    assert url.password == TRICKY_PASSWORD
    assert url.query["ssl"] == "require"


def test_explicit_database_url_wins_over_parts(monkeypatch: pytest.MonkeyPatch) -> None:
    set_db_parts(monkeypatch)
    monkeypatch.setenv("JOURNALY_DATABASE_URL", DEPLOYED_DB)

    assert Settings(_env_file=None).database_url == DEPLOYED_DB


@pytest.mark.parametrize("missing", list(DB_PARTS_ENV))
def test_partial_database_parts_are_rejected(monkeypatch: pytest.MonkeyPatch, missing: str) -> None:
    set_db_parts(monkeypatch)
    monkeypatch.delenv(missing)

    with pytest.raises(ValidationError, match=f"missing: {missing}") as exc_info:
        Settings(_env_file=None)

    assert_password_hidden(exc_info.value)


def test_empty_password_counts_as_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    # ECS would inject "" if the secret had no password key; treat that as missing too.
    set_db_parts(monkeypatch, JOURNALY_DB_PASSWORD="")

    with pytest.raises(ValidationError, match="missing: JOURNALY_DB_PASSWORD"):
        Settings(_env_file=None)


def test_db_password_never_shows_in_repr(monkeypatch: pytest.MonkeyPatch) -> None:
    set_db_parts(monkeypatch)

    settings = Settings(_env_file=None)

    assert TRICKY_PASSWORD not in repr(settings)
    assert TRICKY_PASSWORD not in str(settings)
    assert settings.db_password is not None
    assert settings.db_password.get_secret_value() == TRICKY_PASSWORD


def test_password_not_echoed_when_another_setting_is_invalid(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A failing model validator makes pydantic echo ALL inputs, password included, unless
    # hide_input_in_errors is on. Fake auth in dev is one such failure.
    set_db_parts(monkeypatch)
    monkeypatch.setenv("JOURNALY_ENVIRONMENT", "dev")
    monkeypatch.setenv("JOURNALY_AUTH_MODE", "fake")

    with pytest.raises(ValidationError, match="fake is not allowed") as exc_info:
        Settings(_env_file=None)

    assert_password_hidden(exc_info.value)


@pytest.mark.parametrize("environment", ["dev", "prod"])
def test_deployed_environments_refuse_local_default_without_parts(
    monkeypatch: pytest.MonkeyPatch, environment: str
) -> None:
    monkeypatch.setenv("JOURNALY_ENVIRONMENT", environment)

    with pytest.raises(ValidationError, match="or JOURNALY_DB_HOST"):
        Settings(_env_file=None)


def test_pool_size_must_be_positive(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JOURNALY_DATABASE_POOL_SIZE", "0")

    with pytest.raises(ValueError):
        Settings(_env_file=None)


# ---------------------------------------------------------------- auth settings

COGNITO_ENV = {
    "JOURNALY_COGNITO_USER_POOL_ID": "us-west-2_AbC123xyz",
    "JOURNALY_COGNITO_APP_CLIENT_ID": "client123",
}


def test_cognito_is_the_default_auth_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("JOURNALY_AUTH_MODE", raising=False)
    for name, value in COGNITO_ENV.items():
        monkeypatch.setenv(name, value)

    settings = Settings(_env_file=None)

    assert settings.auth_mode == AuthMode.COGNITO
    assert settings.cognito_issuer == (
        "https://cognito-idp.us-west-2.amazonaws.com/us-west-2_AbC123xyz"
    )
    assert settings.cognito_jwks_url.endswith("/us-west-2_AbC123xyz/.well-known/jwks.json")


def test_cognito_mode_requires_pool_and_client(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JOURNALY_AUTH_MODE", "cognito")
    monkeypatch.delenv("JOURNALY_COGNITO_USER_POOL_ID", raising=False)

    with pytest.raises(ValueError, match="JOURNALY_COGNITO_USER_POOL_ID"):
        Settings(_env_file=None)


@pytest.mark.parametrize(
    "pool_id", ["evil.example.com/x_1", "us-east-1", "us-east-1_", "us-east-1_ab/../x"]
)
def test_malformed_pool_id_is_rejected(monkeypatch: pytest.MonkeyPatch, pool_id: str) -> None:
    # The pool ID ends up in the JWKS URL we fetch keys from, so only accept the real shape.
    monkeypatch.setenv("JOURNALY_AUTH_MODE", "cognito")
    monkeypatch.setenv("JOURNALY_COGNITO_APP_CLIENT_ID", "client123")
    monkeypatch.setenv("JOURNALY_COGNITO_USER_POOL_ID", pool_id)

    with pytest.raises(ValueError):
        Settings(_env_file=None)


@pytest.mark.parametrize("environment", ["local", "test"])
def test_fake_auth_allowed_locally(monkeypatch: pytest.MonkeyPatch, environment: str) -> None:
    monkeypatch.setenv("JOURNALY_ENVIRONMENT", environment)
    monkeypatch.setenv("JOURNALY_AUTH_MODE", "fake")

    assert Settings(_env_file=None).auth_mode == AuthMode.FAKE


@pytest.mark.parametrize("environment", ["dev", "prod"])
def test_fake_auth_refused_when_deployed(monkeypatch: pytest.MonkeyPatch, environment: str) -> None:
    monkeypatch.setenv("JOURNALY_ENVIRONMENT", environment)
    monkeypatch.setenv("JOURNALY_DATABASE_URL", "postgresql+asyncpg://app:secret@rds:5432/journaly")
    monkeypatch.setenv("JOURNALY_AUTH_MODE", "fake")
    for name, value in COGNITO_ENV.items():
        monkeypatch.setenv(name, value)

    with pytest.raises(ValueError, match="JOURNALY_AUTH_MODE=fake is not allowed"):
        Settings(_env_file=None)


# ---------------------------------------------------------------- audio settings

DEPLOYED_DB = "postgresql+asyncpg://app:secret@rds:5432/journaly"


@pytest.mark.parametrize("environment", ["dev", "prod"])
def test_deployed_environments_require_audio_bucket(
    monkeypatch: pytest.MonkeyPatch, environment: str
) -> None:
    monkeypatch.setenv("JOURNALY_ENVIRONMENT", environment)
    monkeypatch.setenv("JOURNALY_DATABASE_URL", DEPLOYED_DB)
    monkeypatch.delenv("JOURNALY_AUDIO_BUCKET")

    with pytest.raises(ValueError, match="JOURNALY_AUDIO_BUCKET must be set"):
        Settings(_env_file=None)


def test_audio_bucket_optional_locally(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JOURNALY_ENVIRONMENT", "local")
    monkeypatch.delenv("JOURNALY_AUDIO_BUCKET")

    assert Settings(_env_file=None).audio_bucket is None


@pytest.mark.parametrize("environment", ["dev", "prod"])
def test_s3_endpoint_override_refused_when_deployed(
    monkeypatch: pytest.MonkeyPatch, environment: str
) -> None:
    monkeypatch.setenv("JOURNALY_ENVIRONMENT", environment)
    monkeypatch.setenv("JOURNALY_DATABASE_URL", DEPLOYED_DB)
    monkeypatch.setenv("JOURNALY_S3_ENDPOINT_URL", "http://evil.example.com")

    with pytest.raises(ValueError, match="JOURNALY_S3_ENDPOINT_URL is not allowed"):
        Settings(_env_file=None)


def test_s3_endpoint_override_allowed_locally(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JOURNALY_S3_ENDPOINT_URL", "http://localhost:4566")

    assert Settings(_env_file=None).s3_endpoint_url == "http://localhost:4566"


@pytest.mark.parametrize("seconds", ["30", "7200"])
def test_upload_url_expiry_is_bounded(monkeypatch: pytest.MonkeyPatch, seconds: str) -> None:
    monkeypatch.setenv("JOURNALY_AUDIO_UPLOAD_URL_EXPIRY_SECONDS", seconds)

    with pytest.raises(ValueError):
        Settings(_env_file=None)


# ---------------------------------------------------------------- worker settings


@pytest.mark.parametrize("environment", ["dev", "prod"])
def test_sqs_endpoint_override_refused_when_deployed(
    monkeypatch: pytest.MonkeyPatch, environment: str
) -> None:
    monkeypatch.setenv("JOURNALY_ENVIRONMENT", environment)
    monkeypatch.setenv("JOURNALY_DATABASE_URL", DEPLOYED_DB)
    monkeypatch.setenv("JOURNALY_SQS_ENDPOINT_URL", "http://evil.example.com")

    with pytest.raises(ValueError, match="JOURNALY_SQS_ENDPOINT_URL is not allowed"):
        Settings(_env_file=None)


def test_sqs_endpoint_override_allowed_locally(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JOURNALY_SQS_ENDPOINT_URL", "http://localhost:4566")

    assert Settings(_env_file=None).sqs_endpoint_url == "http://localhost:4566"


def test_llm_model_override_must_be_a_bedrock_id(monkeypatch: pytest.MonkeyPatch) -> None:
    # A first-party ID would only fail later, on the first call, with a 400 from Bedrock.
    monkeypatch.setenv("JOURNALY_LLM_MODEL_OVERRIDE", "claude-opus-5-5")
    with pytest.raises(ValueError):
        Settings(_env_file=None)

    monkeypatch.setenv("JOURNALY_LLM_MODEL_OVERRIDE", "anthropic.claude-haiku-5-5")
    assert Settings(_env_file=None).llm_model_override == "anthropic.claude-haiku-5-5"
