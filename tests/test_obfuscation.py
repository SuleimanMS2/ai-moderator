"""Замаскированный мат и оскорбления: должны находиться. Обычные слова: не должны."""

import pytest

from app.moderation.normalize import translit
from app.moderation.rules import check_with_rules


@pytest.mark.parametrize(
    "text",
    [
        # как есть и регистр
        "Ты ДУРАК",
        "ёбаный стыд",
        # звёздочки и символы
        "ты д*рак",
        "х**ня какая-то",
        "f*ck this",
        "бл@ть",
        "с#ка",
        # латиница вместо кириллицы (a, y, c, k латинские)
        "ты дурaк",
        "cyka",
        "xyйня",
        # цифры
        "6лять",
        "sh1t",
        "3аебал уже",
        # растягивание
        "дууураааак",
        "fuuuuck",
        "сууука",
        # через пробел, точку, дефис
        "ты д у р а к",
        "д.у.р.а.к",
        "п-и-з-д-е-ц",
        # транслит
        "blyat",
        "suka ty",
        "idi nahuy",
        "pizdec",
        "ty debil",
        "zaebal",
        # английский
        "you are stupid",
        "what the fuck",
        "bullshit",
        "you idiot",
        "STFU",
        # невидимый символ внутри слова
        "ду\u200bрак",
        # мат внутри фразы
        "это просто охуенно",
        "он долбоеб",
    ],
)
def test_hidden_profanity_is_found(text):
    verdict = check_with_rules(text)
    assert verdict.decision == "hide", text
    assert verdict.category == "insult", text


@pytest.mark.parametrize(
    "text",
    [
        "Мне плохо слышно",          # лох внутри «плохо»
        "Купил хлеба после урока",   # «еба» внутри «хлеба»
        "Давайте застрахуемся от ошибок",
        "Хулиганов в чате нет",
        "Колебания рынка обсудим?",
        "Требования к домашке какие?",
        "Сукно, а не ткань",
        "Иди отсюда не надо, оставайся",  # «иди от...» не станет «идиот»
        "Спасибо, очень полезно!",
        "Как найти первых клиентов?",
        "Где скачать презентацию?",
        "Great lesson, thank you",
        "I have a question about pricing",
        "Это не мой день, но урок отличный",
        "Скинь домашку в чат, пожалуйста",
        "Подскажите, где запись?",
    ],
)
def test_normal_messages_are_not_flagged(text):
    assert check_with_rules(text).decision == "allow", text


def test_reason_says_spelling_was_hidden():
    assert check_with_rules("ты д*рак").reason == "Оскорбление или мат (скрытое написание)"
    assert check_with_rules("ты дурак").reason == "Оскорбление или мат"


def test_matched_word_is_the_stop_word():
    assert check_with_rules("blyat").matched_words == ["бля"]


def test_translit():
    assert translit("blyat") == "блят"
    assert translit("nahuy") == "нахуй"
    assert translit("zhopa") == "жопа"


def test_admin_word_also_found_hidden():
    words = {"скам": "spam"}
    assert check_with_rules("это *кам", words).decision == "allow"  # первая буква должна быть настоящей
    assert check_with_rules("это ск@м", words).decision == "hide"
    assert check_with_rules("eto skam", words).decision == "hide"
