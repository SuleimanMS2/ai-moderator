"""Точка входа: FastAPI-приложение."""

import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.config import settings
from app.db import init_db
from app.routers import admin, api, zoom

PUBLIC = Path(__file__).resolve().parent.parent / "public"


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()  # миграции Alembic + демо-данные
    yield


app = FastAPI(title="AI-модератор эфиров", version="1.0.0", lifespan=lifespan)
app.include_router(api.router)
app.include_router(admin.router)
app.include_router(zoom.router)


@app.get("/api/health")
def health():
    return {"status": "ok", "ai_on_server": bool(settings.anthropic_api_key), "model": settings.moderator_model}


@app.get("/admin", include_in_schema=False)
def admin_page():
    # Сам файл отдаёт CDN (Vercel) или StaticFiles (локально)
    return RedirectResponse("/admin.html")


# Фронтенд (панель модератора и админка): статические файлы из public/.
# На Vercel папку public/ раздаёт CDN, поэтому монтируем только локально.
# Подключаем последним, чтобы маршруты /api имели приоритет.
if not os.getenv("VERCEL"):
    app.mount("/", StaticFiles(directory=PUBLIC, html=True), name="public")
