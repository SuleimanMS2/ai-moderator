"""Настройки приложения. Читаются из переменных окружения или файла .env."""

import os

from pydantic import field_validator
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

    # Zoom (необязательно). Secret Token из раздела Event Subscriptions приложения Zoom
    zoom_webhook_secret: str = ""
    # Server-to-Server OAuth приложение Zoom: нужно, чтобы удалять сообщения из чата
    zoom_account_id: str = ""
    zoom_client_id: str = ""
    zoom_client_secret: str = ""

    @field_validator("database_url")
    @classmethod
    def use_psycopg_driver(cls, url: str) -> str:
        # Neon и Heroku дают адрес вида postgres://..., SQLAlchemy нужен драйвер явно
        for prefix in ("postgres://", "postgresql://"):
            if url.startswith(prefix):
                return "postgresql+psycopg://" + url[len(prefix):]
        return url


settings = Settings()
