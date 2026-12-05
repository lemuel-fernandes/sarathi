from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="SARATHI_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    environment: str = "local"
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    log_level: str = "INFO"

    database_url: str = "postgresql+psycopg://sarathi:sarathi@localhost:5432/sarathi"
    redis_url: str = "redis://localhost:6379/0"
    broker_bootstrap: str = "localhost:9092"
    broker_client_id: str = "sarathi"
    broker_consumer_group: str = "sarathi-consumers"
    event_topic_prefix: str = "sarathi"

    health_check_timeout_seconds: float = 0.5
    feature_max_entries_per_key: int = 500_000
    model_dir: Path = Path("data/models")
    packs_root: Path = Path("packs")
    data_dir: Path = Path("data")
    persistence_backend: Literal["memory", "postgres"] = "memory"
    otel_endpoint: str | None = None
    otel_service_name: str = "sarathi-api"
    policy_backend: Literal["lexical", "qdrant"] = "lexical"
    qdrant_url: str = "http://localhost:6333"
    qdrant_api_key: str | None = None


@lru_cache
def get_settings() -> Settings:
    return Settings()
