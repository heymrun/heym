"""Model prices and context windows come from models.dev instead of Helicone."""

from alembic import op

revision: str = "182_llm_pricing_models_dev"
down_revision: str = "181_dashboard_chat_turns"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    """Add the context windows, synced and user-entered, and mark the Helicone rows as legacy.

    The rows stay: they price the traces of models that models.dev no longer lists. The first
    sync replaces the ones it does list. Idempotent, for a stamped or restored database.
    """
    op.execute("ALTER TABLE llm_pricing ADD COLUMN IF NOT EXISTS context_window INTEGER")
    op.execute("ALTER TABLE llm_pricing_override ADD COLUMN IF NOT EXISTS context_window INTEGER")
    op.execute("ALTER TABLE llm_pricing ALTER COLUMN source SET DEFAULT 'models.dev'")
    op.execute("UPDATE llm_pricing SET source = 'legacy' WHERE source = 'helicone'")


def downgrade() -> None:
    """Drop the columns and give the old rows their label back."""
    op.execute("UPDATE llm_pricing SET source = 'helicone' WHERE source = 'legacy'")
    op.execute("ALTER TABLE llm_pricing ALTER COLUMN source SET DEFAULT 'helicone'")
    op.execute("ALTER TABLE llm_pricing_override DROP COLUMN IF EXISTS context_window")
    op.execute("ALTER TABLE llm_pricing DROP COLUMN IF EXISTS context_window")
