"""Основное API: эфиры, сообщения, решения модератора, статистика, WebSocket."""

import asyncio
import hashlib
from datetime import timedelta

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db import SessionLocal, get_db
from app.models import BannedWord, Client, Message, Stream, ZoomConnection, utcnow
from app.moderation import Verdict, moderate
from app.realtime import manager
from app.schemas import MessageIn, MessageOut, ReviewIn, StreamIn, StreamOut, StreamStats

router = APIRouter(prefix="/api")


def client_ip(request: Request) -> str:
    # За прокси (Vercel) настоящий IP приходит в X-Forwarded-For
    forwarded = request.headers.get("x-forwarded-for", "")
    return forwarded.split(",")[0].strip() or (request.client.host if request.client else "")


def track_client(
    request: Request,
    x_client_id: str | None = Header(default=None, max_length=64),
    db: Session = Depends(get_db),
) -> str:
    """Определяет посетителя, чтобы владелец видел в админке, кто и как пробовал сервис.

    Панель присылает свой id (X-Client-Id из localStorage). У внешних клиентов API
    (Swagger, curl) его нет: тогда id строится из хэша IP, сам IP не храним.
    """
    if x_client_id:
        client_id, kind = x_client_id, "panel"
    else:
        client_id = "api-" + hashlib.sha256(client_ip(request).encode()).hexdigest()[:12]
        kind = "api"

    now = utcnow()
    client = db.get(Client, client_id)
    if client is None:
        user_agent = request.headers.get("user-agent", "")[:300]
        db.add(Client(id=client_id, kind=kind, user_agent=user_agent, first_seen=now, last_seen=now))
        db.commit()
    elif now - client.last_seen > timedelta(seconds=30):  # не пишем в базу на каждый запрос
        client.last_seen = now
        db.commit()
    return client_id


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def find_connection(db: Session, zoom_key: str) -> ZoomConnection | None:
    if not zoom_key:
        return None
    return db.scalar(select(ZoomConnection).where(ZoomConnection.access_hash == hash_key(zoom_key)))


def zoom_access(x_zoom_key: str = Header(default=""), db: Session = Depends(get_db)) -> int | None:
    """Чьи закрытые эфиры можно видеть: id подключения Zoom по ключу из заголовка X-Zoom-Key."""
    connection = find_connection(db, x_zoom_key)
    return connection.id if connection else None


def can_open(stream: Stream | None, access: int | None) -> bool:
    return stream is not None and (not stream.private or stream.zoom_connection_id == access)


def get_stream(db: Session, stream_id: int, access: int | None) -> Stream:
    stream = db.get(Stream, stream_id)
    if not can_open(stream, access):  # чужой закрытый эфир выглядит как несуществующий
        raise HTTPException(404, "Эфир не найден")
    return stream


def load_words(db: Session) -> dict[str, str]:
    return {w.word: w.category for w in db.scalars(select(BannedWord))}


async def store_message(db: Session, stream: Stream, author: str, text: str, verdict: Verdict, **extra) -> Message:
    """Сохраняет сообщение с решением и сразу рассылает его панелям эфира."""
    message = Message(
        stream_id=stream.id,
        author=author,
        text=text,
        decision=verdict.decision,
        category=verdict.category,
        reason=verdict.reason,
        confidence=verdict.confidence,
        checked_by=verdict.checked_by,
        matched_words=",".join(verdict.matched_words),
        **extra,
    )
    db.add(message)
    db.commit()
    await broadcast_message(message)
    return message


async def broadcast_message(message: Message, event: str = "message") -> None:
    out = MessageOut.model_validate(message)
    await manager.broadcast(message.stream_id, {"type": event, "data": out.model_dump(mode="json")})


# ---------- Эфиры ----------


@router.get("/streams", response_model=list[StreamOut])
def list_streams(
    db: Session = Depends(get_db), access: int | None = Depends(zoom_access), _=Depends(track_client)
):
    """Общие эфиры и, если передан X-Zoom-Key, закрытые эфиры этой школы."""
    allowed = or_(Stream.zoom_connection_id.is_(None), Stream.zoom_connection_id == access)
    return db.scalars(select(Stream).where(allowed).order_by(Stream.id.desc())).all()


@router.post("/streams", response_model=StreamOut, status_code=201)
def create_stream(
    data: StreamIn,
    db: Session = Depends(get_db),
    access: int | None = Depends(zoom_access),
    client_id: str = Depends(track_client),
):
    """Новый эфир. Если указана ссылка или ID встречи Zoom, сообщения из её чата попадут сюда."""
    external_id = None
    if data.zoom_meeting:
        if access is None:
            raise HTTPException(400, "Сначала подключите Zoom: страница /zoom.html")
        external_id = f"zoom:{access}:{data.zoom_meeting}"
    if external_id and db.scalar(select(Stream.id).where(Stream.external_id == external_id)):
        raise HTTPException(409, "Эфир для этой Zoom-встречи уже есть")
    stream = Stream(
        title=data.title,
        topic=data.topic,
        created_by=client_id,
        external_id=external_id,
        zoom_connection_id=access if external_id else None,
    )
    db.add(stream)
    db.commit()
    return stream


