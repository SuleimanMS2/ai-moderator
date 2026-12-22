"""Подключение Zoom. Настоящий Zoom не нужен: подписываем запросы сами, ответы Zoom API подменяем."""

import hashlib
import hmac
import json
import time

import pytest
from sqlalchemy import select, text
from starlette.websockets import WebSocketDisconnect

from app.config import settings
from app.db import SessionLocal, engine
from app.integrations import zoom
from app.models import ZoomConnection
from app.routers.zoom import get_or_create_stream

SECRET = "zoom-secret-token"
CONNECTION = "/api/integrations/zoom/connection"
KEYS = {
    "name": "Школа продаж",
    "account_id": "acc-id-1",
    "client_id": "client-id-1",
    "client_secret": "super-client-secret",
    "webhook_secret": SECRET,
}


@pytest.fixture
def fake_zoom(monkeypatch):
    """Вместо Zoom API: ключи приняты, удалённые сообщения складываем в список."""
    monkeypatch.setattr(settings, "secrets_key", "test-secrets-key")
    deleted = []

    async def fake_check(creds):
        return {"api_ok": True, "can_delete": True, "api_error": ""}

    async def fake_delete(creds, meeting_id, message_id):
        deleted.append((creds.client_secret, meeting_id, message_id))

    monkeypatch.setattr(zoom, "check_credentials", fake_check)
    monkeypatch.setattr(zoom, "delete_chat_message", fake_delete)
    return deleted


@pytest.fixture
def school(client, fake_zoom):
    """Подключённая школа: её ответ API и заголовок с ключом доступа."""
    data = client.post(CONNECTION, json=KEYS).json()
    data["headers"] = {"X-Zoom-Key": data["access_key"]}
    return data


def send(client, path: str, event: dict, secret: str = SECRET, timestamp: str | None = None):
    body = json.dumps(event, ensure_ascii=False).encode()
    ts = timestamp or str(int(time.time()))
    headers = {"x-zm-signature": zoom.sign(secret, ts, body), "x-zm-request-timestamp": ts}
    return client.post(path, content=body, headers=headers)


def chat_event(message: str, message_id: str = "msg-1", meeting_id: int = 85746352411, name: str = "Иван") -> dict:
    chat = {"message_id": message_id, "message_content": message, "sender_name": name}
    return {"event": "meeting.chat_message_sent", "payload": {"object": {"id": meeting_id, "chat_message": chat}}}


def zoom_streams(client, headers=None) -> list[dict]:
    return [s for s in client.get("/api/streams", headers=headers or {}).json() if s["private"]]


def messages(client, school) -> list[dict]:
    stream = zoom_streams(client, school["headers"])[0]
    return client.get(f"/api/streams/{stream['id']}/messages", headers=school["headers"]).json()


# ---------- Подключение ----------


def test_connect_returns_personal_webhook_and_access_key(client, school):
    assert school["webhook_path"].startswith("/api/integrations/zoom/webhook/")
    assert school["api_ok"] and school["can_delete"]
    status = client.get(CONNECTION, headers=school["headers"]).json()
    assert status["name"] == "Школа продаж"
    assert status["access_key"] is None  # ключ показываем только один раз


def test_secrets_are_encrypted_and_never_returned(client, school):
    assert "super-client-secret" not in client.get(CONNECTION, headers=school["headers"]).text
    with engine.connect() as conn:
        row = str(conn.execute(text("SELECT * FROM zoom_connections")).all())
    for secret in ("super-client-secret", SECRET, school["access_key"]):
        assert secret not in row


def test_update_keeps_webhook_address(client, school):
    r = client.post(CONNECTION, json={**KEYS, "name": "Новое имя"}, headers=school["headers"]).json()
    assert r["name"] == "Новое имя"
    assert r["webhook_path"] == school["webhook_path"]
    assert r["access_key"] is None


def test_wrong_key_and_server_without_encryption_key(client, fake_zoom, monkeypatch):
    assert client.get(CONNECTION, headers={"X-Zoom-Key": "guess"}).status_code == 404
    monkeypatch.setattr(settings, "secrets_key", "")
    assert client.post(CONNECTION, json=KEYS).status_code == 503


def test_disconnect_deletes_keys_streams_and_messages(client, school):
    send(client, school["webhook_path"], chat_event("Привет"))
    assert client.delete(CONNECTION, headers=school["headers"]).status_code == 204
    assert client.get(CONNECTION, headers=school["headers"]).status_code == 404
    assert send(client, school["webhook_path"], chat_event("Привет")).status_code == 404
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM messages")).scalar() == 0


# ---------- Вебхук ----------


def test_url_validation(client, school):
    r = send(client, school["webhook_path"], {"event": "endpoint.url_validation", "payload": {"plainToken": "abc123"}})
    expected = hmac.new(SECRET.encode(), b"abc123", hashlib.sha256).hexdigest()
    assert r.json() == {"plainToken": "abc123", "encryptedToken": expected}
    assert client.get(CONNECTION, headers=school["headers"]).json()["validated_at"]


def test_rejects_bad_signature_old_requests_and_unknown_address(client, school):
    path = school["webhook_path"]
    assert send(client, path, chat_event("привет"), secret="wrong").status_code == 401
    assert send(client, path, chat_event("привет"), timestamp=str(int(time.time()) - 3600)).status_code == 401
    assert send(client, "/api/integrations/zoom/webhook/unknown", chat_event("привет")).status_code == 404


def test_bad_message_is_deleted_in_zoom_with_school_keys(client, school, fake_zoom):
    r = send(client, school["webhook_path"], chat_event("Ты д*рак", message_id="m/bad=="))
    assert r.json() == {"status": "accepted"}
    assert fake_zoom == [("super-client-secret", "85746352411", "m/bad==")]
    msg = messages(client, school)[0]
    assert (msg["source"], msg["author"], msg["decision"]) == ("zoom", "Иван", "hide")
    assert msg["external_action"] == "deleted"


