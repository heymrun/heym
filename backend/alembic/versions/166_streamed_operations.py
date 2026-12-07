"""Streamed AI operations a client may retry with the same Idempotency-Key.

Revision ID: 166_streamed_operations
Revises: 165_shared_chat_conversations
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "166_streamed_operations"
down_revision: str = "165_shared_chat_conversations"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    """A new table only; nothing existing changes."""
    op.create_table(
        "streamed_operations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="running"),
        sa.Column("result", postgresql.JSONB(), nullable=True),
        sa.Column(
            "heartbeat_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("user_id", "idempotency_key", name="uq_streamed_operations_user_key"),
    )
    op.create_index("ix_streamed_operations_heartbeat_at", "streamed_operations", ["heartbeat_at"])


def downgrade() -> None:
    op.drop_index("ix_streamed_operations_heartbeat_at", table_name="streamed_operations")
    op.drop_table("streamed_operations")
