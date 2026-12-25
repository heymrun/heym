"""The chat turn each conversation is running, so it continues after a restart."""

from alembic import op

revision: str = "181_dashboard_chat_turns"
down_revision: str = "180_browser_vault_entries"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    """Add the tables. Idempotent, for a stamped or restored database.

    Both are empty while no chat runs: a turn's row goes when its reply is done, and its steps
    go with it.
    """
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS dashboard_chat_turns (
            conversation_id UUID NOT NULL PRIMARY KEY
                REFERENCES dashboard_conversations(id) ON DELETE CASCADE,
            turn_id UUID NOT NULL,
            message_id UUID NOT NULL,
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            public_base_url TEXT NOT NULL,
            settings JSONB,
            worker_id VARCHAR(255) NOT NULL,
            recoveries INTEGER NOT NULL DEFAULT 0,
            started_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
            heartbeat_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS dashboard_chat_turn_steps (
            id BIGSERIAL PRIMARY KEY,
            conversation_id UUID NOT NULL
                REFERENCES dashboard_chat_turns(conversation_id) ON DELETE CASCADE,
            turn_id UUID NOT NULL,
            sealed TEXT NOT NULL
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_dashboard_chat_turn_steps_conversation_id "
        "ON dashboard_chat_turn_steps (conversation_id)"
    )


def downgrade() -> None:
    """Drop the tables; a turn interrupted by the restart is then lost, as before they existed."""
    op.execute("DROP TABLE IF EXISTS dashboard_chat_turn_steps")
    op.execute("DROP TABLE IF EXISTS dashboard_chat_turns")
