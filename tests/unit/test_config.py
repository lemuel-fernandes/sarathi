from core.config import Settings


def test_defaults_are_local_friendly() -> None:
    settings = Settings(_env_file=None)

    assert settings.environment == "local"
    assert settings.api_port == 8000
    assert settings.database_url.startswith("postgresql+psycopg://")
    assert settings.redis_url.startswith("redis://")
    assert settings.health_check_timeout_seconds == 0.5


def test_environment_variables_override_defaults(monkeypatch) -> None:
    monkeypatch.setenv("SARATHI_API_PORT", "9100")
    monkeypatch.setenv("SARATHI_LOG_LEVEL", "debug")
    monkeypatch.setenv("SARATHI_REDIS_URL", "redis://cache:6380/1")

    settings = Settings(_env_file=None)

    assert settings.api_port == 9100
    assert settings.log_level == "debug"
    assert settings.redis_url == "redis://cache:6380/1"
