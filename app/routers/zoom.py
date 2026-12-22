"""Подключение чата Zoom-встреч.

Школа один раз вводит ключи своего приложения Zoom на странице /zoom.html и получает:
- адрес вебхука (его вставляют в Zoom): сюда Zoom присылает каждое сообщение чата;
- ключ доступа (X-Zoom-Key): с ним видно эфиры этой школы. Без него закрытые эфиры не видны никому.

Сообщение проверяем так же, как из панели, а нарушения удаляем прямо из чата Zoom.
Если модератор нажал «Скрыть», сообщение тоже удаляется в Zoom.
"""

import json
import logging
import secrets

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Request
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import crypto
from app.db import SessionLocal, get_db
from app.integrations import zoom
from app.models import Message, Stream, ZoomConnection, utcnow
from app.moderation import moderate
from app.routers.api import broadcast_message, find_connection, hash_key, load_words, store_message, track_client
from app.schemas import ZoomConnectionIn, ZoomConnectionOut

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/integrations/zoom", tags=["zoom"])


# ---------- Подключение школы ----------


def require_connection(x_zoom_key: str = Header(default=""), db: Session = Depends(get_db)) -> ZoomConnection:
    connection = find_connection(db, x_zoom_key)
    if connection is None:
        raise HTTPException(404, "Подключение Zoom не найдено")
    return connection


def credentials(connection: ZoomConnection) -> zoom.Credentials:
    return zoom.Credentials(
        connection.account_id, connection.client_id, crypto.decrypt(connection.client_secret_enc)
    )


async def describe(connection: ZoomConnection, access_key: str | None = None) -> ZoomConnectionOut:
    """Состояние подключения для страницы настройки. Сами ключи Zoom наружу не отдаём."""
    return ZoomConnectionOut(
        name=connection.name,
        webhook_path=f"{router.prefix}/webhook/{connection.webhook_key}",
        validated_at=connection.validated_at,
        last_message_at=connection.last_message_at,
        last_error=connection.last_error,
        access_key=access_key,
        **await zoom.check_credentials(credentials(connection)),
    )


@router.post("/connection", response_model=ZoomConnectionOut, status_code=201)
async def save_connection(
    data: ZoomConnectionIn,
    x_zoom_key: str = Header(default=""),
    db: Session = Depends(get_db),
    client_id: str = Depends(track_client),
):
    """Сохраняет ключи Zoom (секреты шифруются). С заголовком X-Zoom-Key обновляет своё подключение.

    access_key приходит только один раз, при создании: в базе хранится лишь его хэш.
    """
    if not crypto.is_ready():
        raise HTTPException(503, "Подключение Zoom выключено: на сервере не задан SECRETS_KEY")

    access_key = None
    connection = find_connection(db, x_zoom_key)
    if connection is None:
        access_key = secrets.token_urlsafe(24)
        connection = ZoomConnection(
            access_hash=hash_key(access_key), webhook_key=secrets.token_urlsafe(24), created_by=client_id
        )
        db.add(connection)
    connection.name = data.name
    connection.account_id = data.account_id
    connection.client_id = data.client_id
    connection.client_secret_enc = crypto.encrypt(data.client_secret)
    connection.webhook_secret_enc = crypto.encrypt(data.webhook_secret)
    connection.last_error = ""
    db.commit()
    return await describe(connection, access_key)


@router.get("/connection", response_model=ZoomConnectionOut)
async def get_connection(connection: ZoomConnection = Depends(require_connection)):
    """Проверяет подключение: подходят ли ключи, подтвердил ли Zoom адрес, приходят ли сообщения."""
    return await describe(connection)


@router.delete("/connection", status_code=204)
def delete_connection(connection: ZoomConnection = Depends(require_connection), db: Session = Depends(get_db)):
    """Удаляет ключи Zoom вместе с закрытыми эфирами школы и их сообщениями."""
    stream_ids = select(Stream.id).where(Stream.zoom_connection_id == connection.id)
    db.execute(delete(Message).where(Message.stream_id.in_(stream_ids)))
    db.execute(delete(Stream).where(Stream.zoom_connection_id == connection.id))
    db.execute(delete(ZoomConnection).where(ZoomConnection.id == connection.id))
    db.commit()


# ---------- Вебхук: сюда пишет Zoom ----------


