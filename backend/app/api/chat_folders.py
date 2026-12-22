"""Workflow folders in chat: list, create, rename, move, and put workflows in them.

These are the folders of the Workflows tab, which Heym Work shows on its Home. Changes run the
folder routes' code, so ownership checks and audit lines are the same. Deleting a folder deletes
the workflows in it, so that tool asks first and lives with the other delete tools in
`chat_cleanup.py`; `delete_emptied_folder` is its last step.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.chat_boards import _strip_formats, _validation_message
from app.api.folders import (
    create_folder,
    delete_folder,
    move_workflow_to_folder,
    remove_workflow_from_folder,
    update_folder,
)
from app.db.models import Folder, User, Workflow
from app.models.schemas import FolderCreate, FolderUpdate
from app.services.workflow_access import workflow_access_clause
from app.services.workflow_folder_tree import FolderRow, FolderTree, load_folder_tree

LIST_WORKFLOW_FOLDERS_TOOL = "list_workflow_folders"
CREATE_WORKFLOW_FOLDER_TOOL = "create_workflow_folder"
UPDATE_WORKFLOW_FOLDER_TOOL = "update_workflow_folder"
MOVE_WORKFLOWS_TOOL = "move_workflows_to_folder"

MAX_MOVED_WORKFLOWS = 50
MAX_LISTED_WORKFLOWS = 100
NAME_MAX_LENGTH = 255
DESCRIPTION_MAX_LENGTH = 500

FOLDER_NOT_FOUND = "Folder not found. Use an id from list_workflow_folders."
WORKFLOW_NOT_FOUND = "Not found, or not shared with this user."
WIDGET_WORKFLOW = "It is a dashboard widget's workflow; those are not kept in folders."
NOTHING_TO_CHANGE = "Pass a new name, description or parent_folder_id."


class _Args(BaseModel):
    model_config = ConfigDict(extra="ignore")

    @field_validator("name", mode="before", check_fields=False)
    @classmethod
    def trim_name(cls, value: Any) -> Any:
        """Heym's routes keep spaces around a name, which then look like another folder."""
        return value.strip() if isinstance(value, str) else value


class ListFoldersArgs(_Args):
    pass


class CreateFolderArgs(_Args):
    name: str = Field(min_length=1, max_length=NAME_MAX_LENGTH)
    parent_folder_id: uuid.UUID | None = Field(
        default=None, description="The folder to create it in. Omit it for the top level."
    )
    description: str | None = Field(default=None, max_length=DESCRIPTION_MAX_LENGTH)


class UpdateFolderArgs(_Args):
    folder_id: uuid.UUID
    name: str | None = Field(default=None, min_length=1, max_length=NAME_MAX_LENGTH)
    description: str | None = Field(
        default=None, max_length=DESCRIPTION_MAX_LENGTH, description="null clears it."
    )
    parent_folder_id: uuid.UUID | None = Field(
        default=None,
        description="Only to move the folder: the folder it goes in, or null for the top level.",
    )


class MoveWorkflowsArgs(_Args):
    workflow_ids: list[uuid.UUID] = Field(
        min_length=1,
        max_length=MAX_MOVED_WORKFLOWS,
        description="Workflow ids from list_workflows or list_workflow_folders.",
    )
    folder_id: uuid.UUID | None = Field(
        description="The folder they go in, or null to take them out of their folders."
    )


def _folder_ref(tree: FolderTree, folder_id: uuid.UUID) -> dict[str, Any]:
    row = tree.folders[folder_id]
    return {
        "id": str(row.id),
        "name": row.name,
        "path": tree.path(row.id),
        "parent_id": str(row.parent_id) if row.parent_id else None,
        "description": row.description,
    }


def _name_taken(tree: FolderTree, existing: FolderRow) -> dict[str, Any]:
    return {
        "error": f'A folder named "{existing.name}" is already there. Use that folder.',
        "existing_folder": _folder_ref(tree, existing.id),
    }


