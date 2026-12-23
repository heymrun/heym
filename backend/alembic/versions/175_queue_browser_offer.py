"""Whether the client that queued a message shows a browser task the reply offers."""

from alembic import op

revision: str = "175_queue_browser_offer"
down_revision: str = "174_browser_session_credential"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    """Add the flag; the reply to a message queued before it offers nothing.

    Idempotent: a database that already has the column (a stamped or restored one) still
    reaches this revision.
    """
    op.execute(
        "ALTER TABLE dashboard_chat_queue_items ADD COLUMN IF NOT EXISTS "
        "browser_offer BOOLEAN NOT NULL DEFAULT false"
    )


def downgrade() -> None:
    """Drop the flag; the reply to a queued message offers nothing."""
    op.execute("ALTER TABLE dashboard_chat_queue_items DROP COLUMN IF EXISTS browser_offer")
