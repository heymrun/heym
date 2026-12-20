"""Who forked a conversation, so the person who started a fork can delete it."""

from alembic import op

revision: str = "172_conversation_started_by"
down_revision: str = "171_reply_version_started_at"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    """Add the nullable starter; only the owner deletes a fork made before it was kept.

    Idempotent: a database that already has the column (a stamped or restored one) still
    reaches this revision.
    """
    op.execute(
        "ALTER TABLE dashboard_conversations ADD COLUMN IF NOT EXISTS started_by_user_id UUID "
        "CONSTRAINT fk_dashboard_conversations_started_by REFERENCES users(id) ON DELETE SET NULL"
    )


def downgrade() -> None:
    """Drop the starter; only a conversation's owner deletes it again."""
    op.execute("ALTER TABLE dashboard_conversations DROP COLUMN IF EXISTS started_by_user_id")
