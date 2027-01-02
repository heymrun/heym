"""Who saved each version of a workflow, when, and the comment a user wrote on it.

``workflow_edits`` row N is the save that produced version N. The graph of version N is a
``WorkflowVersion``, stored by the save that replaced it and deleted after a week, unless the
version carries a comment. The rows stay, so the number of edits only goes up.

Every save that stores a version records its edit here, Chat and MCP included. Comments come
from the Edit History dialog only: no tool writes one.
"""

import uuid
from dataclasses import dataclass, replace
from datetime import datetime

from sqlalchemy import delete, func, select, true
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.db.models import User, Workflow, WorkflowEdit, WorkflowVersion

MAX_COMMENT_LENGTH = 2000


@dataclass(frozen=True)
class EditEntry:
    """One version of a workflow: the save that produced it and its comment."""

    version_number: int
    # The stored graph, or None when it was deleted or the version is the current one.
    version_id: uuid.UUID | None
    is_current: bool
    edited_by_id: uuid.UUID | None
    edited_by_name: str | None
    edited_at: datetime | None
    comment: str | None
    comment_by_id: uuid.UUID | None
    comment_by_name: str | None
    comment_at: datetime | None


@dataclass(frozen=True)
class EditHistory:
    """A page of a workflow's versions, newest first, and the totals over all of them."""

    total_edits: int
    current_version: int
    # Fewer rows than edits, or an oldest row nobody is known for.
    has_unrecorded_edits: bool
    entries: list[EditEntry]
    has_more: bool


@dataclass(frozen=True)
class EditorTotal:
    """How often one person saved a workflow."""

    user_id: uuid.UUID
    name: str
    edits: int
    last_edited_at: datetime


async def _newest_numbers(db: AsyncSession, workflow_id: uuid.UUID) -> tuple[int, int]:
    """The newest stored version and the newest recorded edit, 0 for none."""
    version = await db.execute(
        select(func.max(WorkflowVersion.version_number)).where(
            WorkflowVersion.workflow_id == workflow_id
        )
    )
    edit = await db.execute(
        select(func.max(WorkflowEdit.version_number)).where(WorkflowEdit.workflow_id == workflow_id)
    )
    return version.scalar() or 0, edit.scalar() or 0


async def current_version_number(db: AsyncSession, workflow_id: uuid.UUID) -> int:
    """The number of the version on the canvas; the workflow's first version is 1."""
    newest_version, newest_edit = await _newest_numbers(db, workflow_id)
    return max(newest_version + 1, newest_edit)


def _creator_id(workflow: Workflow) -> uuid.UUID | None:
    """Who made version 1. A widget's workflow belongs to its dashboard's owner, whoever added it."""
    return workflow.owner_id if getattr(workflow, "kind", "workflow") == "workflow" else None


async def record_edit(db: AsyncSession, workflow: Workflow, actor_id: uuid.UUID) -> int:
    """Record ``actor_id``'s save of ``workflow``; returns the number of the version it replaced."""
    newest_version, newest_edit = await _newest_numbers(db, workflow.id)
    replaced = max(newest_version + 1, newest_edit)
    if not newest_version and not newest_edit:
        # The first edit: version 1 is what the workflow was created as.
        db.add(
            WorkflowEdit(
                workflow_id=workflow.id,
                version_number=1,
                edited_by_id=_creator_id(workflow),
                edited_at=workflow.created_at,
            )
        )
    db.add(
        WorkflowEdit(
            workflow_id=workflow.id,
            version_number=replaced + 1,
            edited_by_id=actor_id,
            edited_at=func.now(),
        )
    )
    return replaced


def _unsaved_entry(workflow: Workflow, current: int) -> EditEntry:
    """The current version of a workflow that nobody has edited yet."""
    created = current == 1
    return EditEntry(
        version_number=current,
        version_id=None,
        is_current=True,
        edited_by_id=_creator_id(workflow) if created else None,
        edited_by_name=None,
        edited_at=workflow.created_at if created else None,
        comment=None,
        comment_by_id=None,
        comment_by_name=None,
        comment_at=None,
    )


async def _entries(
    db: AsyncSession,
    workflow_id: uuid.UUID,
    current: int,
    *,
    limit: int | None = None,
    offset: int = 0,
    version_number: int | None = None,
) -> list[EditEntry]:
    editor = aliased(User)
    commenter = aliased(User)
    query = (
        select(WorkflowEdit, WorkflowVersion.id, editor.name, commenter.name)
        .outerjoin(
            WorkflowVersion,
            (WorkflowVersion.workflow_id == WorkflowEdit.workflow_id)
            & (WorkflowVersion.version_number == WorkflowEdit.version_number),
        )
        .outerjoin(editor, editor.id == WorkflowEdit.edited_by_id)
        .outerjoin(commenter, commenter.id == WorkflowEdit.comment_by_id)
        .where(
            WorkflowEdit.workflow_id == workflow_id,
            true() if version_number is None else WorkflowEdit.version_number == version_number,
        )
        .order_by(WorkflowEdit.version_number.desc())
        .offset(offset)
        # A comment written through an upsert must not read back from the identity map.
        .execution_options(populate_existing=True)
    )
    if limit is not None:
        query = query.limit(limit)
    return [
        EditEntry(
            version_number=edit.version_number,
            version_id=version_id,
            is_current=edit.version_number == current,
            edited_by_id=edit.edited_by_id,
            edited_by_name=editor_name,
            edited_at=edit.edited_at,
            comment=edit.comment,
            comment_by_id=edit.comment_by_id,
            comment_by_name=commenter_name,
            comment_at=edit.comment_at,
        )
        for edit, version_id, editor_name, commenter_name in (await db.execute(query)).all()
    ]


