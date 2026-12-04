"""Add the agent MCP OAuth login credential type.

Revision ID: 164_agent_mcp_login
Revises: 163_mcp_api_key_version
"""

from alembic import op

revision: str = "164_agent_mcp_login"
down_revision: str = "163_mcp_api_key_version"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    """Extend the existing PostgreSQL enum without modifying stored credentials."""
    op.execute("ALTER TYPE credential_type ADD VALUE IF NOT EXISTS 'agent_mcp_login'")


def downgrade() -> None:
    """PostgreSQL cannot remove an enum value without recreating the type."""
