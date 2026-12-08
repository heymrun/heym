"""Versions of a chat reply: Regenerate keeps every answer, and the reply shows the chosen one.

The reply's own row in dashboard_messages always holds the version it shows, so history,
search and forks read it as before. dashboard_message_versions keeps every version of a reply
that was regenerated at least once, the shown one included.

Revision ID: 168_reply_versions
Revises: 167_conversation_origin
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "168_reply_versions"
down_revision: str = "167_conversation_origin"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    """A version table and two nullable counters: replies never regenerated stay as they are."""
    op.add_column("dashboard_messages", sa.Column("version", sa.Integer(), nullable=True))
    op.add_column("dashboard_messages", sa.Column("version_count", sa.Integer(), nullable=True))
    op.create_table(
        "dashboard_message_versions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "message_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("dashboard_messages.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("tool_calls", postgresql.JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("message_id", "position", name="uq_dashboard_message_version"),
    )
    op.create_index(
        "ix_dashboard_message_versions_message_id",
        "dashboard_message_versions",
        ["message_id"],
    )


def downgrade() -> None:
    """Drops every version but the one each reply shows."""
    op.drop_index(
        "ix_dashboard_message_versions_message_id", table_name="dashboard_message_versions"
    )
    op.drop_table("dashboard_message_versions")
    op.drop_column("dashboard_messages", "version_count")
    op.drop_column("dashboard_messages", "version")
