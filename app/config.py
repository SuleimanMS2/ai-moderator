"""Настройки приложения. Читаются из переменных окружения или файла .env."""

import os

from pydantic_settings import BaseSettings, SettingsConfigDict


def _default_database_url() -> str:
    # На Vercel диск только для чтения, писать можно лишь в /tmp.
    if os.getenv("VERCEL"):
        return "sqlite:////tmp/moderator.db"
    return "sqlite:///./moderator.db"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = _default_database_url()
    anthropic_api_key: str = ""
    moderator_model: str = "claude-opus-5-5"
    admin_token: str = ""


settings = Settings()
