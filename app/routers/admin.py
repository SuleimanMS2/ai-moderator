"""Админ-панель: общая статистика сервиса и стоп-слова.

Доступ по паролю из переменной ADMIN_TOKEN (заголовок X-Admin-Token).
"""

import secrets
from collections import Counter
from datetime import timedelta

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.models import BannedWord, Client, Message, Stream, utcnow
from app.realtime import manager
from app.schemas import WordIn, WordOut


def require_admin(x_admin_token: str = Header(default="")) -> None:
    if not settings.admin_token:
        raise HTTPException(503, "Админка выключена: задайте ADMIN_TOKEN")
    # compare_digest сравнивает за одинаковое время: пароль нельзя подобрать по скорости ответа
    if not secrets.compare_digest(x_admin_token, settings.admin_token):
        raise HTTPException(401, "Неверный пароль")


router = APIRouter(prefix="/api/admin", dependencies=[Depends(require_admin)])


@router.get("/overview")
def overview(db: Session = Depends(get_db)):
    now = utcnow()
    day_ago = now - timedelta(hours=24)

    def count(model_col, *conditions) -> int:
        return db.scalar(select(func.count(model_col)).where(*conditions)) or 0

    # Сообщения по часам за последние сутки (для графика)
    recent = db.scalars(select(Message.created_at).where(Message.created_at >= day_ago)).all()
    per_hour = Counter(int((now - t).total_seconds() // 3600) for t in recent)
    hourly = [per_hour.get(h, 0) for h in range(23, -1, -1)]  # от старых к новым

    # Какие стоп-слова срабатывали чаще всего
    words = Counter()
    for row in db.scalars(select(Message.matched_words).where(Message.matched_words != "")):
        words.update(w for w in row.split(",") if w)

    # Насколько модератор согласен с автоматикой: сравниваем, где решение было однозначным
    agree = count(
        Message.id,
        ((Message.decision == "allow") & (Message.review == "approved"))
        | ((Message.decision == "hide") & (Message.review == "rejected")),
    )
    disagree = count(
        Message.id,
        ((Message.decision == "allow") & (Message.review == "rejected"))
        | ((Message.decision == "hide") & (Message.review == "approved")),
    )

    streams = db.execute(
        select(Stream.id, Stream.title, func.count(Message.id), func.max(Message.created_at))
        .outerjoin(Message)
        .group_by(Stream.id)
        .order_by(Stream.id.desc())
        .limit(20)
    ).all()

    return {
        "users": {
            "total": count(Client.id),
            "panel": count(Client.id, Client.kind == "panel"),
            "api": count(Client.id, Client.kind == "api"),
            "online": count(Client.id, Client.last_seen >= now - timedelta(minutes=2)),
            "new_today": count(Client.id, Client.first_seen >= day_ago),
            "websocket_connections": manager.count(),
        },
        "messages": {
            "total": count(Message.id),
            "today": count(Message.id, Message.created_at >= day_ago),
            "allowed": count(Message.id, Message.decision == "allow"),
            "hidden": count(Message.id, Message.decision == "hide"),
            "escalated": count(Message.id, Message.decision == "escalate"),
            "pending": count(Message.id, Message.decision == "escalate", Message.review.is_(None)),
            "by_ai": count(Message.id, Message.checked_by == "ai"),
            "by_rules": count(Message.id, Message.checked_by == "rules"),
        },
        "by_category": dict(
            db.execute(select(Message.category, func.count(Message.id)).group_by(Message.category)).all()
        ),
        "review_agreement": {"agree": agree, "disagree": disagree},
        "top_words": [{"word": w, "count": c} for w, c in words.most_common(10)],
        "hourly": hourly,
        "streams": [
            {"id": s[0], "title": s[1], "messages": s[2], "last_message_at": s[3].isoformat() + "Z" if s[3] else None}
            for s in streams
        ],
        "ai_enabled_on_server": bool(settings.anthropic_api_key),
        "model": settings.moderator_model,
    }


@router.get("/visitors")
def visitors(db: Session = Depends(get_db)):
    """Все посетители, последние сверху: сколько и как они пробовали сервис."""
    clients = db.scalars(select(Client).order_by(Client.last_seen.desc()).limit(200)).all()

    # Сообщения каждого посетителя по источнику: {(client_id, source): количество}
    by_source = {
        (cid, src): n
        for cid, src, n in db.execute(
            select(Message.client_id, Message.source, func.count(Message.id)).group_by(Message.client_id, Message.source)
        )
    }
    by_ai = dict(
        db.execute(
            select(Message.client_id, func.count(Message.id)).where(Message.checked_by == "ai").group_by(Message.client_id)
        ).all()
    )
    reviews = dict(
        db.execute(
            select(Message.reviewed_by, func.count(Message.id))
            .where(Message.reviewed_by.is_not(None))
            .group_by(Message.reviewed_by)
        ).all()
    )
    streams = dict(
        db.execute(
            select(Stream.created_by, func.count(Stream.id))
            .where(Stream.created_by.is_not(None))
            .group_by(Stream.created_by)
        ).all()
    )

    return [
        {
            "id": c.id,
            "kind": c.kind,
            "user_agent": c.user_agent,
            "first_seen": c.first_seen.isoformat() + "Z",
            "last_seen": c.last_seen.isoformat() + "Z",
            "online": c.last_seen >= utcnow() - timedelta(minutes=2),
            "demo": by_source.get((c.id, "demo"), 0),
            "manual": by_source.get((c.id, "panel"), 0),
            "api": by_source.get((c.id, "api"), 0),
            "ai_checks": by_ai.get(c.id, 0),
            "reviews": reviews.get(c.id, 0),
            "streams_created": streams.get(c.id, 0),
        }
        for c in clients
    ]


@router.get("/visitors/{client_id}")
def visitor_detail(client_id: str, db: Session = Depends(get_db)):
    """Что именно делал посетитель: его сообщения и его решения как модератора."""
    client = db.get(Client, client_id)
    if client is None:
        raise HTTPException(404, "Посетитель не найден")

    def rows(query):
        return [
            {
                "id": m.id,
                "author": m.author,
                "text": m.text,
                "source": m.source,
                "decision": m.decision,
                "category": m.category,
                "checked_by": m.checked_by,
                "review": m.review,
                "created_at": m.created_at.isoformat() + "Z",
            }
            for m in db.scalars(query.order_by(Message.id.desc()).limit(100))
        ]

    return {
        "messages": rows(select(Message).where(Message.client_id == client_id)),
        "reviews": rows(select(Message).where(Message.reviewed_by == client_id)),
    }


@router.get("/words", response_model=list[WordOut])
def list_words(db: Session = Depends(get_db)):
    return db.scalars(select(BannedWord).order_by(BannedWord.category, BannedWord.word)).all()


@router.post("/words", response_model=WordOut, status_code=201)
def add_word(data: WordIn, db: Session = Depends(get_db)):
    word = BannedWord(word=data.word.strip().lower(), category=data.category)
    db.add(word)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Такое слово уже есть")
    return word


@router.delete("/words/{word_id}", status_code=204)
def delete_word(word_id: int, db: Session = Depends(get_db)):
    word = db.get(BannedWord, word_id)
    if word is None:
        raise HTTPException(404, "Слово не найдено")
    db.delete(word)
    db.commit()
