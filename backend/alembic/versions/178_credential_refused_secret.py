"""Which secret of a credential its provider refused."""

from alembic import op

revision: str = "178_credential_refused_secret"
down_revision: str = "177_approval_requests"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    """Add the column. Idempotent, for a stamped or restored database."""
    op.execute("ALTER TABLE credentials ADD COLUMN IF NOT EXISTS refused_secret_hash VARCHAR(64)")


def downgrade() -> None:
    """Drop the column."""
    op.execute("ALTER TABLE credentials DROP COLUMN IF EXISTS refused_secret_hash")
