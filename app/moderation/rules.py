"""Проверка по правилам: работает без ключа Claude и без интернета.

Порядок проверок: ссылки и реклама, стоп-слова (с маскировкой, см. normalize.py), капс, повторы.
Правила не понимают смысл (сарказм, уход от темы), поэтому
уверенность у них ниже, чем у ИИ.
"""

import re

from app.moderation.normalize import contains, is_plain, views
from app.moderation.verdict import Verdict

# Стоп-слова по умолчанию. Слово ищется как начало слова в тексте:
# «идиот» найдёт и «идиоты». Маскировку (д*рак, дурaк, blyat, д у р а к)
# понимает normalize.py, поэтому варианты написания в список добавлять не нужно.
# Админ может менять список в админ-панели.
INSULTS = [
    "дурак", "идиот", "тупой", "тупая", "дебил", "придурок", "урод", "заткнись", "лох",
    "лошар", "кретин", "имбецил", "дегенерат", "мраз", "твар", "гнид", "сволоч", "ублюд",
]
# Мат: корни с началом слова. Внутри слова не ищем: «хлеба» и «застрахуемся» не мат
PROFANITY = [
    "бля", "пизд", "хуй", "хуе", "хуя", "хуи", "нахуй", "нахуя", "похуй", "охуе", "охуи",
    "ахуе", "нахер", "похер", "херн", "ебат", "ебал", "ебан", "ебну", "еблан", "ебло",
    "заеб", "наеб", "выеб", "уеб", "отъеб", "отьеб", "проеб", "съеб", "разъеб", "долбоеб",
    "долбаеб", "сука", "суки", "сучк", "сучар", "мудак", "мудил", "пидор", "пидар", "пидр",
    "гандон", "гондон", "шлюх",
]
ENGLISH = [
    "fuck", "motherf", "shit", "bullshit", "bitch", "asshole", "dumbass", "bastard", "cunt", "whore",
    "slut", "retard", "moron", "stupid", "loser", "stfu",
]

DEFAULT_WORDS: dict[str, str] = {
    **{w: "insult" for w in INSULTS + PROFANITY + ENGLISH},
    # спам и реклама
    "заработ": "spam",
    "казино": "spam",
    "ставки": "spam",
    "крипт": "spam",
    "промокод": "spam",
    "подпишись": "spam",
    "в лс": "spam",
    "в личку": "spam",
    "casino": "spam",
    # опасный контент
    "убью": "dangerous",
    "убить": "dangerous",
    "взорв": "dangerous",
    "бомб": "dangerous",
    "суицид": "dangerous",
    "наркот": "dangerous",
    "оружи": "dangerous",
    "kill you": "dangerous",
}

LINK_RE = re.compile(r"(https?://|www\.|t\.me/|\b[\w-]+\.(ru|com|net|org|io|me|xyz)\b)", re.IGNORECASE)


def find_words(text: str, words: dict[str, str]) -> list[tuple[str, str]]:
    """Возвращает найденные стоп-слова: [(слово, категория), ...], в том числе замаскированные."""
    text_views = views(text)
    return [(word, category) for word, category in words.items() if word.strip() and contains(text_views, word)]


def is_caps(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    if len(letters) < 10:
        return False
    upper = sum(1 for c in letters if c.isupper())
    return upper / len(letters) > 0.7


def is_flood(text: str) -> bool:
    """Одно и то же слово 3 раза подряд или один символ 6 раз подряд."""
    words = text.lower().split()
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
        hidden = [w for w, c in found if c == "insult" and not is_plain(text, w)]
        reason = "Оскорбление или мат" + (" (скрытое написание)" if hidden else "")
        return Verdict("hide", "insult", reason, 0.85, "rules", matched)
    if "spam" in categories:
        return Verdict("hide", "spam", "Спам или реклама", 0.85, "rules", matched)

    if is_caps(text):
        return Verdict("hide", "spam", "Сообщение капсом", 0.7, "rules")
    if is_flood(text):
        return Verdict("hide", "spam", "Флуд: повторы", 0.7, "rules")

    return Verdict("allow", "ok", "Нарушений не найдено", 0.6, "rules")
