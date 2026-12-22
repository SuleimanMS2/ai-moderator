"""Работа с Zoom: проверка вебхуков и удаление сообщений из чата встречи.

Как это устроено:
1. Zoom присылает каждое сообщение чата встречи на наш адрес (вебхук meeting.chat_message_sent).
2. Мы проверяем подпись: запрос точно от Zoom (HMAC-SHA256 с Secret Token).
3. Если сообщение нужно скрыть, удаляем его через Zoom API:
   DELETE /v2/live_meetings/{meetingId}/chat/messages/{messageId}

Ключи у каждой школы свои, поэтому функции получают их параметром (Credentials).
Документация: https://developers.zoom.us/docs/api/webhooks/
"""

import hashlib
import hmac
import re
import time
from dataclasses import dataclass
from urllib.parse import quote

import httpx

ZOOM_API = "https://api.zoom.us/v2"
ZOOM_OAUTH = "https://zoom.us/oauth/token"
DELETE_SCOPE = "meeting:delete:live_meeting_chat_message"
MAX_AGE_SECONDS = 300  # старые запросы отклоняем: защита от повтора чужого запроса


# ---------- ID встречи ----------


def parse_meeting_id(value: str) -> str:
    """ID встречи из ссылки или из самого ID.

    «https://us05web.zoom.us/j/85746352411?pwd=...» и «857 4635 2411» -> «85746352411».
    """
    value = value.strip()
    link = re.search(r"zoom\.(?:us|com)/(?:j|s|w|wc|wc/join)/(\d{9,12})(?!\d)", value)
    digits = link.group(1) if link else re.sub(r"[\s-]", "", value)
    if not re.fullmatch(r"\d{9,12}", digits):
        raise ValueError("Нужна ссылка вида https://zoom.us/j/85746352411 или ID встречи (9-12 цифр)")
    return digits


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
    return hmac.compare_digest(sign(secret, timestamp, body).encode(), signature.encode())


def url_validation(secret: str, plain_token: str) -> dict:
    """Ответ на проверку адреса (событие endpoint.url_validation): Zoom шлёт его при настройке и раз в 72 часа."""
    encrypted = hmac.new(secret.encode(), plain_token.encode(), hashlib.sha256).hexdigest()
    return {"plainToken": plain_token, "encryptedToken": encrypted}


# ---------- Zoom API ----------


@dataclass(frozen=True)
class Credentials:
    account_id: str
    client_id: str
    client_secret: str


@dataclass
class Token:
    value: str
    scopes: str
    expires_at: float


class ZoomError(Exception):
    pass


_tokens: dict[Credentials, Token] = {}


async def get_token(client: httpx.AsyncClient, creds: Credentials, fresh: bool = False) -> Token:
    """Токен Server-to-Server OAuth живёт час, храним его в памяти и обновляем заранее."""
    token = _tokens.get(creds)
    if token and not fresh and time.time() < token.expires_at - 60:
        return token
    r = await client.post(
        ZOOM_OAUTH,
        data={"grant_type": "account_credentials", "account_id": creds.account_id},
        auth=(creds.client_id, creds.client_secret),
    )
    if r.status_code != 200:
        raise ZoomError(f"Zoom не выдал токен: {r.status_code} {r.text[:200]}")
    data = r.json()
    token = Token(data["access_token"], data.get("scope", ""), time.time() + data.get("expires_in", 3600))
    _tokens[creds] = token
    return token


async def check_credentials(creds: Credentials) -> dict:
    """Проверяет ключи в самом Zoom: подходят ли они и есть ли право удалять сообщения."""
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            token = await get_token(client, creds, fresh=True)
    except (ZoomError, httpx.HTTPError) as e:
        return {"api_ok": False, "can_delete": False, "api_error": str(e) or "Zoom не ответил"}
    return {"api_ok": True, "can_delete": DELETE_SCOPE in token.scopes, "api_error": ""}


async def delete_chat_message(creds: Credentials, meeting_id: str, message_id: str) -> None:
    """Удаляет сообщение из чата идущей встречи. Требует включённого в аккаунте «in-meeting chat DLP»."""
    async with httpx.AsyncClient(timeout=10) as client:
        token = await get_token(client, creds)
        r = await client.delete(
            f"{ZOOM_API}/live_meetings/{meeting_id}/chat/messages/{quote(message_id, safe='')}",  # id в base64
            headers={"Authorization": f"Bearer {token.value}"},
        )
    if r.status_code != 204:
        raise ZoomError(f"Zoom не удалил сообщение: {r.status_code} {r.text[:200]}")
