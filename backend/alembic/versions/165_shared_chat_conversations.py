"""Shared chat conversations, message authors and the trace session id.

Revision ID: 165_shared_chat_conversations
Revises: 164_agent_mcp_login
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "165_shared_chat_conversations"
down_revision: str = "164_agent_mcp_login"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    """Add nullable columns only; existing rows keep their meaning."""
    op.add_column(
        "dashboard_conversations",
        sa.Column("team_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_dashboard_conversations_team_id",
        "dashboard_conversations",
        "teams",
        ["team_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_dashboard_conversations_team_id", "dashboard_conversations", ["team_id"])
    op.add_column("dashboard_conversations", sa.Column("instructions", sa.Text(), nullable=True))
    op.add_column(
        "dashboard_messages",
        sa.Column("author_user_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_dashboard_messages_author_user_id",
        "dashboard_messages",
        "users",
        ["author_user_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.add_column(
        "dashboard_chat_queue_items",
        sa.Column("author_user_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_dashboard_chat_queue_items_author_user_id",
        "dashboard_chat_queue_items",
        "users",
        ["author_user_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.add_column("llm_traces", sa.Column("session_id", sa.String(length=64), nullable=True))
    # llm_traces is large; build the index without locking writes.
    with op.get_context().autocommit_block():
        op.create_index(
            "ix_llm_traces_session_created",
            "llm_traces",
            ["session_id", "created_at"],
            postgresql_concurrently=True,
            if_not_exists=True,
        )


def downgrade() -> None:
    """Drop the columns; shared conversations become their owners' again."""
    with op.get_context().autocommit_block():
        op.drop_index(
            "ix_llm_traces_session_created",
            table_name="llm_traces",
            postgresql_concurrently=True,
            if_exists=True,
        )
    op.drop_column("llm_traces", "session_id")
    op.drop_constraint(
        "fk_dashboard_chat_queue_items_author_user_id",
        "dashboard_chat_queue_items",
        type_="foreignkey",
    )
    op.drop_column("dashboard_chat_queue_items", "author_user_id")
    op.drop_constraint(
        "fk_dashboard_messages_author_user_id", "dashboard_messages", type_="foreignkey"
    )
    op.drop_column("dashboard_messages", "author_user_id")
    op.drop_column("dashboard_conversations", "instructions")
    op.drop_index("ix_dashboard_conversations_team_id", table_name="dashboard_conversations")
    op.drop_constraint(
        "fk_dashboard_conversations_team_id", "dashboard_conversations", type_="foreignkey"
    )
    op.drop_column("dashboard_conversations", "team_id")