async def _list_folders(db: AsyncSession, user: User, _args: ListFoldersArgs) -> dict[str, Any]:
    tree = await load_folder_tree(db, user.id)
    folders = []
    for folder_id in sorted(tree.folders, key=lambda key: tree.path(key).casefold()):
        filed = tree.filed_in(folder_id)
        folders.append(
            {
                **_folder_ref(tree, folder_id),
                "workflow_count": len(filed),
                "workflows": [
                    {"id": str(item.id), "name": item.name}
                    | ({"shared_with_user": True} if item.shared else {})
                    for item in filed[:MAX_LISTED_WORKFLOWS]
                ],
            }
        )
    return {"count": len(folders), "folders": folders}


async def _create_folder(db: AsyncSession, user: User, args: CreateFolderArgs) -> dict[str, Any]:
    tree = await load_folder_tree(db, user.id)
    if args.parent_folder_id is not None and args.parent_folder_id not in tree.folders:
        return {"error": FOLDER_NOT_FOUND}
    existing = tree.sibling_named(args.name, args.parent_folder_id)
    if existing is not None:
        return _name_taken(tree, existing)
    folder = await create_folder(
        FolderCreate(name=args.name, description=args.description, parent_id=args.parent_folder_id),
        db=db,
        current_user=user,
    )
    return {
        "created": True,
        "folder": _folder_ref(await load_folder_tree(db, user.id), folder.id),
    }


async def _update_folder(db: AsyncSession, user: User, args: UpdateFolderArgs) -> dict[str, Any]:
    tree = await load_folder_tree(db, user.id)
    row = tree.folders.get(args.folder_id)
    if row is None:
        return {"error": FOLDER_NOT_FOUND}
    changes: dict[str, Any] = {}
    if args.name is not None:
        changes["name"] = args.name
    if "description" in args.model_fields_set:
        changes["description"] = args.description
    if "parent_folder_id" in args.model_fields_set:
        changes["parent_id"] = args.parent_folder_id
    if not changes:
        return {"error": NOTHING_TO_CHANGE}
    parent_id = changes.get("parent_id", row.parent_id)
    if parent_id is not None and parent_id not in tree.folders:
        return {"error": FOLDER_NOT_FOUND}
    if "name" in changes or "parent_id" in changes:
        existing = tree.sibling_named(changes.get("name", row.name), parent_id, other_than=row.id)
        if existing is not None:
            return _name_taken(tree, existing)
    await update_folder(row.id, FolderUpdate(**changes), db=db, current_user=user)
    return {"updated": True, "folder": _folder_ref(await load_folder_tree(db, user.id), row.id)}


async def _move_workflows(db: AsyncSession, user: User, args: MoveWorkflowsArgs) -> dict[str, Any]:
    tree = await load_folder_tree(db, user.id)
    if args.folder_id is not None and args.folder_id not in tree.folders:
        return {"error": FOLDER_NOT_FOUND}
    ids = list(dict.fromkeys(args.workflow_ids))
    found = {
        row.id: row
        for row in await db.execute(
            select(Workflow.id, Workflow.name, Workflow.kind).where(
                Workflow.id.in_(ids), workflow_access_clause(user.id, is_admin=False)
            )
        )
    }
    moved: list[dict[str, str]] = []
    refused: list[dict[str, str]] = []
    for workflow_id in ids:
        row = found.get(workflow_id)
        if row is None:
            refused.append({"id": str(workflow_id), "reason": WORKFLOW_NOT_FOUND})
            continue
        entry = {"id": str(workflow_id), "name": row.name}
        if row.kind == "dashboard_widget":
            refused.append({**entry, "reason": WIDGET_WORKFLOW})
            continue
        try:
            if args.folder_id is None:
                await remove_workflow_from_folder(workflow_id, db=db, current_user=user)
            else:
                await move_workflow_to_folder(args.folder_id, workflow_id, db=db, current_user=user)
        except HTTPException as exc:
            refused.append({**entry, "reason": str(exc.detail)})
            continue
        moved.append(entry)
    result: dict[str, Any] = {
        "moved": moved,
        "refused": refused,
        "folder": _folder_ref(tree, args.folder_id) if args.folder_id else None,
    }
    if not moved:
        result["error"] = f"No workflow was moved: {refused[0]['reason']}"
    return result


_Handler = Callable[[AsyncSession, User, Any], Awaitable[dict[str, Any]]]

