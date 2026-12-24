"""Whether the client that queued a message shows a form for what only the user can enter."""

from alembic import op

revision: str = "176_queue_browser_input"
down_revision: str = "175_queue_browser_offer"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    """Add the flag; a message queued before it keeps the old behavior.

    Idempotent: a database that already has the column (a stamped or restored one) still
    reaches this revision.
    """
    op.execute(
        "ALTER TABLE dashboard_chat_queue_items ADD COLUMN IF NOT EXISTS "
        "browser_input BOOLEAN NOT NULL DEFAULT false"
    )


def downgrade() -> None:
    """Drop the flag; a queued message's browser stops where a page asks for a secret."""
    op.execute("ALTER TABLE dashboard_chat_queue_items DROP COLUMN IF EXISTS browser_input")
