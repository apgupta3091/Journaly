import pytest

from app.core.config import Environment, Settings


def test_settings_read_prefixed_env_vars(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JOURNALY_ENVIRONMENT", "dev")
    monkeypatch.setenv("JOURNALY_LOG_LEVEL", "DEBUG")

    settings = Settings(_env_file=None)

    assert settings.environment == Environment.DEV
    assert settings.log_level == "DEBUG"


def test_invalid_environment_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JOURNALY_ENVIRONMENT", "staging")

    with pytest.raises(ValueError):
        Settings(_env_file=None)
