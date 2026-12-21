"""Pydantic-схемы: что API принимает и что отдаёт."""

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_serializer, field_validator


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
    zoom_meeting_id: str | None = Field(default=None, max_length=20)

    @field_validator("zoom_meeting_id")
    @classmethod
    def digits_only(cls, value: str | None) -> str | None:
        # В Zoom ID пишут с пробелами: "857 4635 2411"
        value = (value or "").replace(" ", "").replace("-", "")
        if value and not value.isdigit():
            raise ValueError("ID встречи Zoom состоит из цифр")
        return value or None


class StreamOut(UtcModel):
    id: int
    title: str
    topic: str
    external_id: str | None
    created_at: datetime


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
