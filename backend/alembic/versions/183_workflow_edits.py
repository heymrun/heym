"""Who saved each version of a workflow, kept after the version's graph is deleted."""

from alembic import op

revision: str = "183_workflow_edits"
down_revision: str = "182_llm_pricing_models_dev"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    """Add the table and fill it from the stored versions. Idempotent.

    A stored version names the user who replaced it, so version N gives the save that
    produced version N + 1. What produced the oldest known version is only known when that
    is the workflow's first one: versions are deleted after 7 days, so a younger workflow
    still has them all, and an untouched one never had any. Otherwise its row has no name.
    """
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS workflow_edits (
            id UUID NOT NULL PRIMARY KEY,
            workflow_id UUID NOT NULL REFERENCES workflows(id) ON DELETE CASCADE,
            version_number INTEGER NOT NULL,
            edited_by_id UUID REFERENCES users(id) ON DELETE SET NULL,
            edited_at TIMESTAMP WITH TIME ZONE,
            comment TEXT,
            comment_by_id UUID REFERENCES users(id) ON DELETE SET NULL,
            comment_at TIMESTAMP WITH TIME ZONE
        )
        """
    )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS ix_workflow_edits_workflow_version "
        "ON workflow_edits (workflow_id, version_number)"
    )
    op.execute(
        """
        INSERT INTO workflow_edits (id, workflow_id, version_number, edited_by_id, edited_at)
        SELECT gen_random_uuid(), workflow_id, version_number + 1, created_by_id, created_at
        FROM workflow_versions
        ON CONFLICT (workflow_id, version_number) DO NOTHING
        """
    )
    op.execute(
        """
        INSERT INTO workflow_edits (id, workflow_id, version_number, edited_by_id, edited_at)
        SELECT
            gen_random_uuid(),
            known.id,
            known.oldest,
            CASE WHEN known.is_first AND known.kind = 'workflow' THEN known.owner_id END,
            CASE WHEN known.is_first THEN known.created_at END
        FROM (
            SELECT
                w.id,
                w.owner_id,
                w.kind,
                w.created_at,
                COALESCE(v.oldest, 1) AS oldest,
                COALESCE(v.oldest, 1) = 1 AND (
                    w.created_at > now() - INTERVAL '7 days' OR w.updated_at = w.created_at
                ) AS is_first
            FROM workflows w
            LEFT JOIN (
                SELECT workflow_id, MIN(version_number) AS oldest
                FROM workflow_versions
                GROUP BY workflow_id
            ) v ON v.workflow_id = w.id
        ) known
        ON CONFLICT (workflow_id, version_number) DO NOTHING
        """
    )


def downgrade() -> None:
    """Drop the table. The comments and the edits older than 7 days are lost."""
    op.execute("DROP TABLE IF EXISTS workflow_edits")
