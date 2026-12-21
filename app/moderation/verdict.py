"""Результат проверки одного сообщения: общий формат для правил и для ИИ."""

from dataclasses import dataclass, field
from typing import Literal

Decision = Literal["allow", "hide", "escalate"]
Category = Literal["ok", "insult", "spam", "off_topic", "dangerous"]


@dataclass
class Verdict:
    decision: Decision  # allow: показать, hide: скрыть, escalate: отдать модератору
    category: Category
    reason: str
    confidence: float  # от 0 до 1
    checked_by: Literal["ai", "rules"]
    matched_words: list[str] = field(default_factory=list)
