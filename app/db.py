"""Подключение к базе данных и её подготовка при старте."""

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings
from app.models import BannedWord, Stream

ROOT = Path(__file__).resolve().parent.parent


def make_engine(url: str):
    # SQLite по умолчанию запрещает работу из разных потоков, FastAPI же работает в нескольких.
    # Neon работает через пул соединений (pgbouncer): подготовленные запросы там отключаем.
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {"prepare_threshold": None}
    return create_engine(url, connect_args=connect_args, pool_pre_ping=True)


engine = make_engine(settings.database_url)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def startup_lock(connection) -> None:
    """Если сервер стартует сразу в нескольких копиях, готовит базу одна, остальные ждут.

    Блокировка PostgreSQL снимается сама в конце транзакции. SQLite это не нужно.
    """
    if connection.dialect.name == "postgresql":
        connection.execute(text("SELECT pg_advisory_xact_lock(20261222)"))


def get_db():
    """Зависимость FastAPI: одна сессия БД на один запрос."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def run_migrations(bind_engine=None) -> None:
    """Применяет миграции Alembic (как команда `alembic upgrade head`)."""
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    cfg.attributes["configure_logger"] = False
    with (bind_engine or engine).begin() as connection:
        startup_lock(connection)
        cfg.attributes["connection"] = connection
        command.upgrade(cfg, "head")


def seed(db: Session) -> None:
    """Заполняет пустую базу: демо-эфир и стоп-слова по умолчанию."""
    from app.moderation.rules import DEFAULT_WORDS

    if db.scalar(select(Stream.id).limit(1)) is None:
        db.add(
            Stream(
                title="Демо-эфир: как найти первых клиентов",
                topic="Онлайн-урок о поиске первых клиентов: переписка, продажи, "
                "работа с возражениями. Вопросы о курсе, записи, домашке тоже по теме.",
            )
        )
    if db.scalar(select(BannedWord.id).limit(1)) is None:
        for word, category in DEFAULT_WORDS.items():
            db.add(BannedWord(word=word, category=category))
    db.commit()


def init_db() -> None:
    run_migrations()
    with SessionLocal() as db:
        startup_lock(db.connection())
        seed(db)
