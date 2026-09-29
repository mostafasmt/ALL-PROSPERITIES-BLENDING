"""Configuration (environment variables prefixed ``APB_``)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="APB_", env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./apb.db"
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    max_upload_mb: float = 20.0
    max_request_items: int = 500  # components / points / streams per request
    log_level: str = "INFO"
    log_json: bool = True
    seed_demo_project: bool = True
    static_dir: Path | None = None  # built frontend (served at /) when set and present
    default_actor: str = "local-user"
    record_history: bool = True


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
