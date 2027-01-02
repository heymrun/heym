"""Edit History: who saved each version of a workflow, and the comments users write on them."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.api.workflows import get_workflow_for_user, require_workflow_write
from app.db.models import User, Workflow
from app.db.session import get_db
from app.models.schemas import (
    WorkflowEditCommentUpdate,
    WorkflowEditHistoryResponse,
    WorkflowEditPerson,
    WorkflowEditResponse,
)
from app.services.audit_log import audit
from app.services.workflow_edits import EditEntry, list_edits, set_edit_comment

router = APIRouter()


def _person(user_id: uuid.UUID | None, name: str | None) -> WorkflowEditPerson | None:
    return WorkflowEditPerson(id=user_id, name=name) if user_id and name else None


def _edit_response(entry: EditEntry) -> WorkflowEditResponse:
    return WorkflowEditResponse(
        version_number=entry.version_number,
        version_id=entry.version_id,
        is_current=entry.is_current,
        edited_by=_person(entry.edited_by_id, entry.edited_by_name),
        edited_at=entry.edited_at,
        comment=entry.comment,
        comment_by=_person(entry.comment_by_id, entry.comment_by_name),
        comment_at=entry.comment_at,
    )


async def _load_workflow(db: AsyncSession, workflow_id: uuid.UUID, user: User) -> Workflow:
    workflow = await get_workflow_for_user(db, workflow_id, user.id)
    if workflow is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow not found")
    return workflow


@router.get("/{workflow_id}/edits", response_model=WorkflowEditHistoryResponse)
async def list_workflow_edits(
    workflow_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> WorkflowEditHistoryResponse:
    """List the versions of a workflow, newest first, for anyone who can open it."""
    workflow = await _load_workflow(db, workflow_id, current_user)
    history = await list_edits(db, workflow, limit=limit, offset=offset)
    return WorkflowEditHistoryResponse(
        total_edits=history.total_edits,
        current_version=history.current_version,
        has_unrecorded_edits=history.has_unrecorded_edits,
        has_more=history.has_more,
        items=[_edit_response(entry) for entry in history.entries],
    )


@router.put("/{workflow_id}/edits/{version_number}/comment", response_model=WorkflowEditResponse)
async def save_workflow_edit_comment(
    workflow_id: uuid.UUID,
    version_number: Annotated[int, Path(ge=1, le=2_147_483_647)],
    body: WorkflowEditCommentUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> WorkflowEditResponse:
    """Write, change or remove the comment on one version. Needs write access."""
    workflow = await _load_workflow(db, workflow_id, current_user)
    await require_workflow_write(db, workflow, current_user.id)
    entry = await set_edit_comment(db, workflow, version_number, body.comment, current_user.id)
    if entry is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Version not found")
    await db.commit()
    audit(
        action="workflow.edit_comment",
        actor=current_user,
        target_type="workflow",
        target_id=workflow.id,
        target_name=workflow.name,
        version_number=version_number,
        removed=entry.comment is None,
    )
    return _edit_response(entry)
