"""Who started a conversation, and the user's own words an integration passed with it.

Revision ID: 167_conversation_origin
Revises: 166_streamed_operations
"""

import sqlalchemy as sa

from alembic import op

revision: str = "167_conversation_origin"
down_revision: str = "166_streamed_operations"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    """Add nullable columns only: older conversations stay unknown rather than guessed."""
    op.add_column(
        "dashboard_conversations", sa.Column("client", sa.String(length=32), nullable=True)
    )
    op.add_column("dashboard_conversations", sa.Column("first_request", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("dashboard_conversations", "first_request")
    op.drop_column("dashboard_conversations", "client")
