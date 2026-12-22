"""Таблицы базы данных (SQLAlchemy 2.0)."""

from datetime import datetime, timezone

from sqlalchemy import DateTime, Float, ForeignKey, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    """Текущее время в UTC без tzinfo: так одинаково работают SQLite и PostgreSQL."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class Stream(Base):
    """Эфир: у каждого эфира своя тема и свой чат."""

    __tablename__ = "streams"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    topic: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str | None] = mapped_column(String(64), nullable=True)  # id посетителя
    # Связь с внешней платформой: "zoom:{id подключения}:{ID встречи}"
    external_id: Mapped[str | None] = mapped_column(String(100), nullable=True, unique=True)
    # Закрытый эфир: виден только тем, у кого есть ключ этого подключения Zoom
    zoom_connection_id: Mapped[int | None] = mapped_column(ForeignKey("zoom_connections.id"), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    messages: Mapped[list["Message"]] = relationship(back_populates="stream")

    @property
    def private(self) -> bool:
        return self.zoom_connection_id is not None


class Message(Base):
    """Сообщение из чата эфира и решение модерации по нему."""

    __tablename__ = "messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    stream_id: Mapped[int] = mapped_column(ForeignKey("streams.id"), index=True)
    author: Mapped[str] = mapped_column(String(100))
    text: Mapped[str] = mapped_column(Text)

    # Решение автоматической проверки
    decision: Mapped[str] = mapped_column(String(20))  # allow | hide | escalate
    category: Mapped[str] = mapped_column(String(20))  # ok | insult | spam | off_topic | dangerous
    reason: Mapped[str] = mapped_column(Text, default="")
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    checked_by: Mapped[str] = mapped_column(String(10))  # ai | rules
    matched_words: Mapped[str] = mapped_column(Text, default="")  # через запятую

    # Решение модератора-человека: None, approved (показать), rejected (скрыть)
    review: Mapped[str | None] = mapped_column(String(10), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    reviewed_by: Mapped[str | None] = mapped_column(String(64), nullable=True)  # id посетителя

    # Кто и как отправил: demo (кнопка демо), panel (написал в панели), api (внешний вызов API), zoom
    source: Mapped[str] = mapped_column(String(10), default="api", server_default="api")
    # ID сообщения во внешней платформе (Zoom message_id) и что мы там сделали
    external_id: Mapped[str | None] = mapped_column(String(100), nullable=True, unique=True)
    external_action: Mapped[str | None] = mapped_column(String(30), nullable=True)  # deleted | delete_failed
    client_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)

    stream: Mapped[Stream] = relationship(back_populates="messages")

    @property
    def visible(self) -> bool:
        """Видно ли сообщение зрителям сейчас."""
        if self.review == "approved":
            return True
        if self.review == "rejected":
            return False
        return self.decision == "allow"


class ZoomConnection(Base):
    """Подключение Zoom одной школы: ключи её приложения Zoom и доступ к её эфирам."""

    __tablename__ = "zoom_connections"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    access_hash: Mapped[str] = mapped_column(String(64), unique=True)  # хэш ключа доступа, сам ключ не храним
    webhook_key: Mapped[str] = mapped_column(String(64), unique=True)  # случайная часть адреса вебхука
    account_id: Mapped[str] = mapped_column(String(100))
    client_id: Mapped[str] = mapped_column(String(100))
    client_secret_enc: Mapped[str] = mapped_column(Text)  # зашифровано, см. crypto.py
    webhook_secret_enc: Mapped[str] = mapped_column(Text)  # зашифровано
    created_by: Mapped[str | None] = mapped_column(String(64), nullable=True)  # id посетителя
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    validated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # Zoom подтвердил адрес
    last_message_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_error: Mapped[str] = mapped_column(Text, default="", server_default="")  # последняя ошибка удаления


class BannedWord(Base):
    """Слово из стоп-листа для проверки по правилам. Админ может менять список."""

    __tablename__ = "banned_words"

    id: Mapped[int] = mapped_column(primary_key=True)
    word: Mapped[str] = mapped_column(String(100), unique=True)
    category: Mapped[str] = mapped_column(String(20))  # insult | spam | dangerous
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Client(Base):
    """Посетитель: браузер с панелью (id из localStorage) или внешний клиент API (id по IP).

    Нужен владельцу сервиса: сколько людей пользуется и как они пробовали MVP.
    """

    __tablename__ = "clients"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    kind: Mapped[str] = mapped_column(String(10), default="panel", server_default="panel")  # panel | api
    user_agent: Mapped[str] = mapped_column(String(300), default="", server_default="")
    first_seen: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_seen: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
