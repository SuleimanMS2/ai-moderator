"""Pydantic-схемы: что API принимает и что отдаёт."""

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_serializer, field_validator

from app.integrations.zoom import parse_meeting_id


class UtcModel(BaseModel):
    """В базе время хранится в UTC без зоны, наружу отдаём с «+00:00»."""

    model_config = ConfigDict(from_attributes=True)

    @field_serializer("*", when_used="json", check_fields=False)
    def _utc(self, value):
        if isinstance(value, datetime) and value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc).isoformat()
        return value


class MessageIn(BaseModel):
    stream_id: int
    author: str = Field(min_length=1, max_length=100)
    text: str = Field(min_length=1, max_length=2000)
    # Откуда сообщение: demo (демо-режим панели), panel (написали в панели), api (внешняя система)
    source: Literal["demo", "panel", "api"] = "api"


class MessageOut(UtcModel):
    id: int
    stream_id: int
    author: str
    text: str
    decision: str
    category: str
    reason: str
    confidence: float
    checked_by: str
    matched_words: str
    review: str | None
    reviewed_at: datetime | None
    visible: bool
    source: str
    external_action: str | None
    created_at: datetime


class ReviewIn(BaseModel):
    action: Literal["approve", "reject"]  # approve: показать, reject: скрыть


class StreamIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    topic: str = Field(default="", max_length=2000)
    # Ссылка на встречу Zoom или её ID: сообщения чата попадут в этот эфир
    zoom_meeting: str | None = Field(default=None, max_length=500)

    @field_validator("zoom_meeting")
    @classmethod
    def to_meeting_id(cls, value: str | None) -> str | None:
        return parse_meeting_id(value) if value and value.strip() else None


class StreamOut(UtcModel):
    id: int
    title: str
    topic: str
    external_id: str | None
    private: bool  # эфир школы, виден только с её ключом
    created_at: datetime


class ZoomConnectionIn(BaseModel):
    """Ключи приложения Zoom (Server-to-Server OAuth)."""

    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=100)
    account_id: str = Field(min_length=5, max_length=100)
    client_id: str = Field(min_length=5, max_length=100)
    client_secret: str = Field(min_length=5, max_length=200)
    webhook_secret: str = Field(min_length=5, max_length=200)  # Secret Token


class ZoomConnectionOut(UtcModel):
    name: str
    webhook_path: str
    api_ok: bool  # Zoom принял ключи
    can_delete: bool  # есть право удалять сообщения
    api_error: str
    validated_at: datetime | None
    last_message_at: datetime | None
    last_error: str
    access_key: str | None = None  # только при создании


class StreamStats(BaseModel):
    total: int
    allowed: int
    hidden: int
    escalated: int
    pending: int  # escalate без решения модератора
    by_ai: int
    by_category: dict[str, int]


class WordIn(BaseModel):
    word: str = Field(min_length=2, max_length=100)
    category: Literal["insult", "spam", "dangerous"]


class WordOut(UtcModel):
    id: int
    word: str
    category: str
    created_at: datetime
