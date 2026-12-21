"""Вебхуки Zoom. Настоящий Zoom не нужен: подписываем запросы сами, удаление подменяем."""

import hashlib
import hmac
import json
import time

import pytest

from app.config import settings
from app.integrations import zoom

SECRET = "zoom-test-secret"


@pytest.fixture
def zoom_on(monkeypatch):
    monkeypatch.setattr(settings, "zoom_webhook_secret", SECRET)
    monkeypatch.setattr(settings, "zoom_account_id", "acc")
    monkeypatch.setattr(settings, "zoom_client_id", "cid")
    monkeypatch.setattr(settings, "zoom_client_secret", "csecret")
    deleted = []

    async def fake_delete(meeting_id, message_id):
        deleted.append((meeting_id, message_id))

    monkeypatch.setattr(zoom, "delete_chat_message", fake_delete)
    return deleted


def send(client, event: dict, secret: str = SECRET, timestamp: str | None = None):
    body = json.dumps(event, ensure_ascii=False).encode()
    ts = timestamp or str(int(time.time()))
    headers = {"x-zm-signature": zoom.sign(secret, ts, body), "x-zm-request-timestamp": ts, "content-type": "application/json"}
    return client.post("/api/integrations/zoom/webhook", content=body, headers=headers)


def chat_event(text: str, message_id: str = "msg-1", meeting_id: int = 85746352411) -> dict:
    return {
        "event": "meeting.chat_message_sent",
        "event_ts": int(time.time() * 1000),
        "payload": {
            "account_id": "acc",
            "object": {
                "id": meeting_id,
                "uuid": "abc==",
                "chat_message": {
                    "date_time": "2026-12-21T19:00:00Z",
                    "sender_name": "Иван",
                    "sender_session_id": "s1",
                    "sender_type": "guest",
                    "message_id": message_id,
                    "message_content": text,
                },
            },
        },
    }


def test_url_validation(client, zoom_on):
    r = send(client, {"event": "endpoint.url_validation", "payload": {"plainToken": "abc123"}})
    expected = hmac.new(SECRET.encode(), b"abc123", hashlib.sha256).hexdigest()
    assert r.json() == {"plainToken": "abc123", "encryptedToken": expected}


def test_rejects_bad_signature_and_old_requests(client, zoom_on):
    assert send(client, chat_event("привет"), secret="wrong").status_code == 401
    old = str(int(time.time()) - 3600)
    assert send(client, chat_event("привет"), timestamp=old).status_code == 401


def test_not_configured(client):
    assert send(client, chat_event("привет")).status_code == 503


def test_bad_message_is_deleted_in_zoom(client, zoom_on):
    r = send(client, chat_event("Ты дурак", message_id="m-bad"))
    assert r.json() == {"status": "accepted"}
    assert zoom_on == [("85746352411", "m-bad")]

    stream = next(s for s in client.get("/api/streams").json() if s["external_id"] == "zoom:85746352411")
    msg = client.get(f"/api/streams/{stream['id']}/messages").json()[0]
    assert msg["source"] == "zoom"
    assert msg["author"] == "Иван"
    assert msg["decision"] == "hide"
    assert msg["external_action"] == "deleted"


def test_normal_message_stays(client, zoom_on):
    send(client, chat_event("Спасибо за урок!"))
    assert zoom_on == []


def test_repeated_event_is_ignored(client, zoom_on):
    send(client, chat_event("Ты дурак", message_id="same"))
    send(client, chat_event("Ты дурак", message_id="same"))
    assert len(zoom_on) == 1


def test_messages_go_to_stream_created_with_meeting_id(client, zoom_on):
    r = client.post("/api/streams", json={"title": "Урок 5", "topic": "Продажи", "zoom_meeting_id": "857 4635 2411"})
    assert r.json()["external_id"] == "zoom:85746352411"
    assert client.post("/api/streams", json={"title": "Дубль", "zoom_meeting_id": "85746352411"}).status_code == 409

    send(client, chat_event("Как найти клиентов?"))
    assert client.get(f"/api/streams/{r.json()['id']}/messages").json()[0]["text"] == "Как найти клиентов?"


def test_moderator_hide_deletes_in_zoom(client, zoom_on):
    send(client, chat_event("Кто смотрел футбол?", message_id="m-off"))
    stream = next(s for s in client.get("/api/streams").json() if s["external_id"])
    msg = client.get(f"/api/streams/{stream['id']}/messages").json()[0]
    assert zoom_on == []

    client.post(f"/api/messages/{msg['id']}/review", json={"action": "reject"})
    assert zoom_on == [("85746352411", "m-off")]


def test_without_api_credentials_message_is_only_hidden_in_panel(client, monkeypatch):
    monkeypatch.setattr(settings, "zoom_webhook_secret", SECRET)
    send(client, chat_event("Ты дурак"))
    stream = next(s for s in client.get("/api/streams").json() if s["external_id"])
    msg = client.get(f"/api/streams/{stream['id']}/messages").json()[0]
    assert msg["decision"] == "hide"
    assert msg["external_action"] == "not_connected"


def test_status(client, zoom_on):
    assert client.get("/api/integrations/zoom/status").json() == {
        "webhook_ready": True,
        "delete_ready": True,
        "webhook_path": "/api/integrations/zoom/webhook",
    }
