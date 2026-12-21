"""Подключение чата Zoom-встречи.

Zoom присылает сюда каждое сообщение чата (вебхук). Мы проверяем его так же,
как сообщения из панели, показываем в панели модератора, а нарушения удаляем
прямо из чата Zoom. Если модератор нажал «Скрыть», сообщение тоже удаляется в Zoom.
"""

import json
import logging

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Request
from sqlalchemy import select

from app.config import settings
from app.db import SessionLocal
from app.integrations import zoom
from app.models import Message, Stream
from app.moderation import moderate
from app.routers.api import broadcast_message, load_words, store_message

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/integrations/zoom", tags=["zoom"])

WEBHOOK_PATH = "/api/integrations/zoom/webhook"


@router.get("/status")
def status():
    """Что настроено: панель показывает это на странице подключения Zoom."""
    return {
        "webhook_ready": bool(settings.zoom_webhook_secret),
        "delete_ready": zoom.can_delete(),
        "webhook_path": WEBHOOK_PATH,
    }


@router.post("/webhook")
async def webhook(
    request: Request,
    background: BackgroundTasks,
    x_zm_signature: str = Header(default=""),
    x_zm_request_timestamp: str = Header(default=""),
):
    secret = settings.zoom_webhook_secret
    if not secret:
        raise HTTPException(503, "Zoom не настроен: задайте ZOOM_WEBHOOK_SECRET")

    body = await request.body()  # подпись считается по «сырому» телу запроса
    if not zoom.verify(secret, x_zm_request_timestamp, body, x_zm_signature):
        raise HTTPException(401, "Неверная подпись Zoom")

    event = json.loads(body)
    if event.get("event") == "endpoint.url_validation":
        return zoom.url_validation(secret, event["payload"]["plainToken"])

    if event.get("event") != "meeting.chat_message_sent":
        return {"status": "ignored"}

    # Zoom ждёт ответ не дольше 3 секунд, а проверка через ИИ может идти дольше.
    # Поэтому отвечаем сразу, а сообщение обрабатываем в фоне.
    obj = event["payload"]["object"]
    background.add_task(handle_chat_message, str(obj["id"]), obj["chat_message"])
    return {"status": "accepted"}


async def handle_chat_message(meeting_id: str, chat: dict) -> None:
    with SessionLocal() as db:
        external_id = f"zoom:{chat['message_id']}"
        if db.scalar(select(Message.id).where(Message.external_id == external_id)):
            return  # Zoom повторил то же событие

        stream = get_or_create_stream(db, meeting_id)
        verdict = await moderate(chat["message_content"], stream.topic, load_words(db))
        message = await store_message(
            db,
            stream,
            chat.get("sender_name") or "Участник Zoom",
            chat["message_content"],
            verdict,
            source="zoom",
            external_id=external_id,
        )
        if verdict.decision == "hide":
            await delete_in_zoom(db, message)


def get_or_create_stream(db, meeting_id: str) -> Stream:
    """Встреча Zoom = эфир в панели. Если модератор не создал его заранее, создаём сами."""
    stream = db.scalar(select(Stream).where(Stream.external_id == f"zoom:{meeting_id}"))
    if stream is None:
        stream = Stream(
            title=f"Zoom-встреча {meeting_id}",
            topic="Онлайн-урок в Zoom",
            external_id=f"zoom:{meeting_id}",
        )
        db.add(stream)
        db.commit()
    return stream


async def delete_in_zoom(db, message: Message) -> None:
    """Удаляет сообщение в чате Zoom и записывает результат: его видно в панели."""
    if not zoom.can_delete():
        message.external_action = "not_connected"
    else:
        meeting_id = message.stream.external_id.removeprefix("zoom:")
        try:
            await zoom.delete_chat_message(meeting_id, message.external_id.removeprefix("zoom:"))
            message.external_action = "deleted"
        except Exception as e:  # сеть, права, DLP не включён: модерация не должна падать
            log.warning("Не удалось удалить сообщение в Zoom: %s", e)
            message.external_action = "delete_failed"
    db.commit()
    await broadcast_message(message, event="update")


async def delete_after_review(message_id: int) -> None:
    """Модератор нажал «Скрыть» у сообщения из Zoom: удаляем его и в Zoom."""
    with SessionLocal() as db:
        message = db.get(Message, message_id)
        if message and message.external_action != "deleted":
            await delete_in_zoom(db, message)
