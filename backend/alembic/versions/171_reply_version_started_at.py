"""When a regenerated reply version started, so its duration counts from the regenerate."""

from alembic import op

revision: str = "171_reply_version_started_at"
down_revision: str = "170_chat_projects"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    """Add the nullable start time; versions saved before it fall back to the question's time.

    Idempotent: a database that already has the columns (a stamped or restored one) still
    reaches this revision.
    """
    op.execute(
        "ALTER TABLE dashboard_messages ADD COLUMN IF NOT EXISTS "
        "reply_started_at TIMESTAMP WITH TIME ZONE"
    )
    op.execute(
        "ALTER TABLE dashboard_message_versions ADD COLUMN IF NOT EXISTS "
        "reply_started_at TIMESTAMP WITH TIME ZONE"
    )


def downgrade() -> None:
    """Drop the start times; replies show their duration from the question again."""
    op.execute("ALTER TABLE dashboard_message_versions DROP COLUMN IF EXISTS reply_started_at")
    op.execute("ALTER TABLE dashboard_messages DROP COLUMN IF EXISTS reply_started_at")
