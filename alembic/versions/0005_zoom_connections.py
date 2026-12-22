"""Подключения Zoom: у каждой школы свои ключи (в зашифрованном виде) и свои закрытые эфиры

Revision ID: 8d2e6b41f9a7
Revises: 4c1f9d2a7b30
Create Date: 2026-12-22
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "8d2e6b41f9a7"
down_revision: Union[str, Sequence[str], None] = "4c1f9d2a7b30"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "zoom_connections",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("access_hash", sa.String(64), nullable=False),
        sa.Column("webhook_key", sa.String(64), nullable=False),
        sa.Column("account_id", sa.String(100), nullable=False),
        sa.Column("client_id", sa.String(100), nullable=False),
        sa.Column("client_secret_enc", sa.Text(), nullable=False),
        sa.Column("webhook_secret_enc", sa.Text(), nullable=False),
        sa.Column("created_by", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("validated_at", sa.DateTime(), nullable=True),
        sa.Column("last_message_at", sa.DateTime(), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=False, server_default=""),
        sa.UniqueConstraint("access_hash", name="uq_zoom_connections_access_hash"),
        sa.UniqueConstraint("webhook_key", name="uq_zoom_connections_webhook_key"),
    )
    with op.batch_alter_table("streams") as batch_op:
        batch_op.add_column(sa.Column("zoom_connection_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            "fk_streams_zoom_connection_id", "zoom_connections", ["zoom_connection_id"], ["id"]
        )
        batch_op.create_index("ix_streams_zoom_connection_id", ["zoom_connection_id"])


def downgrade() -> None:
    with op.batch_alter_table("streams") as batch_op:
        batch_op.drop_index("ix_streams_zoom_connection_id")
        batch_op.drop_constraint("fk_streams_zoom_connection_id", type_="foreignkey")
        batch_op.drop_column("zoom_connection_id")
    op.drop_table("zoom_connections")
