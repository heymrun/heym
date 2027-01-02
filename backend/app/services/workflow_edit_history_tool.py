"""A workflow's Edit History for the dashboard chat (and therefore `heym_chat` over MCP).

`get_workflow_edit_history` answers who changed a workflow, when, how often, and which
comments users wrote on its versions. It only reads: comments are written in the Edit History
dialog, never by a tool. People are named, their email addresses stay out.
"""

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.workflow_access import get_accessible_workflow
from app.services.workflow_edits import EditEntry, editor_totals, list_edits

TOOL_NAME = "get_workflow_edit_history"
DEFAULT_LIMIT = 20
MAX_LIMIT = 50
# 50 entries stay well below the size at which the chat shortens a tool result.
_MAX_COMMENT_CHARS = 1000

_UNRECORDED_NOTE = (
    "Some earlier edits have no entry: they were made before Heym recorded who edits a "
    "workflow, or the owner cleared the history. total_edits can be too low for them."
)

TOOL_DEFINITION: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": TOOL_NAME,
        "description": (
            "Edit History of ONE workflow: who changed it, when, how many times, and the "
            "comments users wrote on its versions. Use when the user asks who last edited a "
            "workflow, when it was last changed, how many times it was edited, what someone "
            "changed it for, or which comments its versions have. Get workflow_id from "
            "list_workflows first. Returns total_edits, last_edit, editors (edits per person, "
            "most recent first) and a page of versions, newest first. Every edit counts, also "
            "one made by Chat or over MCP. This is about changes to the workflow; for its runs "
            "use get_workflow_run_history. It only reads: a comment is written by the user in "
            "the workflow's Edit History dialog."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "workflow_id": {
                    "type": "string",
                    "description": "UUID of the workflow (from list_workflows).",
                },
                "limit": {
                    "type": "integer",
                    "description": "Max versions to list (default 20, max 50).",
                },
                "offset": {
                    "type": "integer",
                    "description": "Versions to skip, for paging when has_more is true. Default 0.",
                },
            },
            "required": ["workflow_id"],
        },
    },
}


def _iso(value: datetime | None) -> str | None:
    return value.astimezone(timezone.utc).isoformat() if value is not None else None


def _whole_number(raw: Any, default: int, low: int, high: int | None = None) -> int:
    if isinstance(raw, bool) or not isinstance(raw, int):
        return default
    value = max(low, raw)
    return value if high is None else min(value, high)


def _row(entry: EditEntry) -> dict[str, Any]:
    comment = entry.comment
    if comment is not None and len(comment) > _MAX_COMMENT_CHARS:
        comment = comment[:_MAX_COMMENT_CHARS] + "..."
    row: dict[str, Any] = {
        "version": entry.version_number,
        "action": "created" if entry.version_number == 1 and entry.edited_at else "edited",
        "by": entry.edited_by_name,
        "at": _iso(entry.edited_at),
        "comment": comment,
    }
    if entry.is_current:
        row["current"] = True
    else:
        row["can_be_restored"] = entry.version_id is not None
    if comment is not None and entry.comment_by_id != entry.edited_by_id:
        row["comment_by"] = entry.comment_by_name
    return row


async def get_workflow_edit_history(
    db: AsyncSession, user_id: uuid.UUID, args: dict[str, Any]
) -> dict[str, Any]:
    """Return the edits of one workflow the user can open, or ``{"error": ...}``."""
    try:
        workflow_id = uuid.UUID(str(args.get("workflow_id")))
    except ValueError:
        return {"error": "Invalid workflow_id"}
    workflow = await get_accessible_workflow(db, workflow_id, user_id)
    if workflow is None:
        return {"error": "Workflow not found or no access"}

    limit = _whole_number(args.get("limit"), DEFAULT_LIMIT, 1, MAX_LIMIT)
    offset = _whole_number(args.get("offset"), 0, 0)
    history = await list_edits(db, workflow, limit=limit, offset=offset)
    newest = history.entries[:1]
    if offset:
        newest = (await list_edits(db, workflow, limit=1)).entries
    last_edit = _row(newest[0]) if newest and history.total_edits else None

    payload: dict[str, Any] = {
        "workflow_id": str(workflow.id),
        "workflow_name": workflow.name,
        "total_edits": history.total_edits,
        "last_edit": last_edit,
        "editors": [
            {
                "name": total.name,
                "edits": total.edits,
                "last_edited_at": _iso(total.last_edited_at),
            }
            for total in await editor_totals(db, workflow.id)
        ],
        "versions": [_row(entry) for entry in history.entries],
        "returned": len(history.entries),
        "has_more": history.has_more,
    }
    if history.has_unrecorded_edits:
        payload["note"] = _UNRECORDED_NOTE
    return payload


def summarize_edit_history(data: dict[str, Any]) -> str:
    """One line about the result for the step list of a reply."""
    if data.get("error"):
        return f"Error: {str(data['error'])[:150]}"
    return f"{int(data.get('total_edits') or 0)} edit(s), {int(data.get('returned') or 0)} listed"