@router.post("/webhook/{webhook_key}")
async def webhook(
    webhook_key: str,
    request: Request,
    background: BackgroundTasks,
    x_zm_signature: str = Header(default=""),
    x_zm_request_timestamp: str = Header(default=""),
    db: Session = Depends(get_db),
):
    connection = db.scalar(select(ZoomConnection).where(ZoomConnection.webhook_key == webhook_key))
    if connection is None:
        raise HTTPException(404, "Подключение Zoom не найдено")

    secret = crypto.decrypt(connection.webhook_secret_enc)
    body = await request.body()  # подпись считается по «сырому» телу запроса
    if not zoom.verify(secret, x_zm_request_timestamp, body, x_zm_signature):
        raise HTTPException(401, "Неверная подпись Zoom")

    event = json.loads(body)
    if event.get("event") == "endpoint.url_validation":
        connection.validated_at = utcnow()
        db.commit()
        return zoom.url_validation(secret, event["payload"]["plainToken"])

    if event.get("event") != "meeting.chat_message_sent":
        return {"status": "ignored"}

    # Zoom ждёт ответ не дольше 3 секунд, а проверка через ИИ может идти дольше.
    # Поэтому отвечаем сразу, а сообщение обрабатываем в фоне.
    obj = event["payload"]["object"]
    background.add_task(handle_chat_message, connection.id, str(obj["id"]), obj["chat_message"])
    return {"status": "accepted"}


async def handle_chat_message(connection_id: int, meeting_id: str, chat: dict) -> None:
    text = (chat.get("message_content") or "").strip()
    if not text:
        return  # например, файл без текста

    with SessionLocal() as db:
        connection = db.get(ZoomConnection, connection_id)
        if connection is None:
            return
        external_id = f"zoom:{connection_id}:{chat['message_id']}"
        if db.scalar(select(Message.id).where(Message.external_id == external_id)):
            return  # Zoom повторил то же событие

        stream = get_or_create_stream(db, connection_id, meeting_id)
        verdict = await moderate(text, stream.topic, load_words(db))
        connection.last_message_at = utcnow()
        try:
            message = await store_message(
                db,
                stream,
                (chat.get("sender_name") or "Участник Zoom")[:100],
                text,
                verdict,
                source="zoom",
                external_id=external_id,
            )
        except IntegrityError:  # то же событие параллельно сохранила другая копия сервера
            return
        if verdict.decision == "hide":
            await delete_in_zoom(db, message)


def stream_external_id(connection_id: int, meeting_id: str) -> str:
    return f"zoom:{connection_id}:{meeting_id}"


def get_or_create_stream(db: Session, connection_id: int, meeting_id: str) -> Stream:
    """Встреча Zoom = закрытый эфир школы. Если модератор не создал его заранее, создаём сами."""
    external_id = stream_external_id(connection_id, meeting_id)
    query = select(Stream).where(Stream.external_id == external_id)
    stream = db.scalar(query)
    if stream is None:
        stream = Stream(
            title=f"Zoom-встреча {meeting_id}",
            topic="Онлайн-урок в Zoom",
            external_id=external_id,
            zoom_connection_id=connection_id,
        )
        db.add(stream)
        try:
            db.commit()
        except IntegrityError:  # два первых сообщения пришли одновременно: эфир уже создан
            db.rollback()
            stream = db.scalar(query)
    return stream


async def delete_in_zoom(db: Session, message: Message) -> None:
    """Удаляет сообщение в чате Zoom и записывает результат: его видно в панели."""
    connection = db.get(ZoomConnection, message.stream.zoom_connection_id)
    meeting_id = message.stream.external_id.split(":", 2)[2]
    message_id = message.external_id.split(":", 2)[2]
    try:
        await zoom.delete_chat_message(credentials(connection), meeting_id, message_id)
        message.external_action = "deleted"
        connection.last_error = ""
    except Exception as e:  # сеть, права, DLP не включён: модерация не должна падать
        log.warning("Не удалось удалить сообщение в Zoom: %s", e)
        message.external_action = "delete_failed"
        connection.last_error = str(e)[:500]
    db.commit()
    await broadcast_message(message, event="update")


async def delete_after_review(message_id: int) -> None:
    """Модератор нажал «Скрыть» у сообщения из Zoom: удаляем его и в Zoom."""
    with SessionLocal() as db:
        message = db.get(Message, message_id)
        if message and message.external_action != "deleted":
            await delete_in_zoom(db, message)
