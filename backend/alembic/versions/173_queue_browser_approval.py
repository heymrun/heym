"""Whether the client that queued a message can answer the browser before it sends a form."""

from alembic import op

revision: str = "173_queue_browser_approval"
down_revision: str = "172_conversation_started_by"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    """Add the flag; messages queued before it keep the question in the chat.

    Idempotent: a database that already has the column (a stamped or restored one) still
    reaches this revision.
    """
    op.execute(
        "ALTER TABLE dashboard_chat_queue_items ADD COLUMN IF NOT EXISTS "
        "browser_approval BOOLEAN NOT NULL DEFAULT false"
    )


def downgrade() -> None:
    """Drop the flag; a queued message's form is asked about in the chat again."""
    op.execute("ALTER TABLE dashboard_chat_queue_items DROP COLUMN IF EXISTS browser_approval")
