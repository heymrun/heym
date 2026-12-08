"""The suggested next message for a reply, kept so a reopened chat shows it at once.

NULL: not asked yet. An empty string: the model saw no likely follow-up.

Revision ID: 169_reply_next_prompt
Revises: 168_reply_versions
"""

import sqlalchemy as sa

from alembic import op

revision: str = "169_reply_next_prompt"
down_revision: str = "168_reply_versions"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    """A nullable column: replies from before stay unasked and are asked when opened."""
    op.add_column("dashboard_messages", sa.Column("next_prompt", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("dashboard_messages", "next_prompt")
