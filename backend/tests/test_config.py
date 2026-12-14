import pytest

from app.core.config import Environment, Settings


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
