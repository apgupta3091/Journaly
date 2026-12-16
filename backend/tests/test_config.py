import pytest

from app.core.config import AuthMode, Environment, Settings


@pytest.fixture(autouse=True)
def _cognito_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    """Most tests here are about other settings: start from a valid auth config."""
    monkeypatch.setenv("JOURNALY_AUTH_MODE", "cognito")
    for name, value in COGNITO_ENV.items():
        monkeypatch.setenv(name, value)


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
