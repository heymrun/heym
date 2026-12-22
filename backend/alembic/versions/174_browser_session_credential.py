"""Add the credential type of a browser agent: a website and its session cookies."""

from alembic import op

revision: str = "174_browser_session_credential"
down_revision: str = "173_queue_browser_approval"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    """Extend the enum; stored credentials stay as they are."""
    op.execute("ALTER TYPE credential_type ADD VALUE IF NOT EXISTS 'browser_session'")


def downgrade() -> None:
    """PostgreSQL cannot remove an enum value without recreating the type."""
