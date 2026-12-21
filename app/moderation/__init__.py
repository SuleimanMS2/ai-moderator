"""Модерация: выбираем, кто проверяет сообщение, ИИ или правила."""

import logging

from app.config import settings
from app.moderation.ai import AiUnavailable, check_with_ai
from app.moderation.rules import check_with_rules, find_words
from app.moderation.verdict import Verdict

log = logging.getLogger(__name__)


async def moderate(text: str, topic: str, words: dict[str, str], api_key: str = "") -> Verdict:
    """Ключ из запроса (свой ключ модератора) важнее ключа сервера.

    Нет ключа: проверка по правилам. ИИ не ответил: тоже правила,
    чтобы чат не остался без модерации.
    """
    key = api_key or settings.anthropic_api_key
    if not key:
        return check_with_rules(text, words)

    try:
        verdict = await check_with_ai(text, topic, key)
    except AiUnavailable as e:
        log.warning("Claude недоступен, проверяем по правилам: %s", e)
        verdict = check_with_rules(text, words)
        verdict.reason += " (ИИ недоступен, проверено правилами)"
        return verdict

    # Стоп-слова считаем и при проверке ИИ: они нужны для статистики в админке
    verdict.matched_words = [w for w, _ in find_words(text, words)]
    return verdict


__all__ = ["Verdict", "moderate", "check_with_rules"]
