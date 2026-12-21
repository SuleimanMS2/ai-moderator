"""Проверка по правилам: работает без ключа Claude и без интернета.

Порядок проверок: ссылки и реклама, стоп-слова, капс, повторы.
Правила не понимают смысл (сарказм, уход от темы), поэтому
уверенность у них ниже, чем у ИИ.
"""

import re

from app.moderation.verdict import Verdict

# Стоп-слова по умолчанию. Слово ищется как начало слова в тексте:
# «идиот» найдёт и «идиоты». Админ может менять список в админ-панели.
DEFAULT_WORDS: dict[str, str] = {
    # оскорбления
    "дурак": "insult",
    "идиот": "insult",
    "тупой": "insult",
    "тупая": "insult",
    "дебил": "insult",
    "придурок": "insult",
    "урод": "insult",
    "заткнись": "insult",
    "лох": "insult",
    # спам и реклама
    "заработ": "spam",
    "казино": "spam",
    "ставки": "spam",
    "крипт": "spam",
    "промокод": "spam",
    "подпишись": "spam",
    "в лс": "spam",
    "в личку": "spam",
    # опасный контент
    "убью": "dangerous",
    "убить": "dangerous",
    "взорв": "dangerous",
    "бомб": "dangerous",
    "суицид": "dangerous",
    "наркот": "dangerous",
    "оружи": "dangerous",
}

LINK_RE = re.compile(r"(https?://|www\.|t\.me/|\b[\w-]+\.(ru|com|net|org|io|me|xyz)\b)", re.IGNORECASE)



def normalize(text: str) -> str:
    return text.lower().replace("ё", "е")


def find_words(text: str, words: dict[str, str]) -> list[tuple[str, str]]:
    """Возвращает найденные стоп-слова: [(слово, категория), ...]."""
    t = normalize(text)
    found = []
    for word, category in words.items():
        # \b перед словом: «лох» не найдётся внутри «плохо»
        if re.search(r"(?<!\w)" + re.escape(normalize(word)), t):
            found.append((word, category))
    return found


def is_caps(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    if len(letters) < 10:
        return False
    upper = sum(1 for c in letters if c.isupper())
    return upper / len(letters) > 0.7


def is_flood(text: str) -> bool:
    """Одно и то же слово 3 раза подряд или один символ 6 раз подряд."""
    words = normalize(text).split()
    for i in range(len(words) - 2):
        if words[i] == words[i + 1] == words[i + 2] and len(words[i]) > 1:
            return True
    return re.search(r"(.)\1{5,}", text) is not None


def check_with_rules(text: str, words: dict[str, str] | None = None) -> Verdict:
    words = DEFAULT_WORDS if words is None else words

    if LINK_RE.search(text):
        return Verdict("hide", "spam", "Ссылка в чате: похоже на рекламу", 0.9, "rules")

    found = find_words(text, words)
    matched = [w for w, _ in found]
    categories = {c for _, c in found}

    # Опасный контент не скрываем молча: решение принимает человек
    if "dangerous" in categories:
        return Verdict("escalate", "dangerous", "Возможна угроза или опасная тема", 0.75, "rules", matched)
    if "insult" in categories:
        return Verdict("hide", "insult", "Оскорбление", 0.85, "rules", matched)
    if "spam" in categories:
        return Verdict("hide", "spam", "Спам или реклама", 0.85, "rules", matched)

    if is_caps(text):
        return Verdict("hide", "spam", "Сообщение капсом", 0.7, "rules")
    if is_flood(text):
        return Verdict("hide", "spam", "Флуд: повторы", 0.7, "rules")

    return Verdict("allow", "ok", "Нарушений не найдено", 0.6, "rules")