def test_normal_message_stays_and_repeat_is_ignored(client, school, fake_zoom):
    for _ in range(2):
        send(client, school["webhook_path"], chat_event("Спасибо за урок!"))
    assert fake_zoom == []
    assert len(messages(client, school)) == 1


def test_long_name_and_empty_text(client, school):
    send(client, school["webhook_path"], chat_event("", message_id="file"))
    send(client, school["webhook_path"], chat_event("Привет", message_id="long", name="Я" * 300))
    saved = messages(client, school)
    assert len(saved) == 1 and len(saved[0]["author"]) == 100


def test_delete_error_is_shown(client, school, monkeypatch):
    async def fail(*args):
        raise zoom.ZoomError("Zoom не удалил сообщение: 400 DLP is not enabled")

    monkeypatch.setattr(zoom, "delete_chat_message", fail)
    send(client, school["webhook_path"], chat_event("Ты дурак"))
    assert messages(client, school)[0]["external_action"] == "delete_failed"
    assert "DLP" in client.get(CONNECTION, headers=school["headers"]).json()["last_error"]


def test_moderator_hide_deletes_in_zoom(client, school, fake_zoom):
    send(client, school["webhook_path"], chat_event("Кто смотрел футбол?", message_id="m-off"))
    msg = messages(client, school)[0]
    client.post(f"/api/messages/{msg['id']}/review", json={"action": "reject"}, headers=school["headers"])
    assert [d[2] for d in fake_zoom] == ["m-off"]


def test_same_meeting_is_one_stream(client, school):
    with SessionLocal() as db:
        connection_id = db.scalar(select(ZoomConnection.id))
        assert get_or_create_stream(db, connection_id, "123456789").id == get_or_create_stream(db, connection_id, "123456789").id


# ---------- Закрытые эфиры ----------


def test_strangers_cannot_see_school_chat(client, school):
    send(client, school["webhook_path"], chat_event("Секретный вопрос"))
    stream = zoom_streams(client, school["headers"])[0]
    msg = messages(client, school)[0]
    other = client.post(CONNECTION, json={**KEYS, "name": "Другая школа"}).json()

    for headers in ({}, {"X-Zoom-Key": "guess"}, {"X-Zoom-Key": other["access_key"]}):
        assert zoom_streams(client, headers) == []
        assert client.get(f"/api/streams/{stream['id']}/messages", headers=headers).status_code == 404
        assert client.get(f"/api/streams/{stream['id']}/stats", headers=headers).status_code == 404
        body = {"stream_id": stream["id"], "author": "x", "text": "x"}
        assert client.post("/api/messages", json=body, headers=headers).status_code == 404
        r = client.post(f"/api/messages/{msg['id']}/review", json={"action": "reject"}, headers=headers)
        assert r.status_code == 404


def test_private_websocket_needs_key(client, school):
    send(client, school["webhook_path"], chat_event("Первое"))
    stream = zoom_streams(client, school["headers"])[0]
    url = f"/api/ws/streams/{stream['id']}"
    with client.websocket_connect(url) as ws:
        ws.send_text("guess")
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()
    with client.websocket_connect(url) as ws:
        ws.send_text(school["access_key"])
        time.sleep(0.3)  # сервер проверяет ключ и добавляет соединение в рассылку
        send(client, school["webhook_path"], chat_event("Второе", message_id="msg-2"))
        assert ws.receive_json()["data"]["text"] == "Второе"


# ---------- Ссылка на встречу ----------


@pytest.mark.parametrize(
    "value",
    ["85746352411", "857 4635 2411", "857-4635-2411", "https://us05web.zoom.us/j/85746352411?pwd=aB1.1",
     "zoom.us/wc/join/85746352411", "https://app.zoom.us/wc/85746352411/join"],
)
def test_meeting_link_or_id(value):
    assert zoom.parse_meeting_id(value) == "85746352411"


@pytest.mark.parametrize("value", ["abc", "123", "https://zoom.us/my/ivan", "https://example.com/j/85746352411"])
def test_bad_meeting_link(value):
    with pytest.raises(ValueError):
        zoom.parse_meeting_id(value)


def test_stream_from_link_receives_zoom_messages(client, school):
    body = {"title": "Урок 5", "topic": "Продажи", "zoom_meeting": "https://zoom.us/j/85746352411?pwd=x"}
    assert client.post("/api/streams", json=body).status_code == 400  # сначала нужно подключить Zoom
    created = client.post("/api/streams", json=body, headers=school["headers"]).json()
    assert created["private"]
    assert client.post("/api/streams", json=body, headers=school["headers"]).status_code == 409

    send(client, school["webhook_path"], chat_event("Как найти клиентов?"))
    r = client.get(f"/api/streams/{created['id']}/messages", headers=school["headers"])
    assert r.json()[0]["text"] == "Как найти клиентов?"


# ---------- Проверка ключей в Zoom ----------


async def test_check_credentials(monkeypatch):
    creds = zoom.Credentials("a", "b", "c")

    async def ok(client, creds, fresh=False):
        return zoom.Token("t", "meeting:read:chat_message:admin meeting:delete:live_meeting_chat_message:admin", 0)

    async def bad(client, creds, fresh=False):
        raise zoom.ZoomError("Zoom не выдал токен: 400")

    monkeypatch.setattr(zoom, "get_token", ok)
    assert await zoom.check_credentials(creds) == {"api_ok": True, "can_delete": True, "api_error": ""}
    monkeypatch.setattr(zoom, "get_token", bad)
    assert (await zoom.check_credentials(creds))["api_ok"] is False
