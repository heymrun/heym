"""Personal chat projects and the board a Work chat opens."""

import sqlalchemy as sa

from alembic import op

revision: str = "170_chat_projects"
down_revision: str = "169_reply_next_prompt"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    """Recover the board from the last saved Work board command in older chats."""
    op.add_column("dashboard_conversations", sa.Column("project", sa.String(80)))
    op.add_column(
        "dashboard_conversations",
        sa.Column("board_id", sa.Uuid(), sa.ForeignKey("boards.id", ondelete="SET NULL")),
    )
    op.execute(
        """
        WITH latest AS (
            SELECT DISTINCT ON (conversation_id) conversation_id,
                substring(content from '"board":\\{"board_id":"([0-9a-f-]{36})"') AS board
            FROM dashboard_messages
            WHERE role = 'user' AND content LIKE '%<heym-work-board-context>%</heym-work-board-context>%'
            ORDER BY conversation_id, created_at DESC, id DESC
        )
        UPDATE dashboard_conversations c SET board_id = b.id
        FROM latest JOIN boards b ON b.id::text = latest.board
        WHERE c.id = latest.conversation_id AND c.source = 'chat' AND c.client = 'work'
        """
    )


def downgrade() -> None:
    """Remove personal organization metadata without changing messages."""
    op.drop_column("dashboard_conversations", "board_id")
    op.drop_column("dashboard_conversations", "project")