# ---------- Сообщения ----------


@router.post("/messages", response_model=MessageOut, status_code=201)
async def create_message(
    data: MessageIn,
    db: Session = Depends(get_db),
    access: int | None = Depends(zoom_access),
    client_id: str = Depends(track_client),
    x_anthropic_key: str = Header(default=""),
):
    """Принимает сообщение из чата эфира, проверяет и сохраняет.

    Заголовок X-Anthropic-Key: свой ключ модератора. Он используется только
    для этого запроса и нигде не сохраняется.
    """
    stream = get_stream(db, data.stream_id, access)
    words = load_words(db)

    verdict = await moderate(data.text, stream.topic, words, x_anthropic_key)
    message = await store_message(db, stream, data.author, data.text, verdict, source=data.source, client_id=client_id)
    return MessageOut.model_validate(message)


@router.get("/streams/{stream_id}/messages", response_model=list[MessageOut])
def list_messages(
    stream_id: int,
    decision: str | None = Query(default=None, pattern="^(allow|hide|escalate)$"),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    access: int | None = Depends(zoom_access),
    _=Depends(track_client),
):
    """История сообщений эфира, новые сверху. Панель также опрашивает этот адрес, если WebSocket недоступен."""
    get_stream(db, stream_id, access)
    query = select(Message).where(Message.stream_id == stream_id)
    if decision:
        query = query.where(Message.decision == decision)
    return db.scalars(query.order_by(Message.id.desc()).limit(limit)).all()


@router.post("/messages/{message_id}/review", response_model=MessageOut)
async def review_message(
    message_id: int,
    data: ReviewIn,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
    access: int | None = Depends(zoom_access),
    client_id: str = Depends(track_client),
):
    """Решение модератора: approve показывает сообщение, reject скрывает."""
    message = db.get(Message, message_id)
    if message is None or not can_open(message.stream, access):
        raise HTTPException(404, "Сообщение не найдено")
    message.review = "approved" if data.action == "approve" else "rejected"
    message.reviewed_at = utcnow()
    message.reviewed_by = client_id
    db.commit()

    if message.source == "zoom" and data.action == "reject":
        from app.routers.zoom import delete_after_review  # импорт здесь: иначе циклический импорт

        background.add_task(delete_after_review, message.id)

    await broadcast_message(message, event="review")
    return MessageOut.model_validate(message)


# ---------- Статистика эфира ----------


@router.get("/streams/{stream_id}/stats", response_model=StreamStats)
def stream_stats(
    stream_id: int,
    db: Session = Depends(get_db),
    access: int | None = Depends(zoom_access),
    _=Depends(track_client),
):
    get_stream(db, stream_id, access)
    base = select(func.count(Message.id)).where(Message.stream_id == stream_id)

    def count(*conditions) -> int:
        return db.scalar(base.where(*conditions)) or 0

    by_category = dict(
        db.execute(
            select(Message.category, func.count(Message.id))
            .where(Message.stream_id == stream_id)
            .group_by(Message.category)
        ).all()
    )
    return StreamStats(
        total=count(),
        allowed=count(Message.decision == "allow"),
        hidden=count(Message.decision == "hide"),
        escalated=count(Message.decision == "escalate"),
        pending=count(Message.decision == "escalate", Message.review.is_(None)),
        by_ai=count(Message.checked_by == "ai"),
        by_category=by_category,
    )


# ---------- WebSocket ----------


def ws_allowed(stream_id: int, zoom_key: str) -> bool:
    with SessionLocal() as db:
        connection = find_connection(db, zoom_key)
        return can_open(db.get(Stream, stream_id), connection.id if connection else None)


@router.websocket("/ws/streams/{stream_id}")
async def stream_ws(websocket: WebSocket, stream_id: int):
    """Панель подключается сюда и получает события: message (новое), review (решение), update (удалено в Zoom).

    Для закрытого эфира первым сообщением нужно прислать ключ доступа Zoom:
    браузер не умеет добавлять заголовки к WebSocket, а в адресе ключ попал бы в логи.
    """
    await websocket.accept()
    try:
        if not ws_allowed(stream_id, ""):
            key = await asyncio.wait_for(websocket.receive_text(), timeout=10)
            if not ws_allowed(stream_id, key):
                await websocket.close(code=4403)
                return
        await manager.connect(stream_id, websocket)
        while True:
            await websocket.receive_text()  # клиент может слать ping, нам он не нужен
    except asyncio.TimeoutError:
        await websocket.close(code=4403)
    except WebSocketDisconnect:
        pass
    finally:
        manager.disconnect(stream_id, websocket)
