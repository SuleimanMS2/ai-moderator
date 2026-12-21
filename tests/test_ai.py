"""Проверка через ИИ. Настоящий Claude API не вызывается: подменяем клиента."""

from types import SimpleNamespace

import anthropic
import pytest

import app.moderation as moderation
from app.moderation import ai
from app.moderation.ai import AiAnswer, AiUnavailable, check_with_ai
from app.moderation.verdict import Verdict


class FakeMessages:
    def __init__(self, response=None, error=None):
        self.response, self.error, self.calls = response, error, []

    async def parse(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return self.response


def fake_client(monkeypatch, **kwargs):
    messages = FakeMessages(**kwargs)
    monkeypatch.setattr(ai.anthropic, "AsyncAnthropic", lambda **_: SimpleNamespace(messages=messages))
    return messages


async def test_ai_verdict_is_parsed(monkeypatch):
    answer = AiAnswer(decision="hide", category="insult", reason="Оскорбление", confidence=0.97)
    messages = fake_client(monkeypatch, response=SimpleNamespace(stop_reason="end_turn", parsed_output=answer))

    verdict = await check_with_ai("ты дурак", "Продажи", "sk-test")

    assert verdict == Verdict("hide", "insult", "Оскорбление", 0.97, "ai")
    sent = messages.calls[0]
    assert "<message>ты дурак</message>" in sent["messages"][0]["content"]
    assert "<stream_topic>Продажи</stream_topic>" in sent["messages"][0]["content"]
    assert sent["output_format"] is AiAnswer


async def test_refusal_goes_to_moderator(monkeypatch):
    fake_client(monkeypatch, response=SimpleNamespace(stop_reason="refusal", parsed_output=None))
    verdict = await check_with_ai("...", "", "sk-test")
    assert verdict.decision == "escalate"


async def test_api_error_raises_unavailable(monkeypatch):
    fake_client(monkeypatch, error=anthropic.APIConnectionError(request=None))
    with pytest.raises(AiUnavailable):
        await check_with_ai("привет", "", "sk-test")


async def test_moderate_without_key_uses_rules():
    verdict = await moderation.moderate("Вы идиоты", "", {"идиот": "insult"}, api_key="")
    assert verdict.checked_by == "rules"


async def test_moderate_falls_back_to_rules_when_ai_fails(monkeypatch):
    async def broken(*args):
        raise AiUnavailable("нет сети")

    monkeypatch.setattr(moderation, "check_with_ai", broken)
    verdict = await moderation.moderate("Вы идиоты", "", {"идиот": "insult"}, api_key="sk-test")
    assert verdict.checked_by == "rules"
    assert verdict.decision == "hide"
    assert "ИИ недоступен" in verdict.reason


def test_user_key_from_header_is_used_and_not_saved(client, stream_id, monkeypatch):
    seen_keys = []

    async def fake_ai(text, topic, key):
        seen_keys.append(key)
        return Verdict("allow", "off_topic", "Болтовня не по теме", 0.8, "ai")

    monkeypatch.setattr(moderation, "check_with_ai", fake_ai)
    r = client.post(
        "/api/messages",
        json={"stream_id": stream_id, "author": "Гость", "text": "Какая погода?"},
        headers={"X-Anthropic-Key": "sk-user-key"},
    )
    body = r.json()
    assert seen_keys == ["sk-user-key"]
    assert body["checked_by"] == "ai"
    assert body["category"] == "off_topic"
    assert "sk-user-key" not in r.text
