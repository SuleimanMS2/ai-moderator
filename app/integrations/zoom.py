"""Работа с Zoom: проверка вебхуков и удаление сообщений из чата встречи.

Как это устроено:
1. Zoom присылает каждое сообщение чата встречи на наш адрес (вебхук meeting.chat_message_sent).
2. Мы проверяем подпись: запрос точно от Zoom (HMAC-SHA256 с Secret Token).
3. Если сообщение нужно скрыть, удаляем его через Zoom API:
   DELETE /v2/live_meetings/{meetingId}/chat/messages/{messageId}

Документация: https://developers.zoom.us/docs/api/webhooks/
"""

import hashlib
import hmac
import time
from urllib.parse import quote

import httpx

from app.config import settings

ZOOM_API = "https://api.zoom.us/v2"
ZOOM_OAUTH = "https://zoom.us/oauth/token"
MAX_AGE_SECONDS = 300  # старые запросы отклоняем: защита от повтора чужого запроса


# ---------- Проверка, что запрос пришёл от Zoom ----------


def sign(secret: str, timestamp: str, body: bytes) -> str:
    """Подпись Zoom: "v0=" + HMAC-SHA256(secret, "v0:{timestamp}:{тело запроса}") в hex."""
    message = f"v0:{timestamp}:".encode() + body
    return "v0=" + hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def verify(secret: str, timestamp: str, body: bytes, signature: str) -> bool:
    try:
        if abs(time.time() - int(timestamp)) > MAX_AGE_SECONDS:
            return False
    except ValueError:
        return False
    return hmac.compare_digest(sign(secret, timestamp, body), signature)


def url_validation(secret: str, plain_token: str) -> dict:
    """Ответ на проверку адреса (событие endpoint.url_validation): Zoom шлёт его при настройке и раз в 72 часа."""
    encrypted = hmac.new(secret.encode(), plain_token.encode(), hashlib.sha256).hexdigest()
    return {"plainToken": plain_token, "encryptedToken": encrypted}


# ---------- Удаление сообщения через Zoom API ----------


def can_delete() -> bool:
    return bool(settings.zoom_account_id and settings.zoom_client_id and settings.zoom_client_secret)


class ZoomError(Exception):
    pass


_token: dict = {"value": "", "expires_at": 0.0}


async def get_token(client: httpx.AsyncClient) -> str:
    """Токен Server-to-Server OAuth живёт час, храним его в памяти и обновляем заранее."""
    if _token["value"] and time.time() < _token["expires_at"] - 60:
        return _token["value"]
    r = await client.post(
        ZOOM_OAUTH,
        data={"grant_type": "account_credentials", "account_id": settings.zoom_account_id},
        auth=(settings.zoom_client_id, settings.zoom_client_secret),
    )
    if r.status_code != 200:
        raise ZoomError(f"Не удалось получить токен Zoom: {r.status_code} {r.text[:200]}")
    data = r.json()
    _token["value"] = data["access_token"]
    _token["expires_at"] = time.time() + data.get("expires_in", 3600)
    return _token["value"]


async def delete_chat_message(meeting_id: str, message_id: str) -> None:
    """Удаляет сообщение из чата идущей встречи. Требует включённого в аккаунте «in-meeting chat DLP»."""
    async with httpx.AsyncClient(timeout=10) as client:
        token = await get_token(client)
        r = await client.delete(
            f"{ZOOM_API}/live_meetings/{meeting_id}/chat/messages/{quote(message_id, safe='')}",  # id в base64
            headers={"Authorization": f"Bearer {token}"},
        )
    if r.status_code != 204:
        raise ZoomError(f"Zoom не удалил сообщение: {r.status_code} {r.text[:200]}")
