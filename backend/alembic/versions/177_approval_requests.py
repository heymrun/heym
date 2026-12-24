"""What a waiting run asks, who may answer it, and who answered it where."""

from alembic import op

revision: str = "177_approval_requests"
down_revision: str = "176_queue_browser_input"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    """Add the columns and the table of the people a request names.

    A Slack question or form that still waits, or was answered lately, learns what it is.
    Idempotent, for a stamped or restored database.
    """
    op.execute(
        """
        ALTER TABLE hitl_requests
            ADD COLUMN IF NOT EXISTS kind VARCHAR(20) NOT NULL DEFAULT 'approval',
            ADD COLUMN IF NOT EXISTS question JSON,
            ADD COLUMN IF NOT EXISTS deciders_only BOOLEAN NOT NULL DEFAULT false,
            ADD COLUMN IF NOT EXISTS answer JSON,
            ADD COLUMN IF NOT EXISTS decided_by_user_id UUID
                REFERENCES users(id) ON DELETE SET NULL,
            ADD COLUMN IF NOT EXISTS decided_by_name VARCHAR(255),
            ADD COLUMN IF NOT EXISTS decided_in VARCHAR(20),
            ADD COLUMN IF NOT EXISTS decided_in_id VARCHAR(64),
            ADD COLUMN IF NOT EXISTS conversation_id UUID,
            ADD COLUMN IF NOT EXISTS asked_at TIMESTAMP WITH TIME ZONE,
            ADD COLUMN IF NOT EXISTS remind_at TIMESTAMP WITH TIME ZONE,
            ADD COLUMN IF NOT EXISTS reminded_at TIMESTAMP WITH TIME ZONE
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS hitl_request_deciders (
            request_id UUID NOT NULL REFERENCES hitl_requests(id) ON DELETE CASCADE,
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            PRIMARY KEY (request_id, user_id)
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_hitl_request_deciders_user_id "
        "ON hitl_request_deciders (user_id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_hitl_requests_remind_at ON hitl_requests (remind_at) "
        "WHERE remind_at IS NOT NULL AND reminded_at IS NULL"
    )
    # The list of requests looks up the board each run belongs to.
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_board_card_runs_execution_history_id "
        "ON board_card_runs (execution_history_id)"
    )
    op.execute(
        """
        UPDATE hitl_requests
        SET kind = CASE original_agent_output #>> '{_slack,kind}'
            WHEN 'buttons' THEN 'choice' ELSE 'form' END
        WHERE (status = 'pending' OR resolved_at > now() - interval '30 days')
          AND original_agent_output #>> '{_slack,kind}' IN ('buttons', 'form')
        """
    )
    # A planted demo review has no agent that could revise it.
    op.execute(
        """
        UPDATE hitl_requests
        SET question = '{"kind": "approval", "can_edit": true, "can_request_changes": false}'
        WHERE status = 'pending' AND execution_snapshot ->> 'seeded_review' = 'true'
        """
    )


def downgrade() -> None:
    """Drop them."""
    op.execute("DROP INDEX IF EXISTS ix_board_card_runs_execution_history_id")
    op.execute("DROP INDEX IF EXISTS ix_hitl_requests_remind_at")
    op.execute("DROP TABLE IF EXISTS hitl_request_deciders")
    op.execute(
        """
        ALTER TABLE hitl_requests
            DROP COLUMN IF EXISTS kind,
            DROP COLUMN IF EXISTS question,
            DROP COLUMN IF EXISTS deciders_only,
            DROP COLUMN IF EXISTS answer,
            DROP COLUMN IF EXISTS decided_by_user_id,
            DROP COLUMN IF EXISTS decided_by_name,
            DROP COLUMN IF EXISTS decided_in,
            DROP COLUMN IF EXISTS decided_in_id,
            DROP COLUMN IF EXISTS conversation_id,
            DROP COLUMN IF EXISTS asked_at,
            DROP COLUMN IF EXISTS remind_at,
            DROP COLUMN IF EXISTS reminded_at
        """
    )
