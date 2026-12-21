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