_TOOLS: dict[str, tuple[type[_Args], str, str, _Handler]] = {
    LIST_WORKFLOW_FOLDERS_TOOL: (
        ListFoldersArgs,
        "List the user's workflow folders with their id, path, description and the workflows in "
        "each. These are the folders of Heym's Workflows tab, which Heym Work shows on Home. "
        "Drive folders in Heym Work are something else. Workflows in no folder are not listed.",
        "Reading workflow folders...",
        _list_folders,
    ),
    CREATE_WORKFLOW_FOLDER_TOOL: (
        CreateFolderArgs,
        "Create a workflow folder, at the top level or inside another folder. When a folder with "
        "this name is already there, nothing is created and the result names it: use that one.",
        "Creating folder...",
        _create_folder,
    ),
    UPDATE_WORKFLOW_FOLDER_TOOL: (
        UpdateFolderArgs,
        "Rename a workflow folder, change its description, or move it into another folder. Pass "
        "only what changes. The workflows inside stay in it.",
        "Updating folder...",
        _update_folder,
    ),
    MOVE_WORKFLOWS_TOOL: (
        MoveWorkflowsArgs,
        "Put workflows in a folder, or take them out of their folders with folder_id null. A "
        "workflow is in one folder at a time. Filing a workflow that is shared with the user "
        "changes only this user's own folders. The workflows themselves do not change.",
        "Moving workflows...",
        _move_workflows,
    ),
}

FOLDER_TOOL_NAMES = frozenset(_TOOLS)

FOLDER_TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            # Function tools take ids as plain strings.
            "parameters": _strip_formats(model.model_json_schema()),
        },
    }
    for name, (model, description, _label, _handler) in _TOOLS.items()
]


def folder_tool_label(name: str) -> str:
    """The progress label the chat shows while a folder tool runs."""
    return _TOOLS[name][2]


async def call_folder_tool(
    db: AsyncSession, user: User, name: str, arguments: dict[str, Any] | None
) -> dict[str, Any]:
    """Validate a folder action and run it through the folder routes."""
    model, _description, _label, handler = _TOOLS[name]
    try:
        return await handler(db, user, model.model_validate(arguments or {}))
    except ValidationError as exc:
        return {"error": _validation_message(exc)}
    except HTTPException as exc:
        return {"error": str(exc.detail)}


def summarize_folder_tool(name: str, data: object) -> str:
    """A short line for the chat step of a folder tool."""
    if not isinstance(data, dict):
        return str(data)[:200]
    if data.get("error"):
        return f"Error: {str(data['error'])[:150]}"
    if name == LIST_WORKFLOW_FOLDERS_TOOL:
        return f"{int(data.get('count') or 0)} folder(s) listed"
    folder = data.get("folder") or {}
    if name == MOVE_WORKFLOWS_TOOL:
        place = f"to {folder['path']!r}" if folder else "out of their folders"
        refused = len(data.get("refused") or [])
        line = f"Moved {len(data.get('moved') or [])} workflow(s) {place}"
        return f"{line} · {refused} not moved" if refused else line
    verb = "Created" if name == CREATE_WORKFLOW_FOLDER_TOOL else "Updated"
    return f"{verb} folder {folder.get('path')!r}"


async def delete_emptied_folder(
    db: AsyncSession, user: User, folder_id: uuid.UUID, expected: Sequence[uuid.UUID]
) -> bool:
    """Delete a folder whose own workflows are gone; False when something new is in it.

    `expected` are the folders the caller looked into. The route deletes whatever is inside, so
    the rows are locked first: a workflow or folder filed in one of them has to wait, and what
    arrived before the lock shows in the second look.
    """
    locked = await db.execute(
        select(Folder).where(Folder.id.in_(expected)).order_by(Folder.id).with_for_update()
    )
    for folder in locked.scalars().all():
        # Lists loaded earlier in this turn may still name a workflow that was moved out.
        db.expire(folder, ["children", "workflows"])
    tree = await load_folder_tree(db, user.id)
    unchanged = folder_id in tree.folders and set(tree.inside(folder_id)) == set(expected)
    if not unchanged or any(not item.shared for item in tree.workflows_in(folder_id)):
        # Nothing changed; a commit frees the rows, and a rollback would expire the user.
        await db.commit()
        return False
    await delete_folder(folder_id, db=db, current_user=user)
    return True
