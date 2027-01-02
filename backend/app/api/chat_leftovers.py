"""What a one-time job in Chat leaves behind: credentials, data tables, variables and files.

`delete_leftovers` removes them after the user agreed, through the same confirmation as the other
delete tools (`chat_cleanup.py`). It reaches only what this user owns and what came into being
during this conversation, so Chat never gets a way to delete an older credential or table.
Deletion runs the code of the endpoints the Credentials, DataTable, Variables and Drive tabs use.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import String, cast, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.credentials import delete_credential
from app.api.data_tables import delete_data_table
from app.api.files import delete_file_endpoint
from app.api.global_variables import delete_global_variable
from app.db.models import (
    Credential,
    DashboardConversation,
    DataTable,
    GeneratedFile,
    GlobalVariable,
    User,
    Workflow,
)
from app.services.file_origin import CHAT_CONVERSATION_KEY, SESSION_KEY
from app.services.workflow_access import workflow_access_clause

LeftoverRow = Credential | DataTable | GlobalVariable | GeneratedFile

LEFTOVER_NOT_FOUND = (
    "Not found, not this user's, or older than this conversation. It can be deleted in its own tab."
)
_NAMED = (Credential, DataTable, GlobalVariable)


def leftover_kind(row: LeftoverRow) -> str:
    if isinstance(row, Credential):
        return "credential"
    if isinstance(row, DataTable):
        return "data table"
    if isinstance(row, GlobalVariable):
        return "global variable"
    return "Drive file"


def leftover_name(row: LeftoverRow) -> str:
    return row.filename if isinstance(row, GeneratedFile) else row.name


async def _started(db: AsyncSession, conversation_id: uuid.UUID | None) -> datetime | None:
    if conversation_id is None:
        return None
    return await db.scalar(
        select(DashboardConversation.created_at).where(DashboardConversation.id == conversation_id)
    )


async def leftover_rows(
    db: AsyncSession, user: User, conversation_id: uuid.UUID | None, ids: Sequence[uuid.UUID]
) -> dict[str, LeftoverRow]:
    """The user's own items among `ids` that came into being during this conversation."""
    started = await _started(db, conversation_id)
    if started is None or not ids:
        return {}
    found: dict[str, LeftoverRow] = {}
    for model in _NAMED:
        rows = await db.scalars(
            select(model).where(
                model.id.in_(ids), model.owner_id == user.id, model.created_at >= started
            )
        )
        found.update({str(row.id): row for row in rows.all()})
    files = await db.scalars(
        select(GeneratedFile).where(
            GeneratedFile.id.in_(ids),
            GeneratedFile.owner_id == user.id,
            _made_by(conversation_id, CHAT_CONVERSATION_KEY, SESSION_KEY),
        )
    )
    found.update({str(row.id): row for row in files.all()})
    return {str(i): found[str(i)] for i in ids if str(i) in found}


def _made_by(conversation_id: uuid.UUID | None, *keys: str) -> Any:
    metadata = GeneratedFile.metadata_json
    return or_(*(metadata[key].as_string() == str(conversation_id) for key in keys))


async def leftovers_of_run(
    db: AsyncSession,
    user: User,
    conversation_id: uuid.UUID | None,
    nodes: Sequence[Mapping[str, Any]],
    run_started: datetime,
) -> list[dict[str, str]]:
    """What the run used that was set up during this conversation, and the files it made."""
    started = await _started(db, conversation_id)
    if started is None:
        return []
    graph = json.dumps(list(nodes), default=str)
    rows: list[LeftoverRow] = []
    for model in _NAMED:
        recent = await db.scalars(
            select(model)
            .where(model.owner_id == user.id, model.created_at >= started)
            .order_by(model.created_at)
        )
        rows += [
            row
            for row in recent.all()
            if (_uses_variable(nodes, graph, row.name) if model is GlobalVariable else False)
            or str(row.id) in graph
        ]
    files = await db.scalars(
        select(GeneratedFile)
        .where(
            GeneratedFile.owner_id == user.id,
            GeneratedFile.created_at >= run_started,
            _made_by(conversation_id, SESSION_KEY),
        )
        .order_by(GeneratedFile.created_at)
    )
    rows += files.all()
    return [
        {"id": str(row.id), "kind": leftover_kind(row), "name": leftover_name(row)} for row in rows
    ]


def _uses_variable(nodes: Sequence[Mapping[str, Any]], graph: str, name: str) -> bool:
    written = any(
        isinstance(data := node.get("data"), Mapping)
        and data.get("isGlobal")
        and data.get("variableName") == name
        for node in nodes
    )
    return written or f"$global.{name}" in graph


async def leftover_details(db: AsyncSession, user: User, row: LeftoverRow) -> tuple[str, ...]:
    """What the question says about an item: its kind, its date and what else uses it."""
    needle = f"$global.{row.name}" if isinstance(row, GlobalVariable) else str(row.id)
    uses = await db.scalars(
        select(Workflow.name)
        .where(
            workflow_access_clause(user.id, is_admin=False),
            cast(Workflow.nodes, String).contains(needle, autoescape=True),
        )
        .order_by(Workflow.name)
    )
    details = [leftover_kind(row), f"added {row.created_at.date().isoformat()}"]
    names = [str(name) for name in uses.all()]
    if names:
        rest = len(names) - 3
        shown = ", ".join(names[:3])
        details.append(f"used by {shown} and {rest} more" if rest > 0 else f"used by {shown}")
    return tuple(details)


async def delete_leftover(db: AsyncSession, user: User, row: LeftoverRow) -> None:
    """Delete one item the way its own tab does. Raises HTTPException when that is refused."""
    if isinstance(row, Credential):
        await delete_credential(row.id, current_user=user, db=db)
    elif isinstance(row, DataTable):
        await delete_data_table(row.id, current_user=user, db=db)
    elif isinstance(row, GlobalVariable):
        await delete_global_variable(row.id, current_user=user, db=db)
    else:
        await delete_file_endpoint(row.id, user=user, db=db)
    await db.commit()
