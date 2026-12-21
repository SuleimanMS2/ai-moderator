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
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    messages: Mapped[list["Message"]] = relationship(back_populates="stream")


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

    client_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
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


class BannedWord(Base):
    """Слово из стоп-листа для проверки по правилам. Админ может менять список."""

    __tablename__ = "banned_words"

    id: Mapped[int] = mapped_column(primary_key=True)
    word: Mapped[str] = mapped_column(String(100), unique=True)
    category: Mapped[str] = mapped_column(String(20))  # insult | spam | dangerous
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Client(Base):
    """Браузер, который открывал панель. Нужен для счётчика «сколько людей пользуется»."""

    __tablename__ = "clients"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    first_seen: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_seen: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
