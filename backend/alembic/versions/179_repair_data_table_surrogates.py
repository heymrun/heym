"""Repair data table rows that hold half an emoji.

A lone surrogate made the whole table unreadable: listing its rows failed, and so did every
filter, sort and unique check, because PostgreSQL refuses to read such a row with ->>.
New values are repaired when they are written, see app/db/json_codec.py.
"""

import re

import sqlalchemy as sa

from alembic import op

revision: str = "179_repair_data_table_surrogates"
down_revision: str = "178_credential_refused_secret"
branch_labels: None = None
depends_on: None = None

# One JSON escape at a time, so an escaped backslash never pairs with the text after it.
_JSON_ESCAPE = re.compile(
    r"\\(?:ud[89ab][0-9a-f]{2}\\ud[c-f][0-9a-f]{2}|(?P<lone>ud[89a-f][0-9a-f]{2})|.)",
    re.IGNORECASE,
)
_BATCH_SIZE = 500


def upgrade() -> None:
    """Replace lone surrogates with the replacement character; other rows stay as they are."""
    conn = op.get_bind()
    # Every emoji matches this, so the rows are checked one by one.
    candidates = (
        conn.execute(sa.text(r"SELECT id FROM data_table_rows WHERE data::text ~* '\\ud[89a-f]'"))
        .scalars()
        .all()
    )
    for start in range(0, len(candidates), _BATCH_SIZE):
        rows = conn.execute(
            sa.text("SELECT id, data::text FROM data_table_rows WHERE id = ANY(:ids)"),
            {"ids": candidates[start : start + _BATCH_SIZE]},
        ).all()
        for row_id, stored in rows:
            repaired = _JSON_ESCAPE.sub(
                lambda match: r"\ufffd" if match["lone"] else match[0], stored
            )
            if repaired != stored:
                conn.execute(
                    sa.text("UPDATE data_table_rows SET data = CAST(:data AS json) WHERE id = :id"),
                    {"data": repaired, "id": row_id},
                )


def downgrade() -> None:
    """Nothing to undo: the half characters carried no text."""
