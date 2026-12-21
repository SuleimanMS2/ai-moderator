"""Новые стоп-слова по умолчанию (мат, английские, замаскированные) в уже работающую базу

Новая база получает все слова через seed() при запуске.
В базу, где слова уже есть, добавляем только недостающие.

Revision ID: 4c1f9d2a7b30
Revises: 73b0e82a5c71
Create Date: 2026-12-21
"""
from datetime import datetime
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "4c1f9d2a7b30"
down_revision: Union[str, Sequence[str], None] = "73b0e82a5c71"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

words = sa.table(
    "banned_words",
    sa.column("word", sa.String),
    sa.column("category", sa.String),
    sa.column("created_at", sa.DateTime),
)


def upgrade() -> None:
    from app.moderation.rules import DEFAULT_WORDS

    conn = op.get_bind()
    existing = set(conn.execute(sa.select(words.c.word)).scalars())
    if not existing:
        return  # новая база: слова добавит seed()
    now = datetime.utcnow()
    rows = [{"word": w, "category": c, "created_at": now} for w, c in DEFAULT_WORDS.items() if w not in existing]
    if rows:
        op.bulk_insert(words, rows)


def downgrade() -> None:
    pass  # слова могли уже использоваться в статистике, оставляем