async def list_edits(
    db: AsyncSession, workflow: Workflow, *, limit: int, offset: int = 0
) -> EditHistory:
    """Return a page of ``workflow``'s versions, newest first, without their graphs."""
    current = await current_version_number(db, workflow.id)
    rows, known = (
        await db.execute(
            select(
                func.count(WorkflowEdit.id),
                func.count(WorkflowEdit.edited_at),
            ).where(WorkflowEdit.workflow_id == workflow.id)
        )
    ).one()
    if not rows:
        entry = _unsaved_entry(workflow, current)
        if entry.edited_by_id is not None:
            owner = await db.execute(select(User.name).where(User.id == entry.edited_by_id))
            entry = replace(entry, edited_by_name=owner.scalar())
        return EditHistory(
            total_edits=current - 1,
            current_version=current,
            has_unrecorded_edits=current > 1,
            entries=[] if offset or not limit else [entry],
            has_more=False,
        )
    return EditHistory(
        total_edits=current - 1,
        current_version=current,
        has_unrecorded_edits=known < current,
        entries=await _entries(db, workflow.id, current, limit=limit, offset=offset),
        has_more=offset + limit < rows,
    )


async def editor_totals(db: AsyncSession, workflow_id: uuid.UUID) -> list[EditorTotal]:
    """Return who edited the workflow how often, most recent first; creating it is no edit."""
    last_edited_at = func.max(WorkflowEdit.edited_at)
    result = await db.execute(
        select(User.id, User.name, func.count(WorkflowEdit.id), last_edited_at)
        .join(User, User.id == WorkflowEdit.edited_by_id)
        .where(WorkflowEdit.workflow_id == workflow_id, WorkflowEdit.version_number > 1)
        .group_by(User.id, User.name)
        .order_by(last_edited_at.desc())
    )
    return [EditorTotal(*row) for row in result.all()]


def clean_comment(comment: str | None) -> str | None:
    """Trim a comment and drop what Postgres cannot store; blank means no comment."""
    text = "".join(
        "\ufffd" if 0xD800 <= ord(char) <= 0xDFFF else char
        for char in (comment or "")
        if char != "\x00"
    ).strip()
    return text or None


async def set_edit_comment(
    db: AsyncSession,
    workflow: Workflow,
    version_number: int,
    comment: str | None,
    author_id: uuid.UUID,
) -> EditEntry | None:
    """Write, replace or remove the comment on a version; None when there is no such version.

    The caller checks write access and commits. The workflow itself stays untouched, so an
    open canvas can still be saved.
    """
    text = clean_comment(comment)
    current = await current_version_number(db, workflow.id)
    values = {
        "comment": text,
        "comment_by_id": author_id if text else None,
        "comment_at": func.now() if text else None,
    }
    exists = await db.execute(
        select(WorkflowEdit.id).where(
            WorkflowEdit.workflow_id == workflow.id,
            WorkflowEdit.version_number == version_number,
        )
    )
    if exists.scalar_one_or_none() is None and version_number != current:
        return None
    unsaved = _unsaved_entry(workflow, current)
    await db.execute(
        insert(WorkflowEdit)
        .values(
            id=uuid.uuid4(),
            workflow_id=workflow.id,
            version_number=version_number,
            edited_by_id=unsaved.edited_by_id,
            edited_at=unsaved.edited_at,
            **values,
        )
        .on_conflict_do_update(index_elements=["workflow_id", "version_number"], set_=values)
    )
    return (await _entries(db, workflow.id, current, version_number=version_number))[0]


async def clear_past_versions(db: AsyncSession, workflow_id: uuid.UUID) -> None:
    """Delete every past version with its comment. The current version keeps its number."""
    current = await current_version_number(db, workflow_id)
    await db.execute(delete(WorkflowVersion).where(WorkflowVersion.workflow_id == workflow_id))
    await db.execute(
        delete(WorkflowEdit).where(
            WorkflowEdit.workflow_id == workflow_id, WorkflowEdit.version_number < current
        )
    )


async def delete_expired_versions(db: AsyncSession, cutoff: datetime) -> int:
    """Delete graphs replaced before ``cutoff`` and return how many; commented versions stay."""
    commented = (
        select(WorkflowEdit.id)
        .where(
            WorkflowEdit.workflow_id == WorkflowVersion.workflow_id,
            WorkflowEdit.version_number == WorkflowVersion.version_number,
            WorkflowEdit.comment.is_not(None),
        )
        .exists()
    )
    result = await db.execute(
        delete(WorkflowVersion)
        .where(WorkflowVersion.created_at < cutoff, ~commented)
        .execution_options(synchronize_session=False)
    )
    return result.rowcount or 0
