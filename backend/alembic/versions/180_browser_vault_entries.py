"""The vault of a browser agent: values it fills in on a page."""

from alembic import op

revision: str = "180_browser_vault_entries"
down_revision: str = "179_repair_data_table_surrogates"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    """Add the table. Idempotent, for a stamped or restored database.

    Its unique key starts with the credential, so it also serves the lookup of one agent's vault.
    """
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS browser_vault_entries (
            id UUID NOT NULL PRIMARY KEY,
            credential_id UUID NOT NULL REFERENCES credentials(id) ON DELETE CASCADE,
            key VARCHAR(100) NOT NULL,
            description VARCHAR(500) NOT NULL,
            encrypted_value TEXT NOT NULL,
            site VARCHAR(255) NOT NULL,
            shared BOOLEAN NOT NULL DEFAULT false,
            created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
            CONSTRAINT uq_browser_vault_entry_key UNIQUE (credential_id, key)
        )
        """
    )


def downgrade() -> None:
    """Drop the table with every saved value; they have to be entered again afterwards."""
    op.execute("DROP TABLE IF EXISTS browser_vault_entries")
