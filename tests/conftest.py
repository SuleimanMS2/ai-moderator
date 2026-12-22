import os
import tempfile
from pathlib import Path

# Настройки читаются при импорте приложения, поэтому задаём их до импорта
_tmp = Path(tempfile.mkdtemp()) / "test.db"
# TEST_DATABASE_URL: прогнать те же тесты на PostgreSQL. Только пустая тестовая база, таблицы удаляются!
os.environ["DATABASE_URL"] = os.getenv("TEST_DATABASE_URL") or f"sqlite:///{_tmp.as_posix()}"
os.environ["ADMIN_TOKEN"] = "test-token"
os.environ["ANTHROPIC_API_KEY"] = ""  # тесты никогда не ходят в настоящий Claude API
# Локальный .env не должен влиять на тесты: Zoom включаем только там, где нужно
for name in ("ZOOM_WEBHOOK_SECRET", "ZOOM_ACCOUNT_ID", "ZOOM_CLIENT_ID", "ZOOM_CLIENT_SECRET"):
    os.environ[name] = ""

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.db import engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Base  # noqa: E402


@pytest.fixture
def client():
    # Чистая база на каждый тест: удаляем таблицы, при старте приложения миграции создадут их снова
    Base.metadata.drop_all(engine)
    with engine.begin() as conn:
        conn.execute(text("DROP TABLE IF EXISTS alembic_version"))
    with TestClient(app) as c:
        yield c


@pytest.fixture
def stream_id(client):
    return client.get("/api/streams").json()[0]["id"]


ADMIN = {"X-Admin-Token": "test-token"}
