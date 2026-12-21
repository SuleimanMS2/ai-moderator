"""Точка входа: FastAPI-приложение."""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.config import settings
from app.db import init_db
from app.routers import admin, api

PUBLIC = Path(__file__).resolve().parent.parent / "public"


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()  # миграции Alembic + демо-данные
    yield


app = FastAPI(title="AI-модератор эфиров", version="1.0.0", lifespan=lifespan)
app.include_router(api.router)
app.include_router(admin.router)


@app.get("/api/health")
def health():
    return {"status": "ok", "ai_on_server": bool(settings.anthropic_api_key), "model": settings.moderator_model}


@app.get("/", include_in_schema=False)
def panel():
    return FileResponse(PUBLIC / "index.html")


@app.get("/admin", include_in_schema=False)
def admin_page():
    return FileResponse(PUBLIC / "admin.html")


app.mount("/static", StaticFiles(directory=PUBLIC), name="static")
