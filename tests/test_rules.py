import pytest

from app.moderation.rules import check_with_rules


@pytest.mark.parametrize(
    "text, decision, category",
    [
        ("Всем привет!", "allow", "ok"),
        ("Как найти первых клиентов без бюджета?", "allow", "ok"),
        ("Мне плохо слышно", "allow", "ok"),  # «лох» внутри «плохо» не считается
        ("Лучший курс тут t.me/promo_traffic", "hide", "spam"),
        ("Заработок от 300$ в день, пиши в лс", "hide", "spam"),
        ("Вы все идиоты", "hide", "insult"),
        ("КУПИТЕ СКИДКИ ТОЛЬКО СЕГОДНЯ", "hide", "spam"),
        ("да да да да", "hide", "spam"),
        ("Я тебя найду и убью", "escalate", "dangerous"),
    ],
)
def test_rules(text, decision, category):
    verdict = check_with_rules(text)
    assert verdict.decision == decision
    assert verdict.category == category
    assert verdict.checked_by == "rules"


def test_matched_words_are_reported():
    verdict = check_with_rules("Ты дурак и идиот")
    assert set(verdict.matched_words) == {"дурак", "идиот"}


def test_custom_word_list():
    verdict = check_with_rules("тут продают кирпичи", {"кирпич": "spam"})
    assert verdict.decision == "hide"
    assert verdict.matched_words == ["кирпич"]
