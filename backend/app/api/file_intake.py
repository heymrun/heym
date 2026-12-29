"""Public, capability-token upload endpoint that triggers a workflow run.

A workflow whose entry node is ``fileUploadTrigger`` mints a single-use upload
slot (see :mod:`app.services.file_intake_service`). The agent uploads a file via
multipart to ``/api/file-intake/u/{token}``; this endpoint validates the slot,
stores the file, runs the workflow synchronously, and returns its output.
"""

import asyncio
import logging
import mimetypes
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_client_ip, get_current_user
from app.db.models import ExecutionHistory, FileUploadSlot, User, Workflow
from app.db.session import async_session_maker, get_db
from app.services import file_intake_service, file_storage
from app.services.acting_user import actor_inputs
from app.services.execution_cancellation import clear_execution, register_execution
from app.services.hitl_service import build_public_base_url
from app.services.pending_execution import needs_local_pending_persist, persist_pending_execution
from app.services.result_stream import stream_result
from app.services.secret_tokens import hash_secret
from app.services.upload_limits import read_upload_file_limited
from app.services.workflow_access import user_has_workflow_access
from app.services.workflow_executor import ExecutionResult, WorkflowCancelledError, execute_workflow

router = APIRouter(prefix="/file-intake", tags=["file-intake"])
logger = logging.getLogger(__name__)


@router.get("/slots/{slot_id}")
async def get_slot_status(
    slot_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Poll a mint slot so the canvas can advance once the file is uploaded."""
    slot = await db.get(FileUploadSlot, slot_id)
    if slot is None:
        raise HTTPException(status_code=404, detail="Upload slot not found")

    workflow = await db.get(Workflow, slot.workflow_id)
    # The owner, or the collaborator whose canvas run minted the slot while they can still
    # open the workflow; anyone else gets the same 404 as an unknown slot.
    allowed = workflow is not None and (
        workflow.owner_id == current_user.id
        or (
            slot.created_by_user_id == current_user.id
            and await user_has_workflow_access(db, workflow, current_user.id)
        )
    )
    if not allowed:
        raise HTTPException(status_code=404, detail="Upload slot not found")

    now = datetime.now(timezone.utc)
    expires = slot.expires_at
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)

    status_str = slot.status
    if status_str == "pending" and now > expires:
        status_str = "expired"

    consumed_at_iso = None
    if slot.consumed_at:
        consumed_at = slot.consumed_at
        if consumed_at.tzinfo is None:
            consumed_at = consumed_at.replace(tzinfo=timezone.utc)
        consumed_at_iso = consumed_at.isoformat()

    result: dict = {
        "status": status_str,
        "run_id": slot.run_id,
        "run": None,
        "expires_at": expires.isoformat(),
        "consumed_at": consumed_at_iso,
    }
    if slot.status == "consumed" and slot.run_id:
        try:
            history = await db.get(ExecutionHistory, uuid.UUID(slot.run_id))
        except (ValueError, TypeError):
            history = None
        if history is not None:
            result["run"] = {
                "status": history.status,
                "outputs": history.outputs,
                "node_results": history.node_results,
                "execution_time_ms": history.execution_time_ms,
                "execution_history_id": str(history.id),
            }
    return result


@router.post("/u/{token}", response_model=None)
async def upload_to_slot(
    token: str,
    request: Request,
    file: UploadFile,
    db: AsyncSession = Depends(get_db),
) -> dict | StreamingResponse:
    """Consume an upload slot and run, optionally streaming a heartbeat and final result."""
    ip = get_client_ip(request)
    ua = request.headers.get("user-agent")
    token_hash = hash_secret(token)

    slot = (
        await db.execute(select(FileUploadSlot).where(FileUploadSlot.token_hash == token_hash))
    ).scalar_one_or_none()

    if slot is None:
        await file_intake_service.write_audit(
            db, event="rejected_unknown_token", client_ip=ip, user_agent=ua
        )
        await db.commit()
        raise HTTPException(status_code=404, detail="Invalid or unknown upload link")

    async def reject(
        event: str,
        code: int,
        detail: str,
        *,
        fname: str | None = None,
        fsize: int | None = None,
        fmime: str | None = None,
    ) -> None:
        await file_intake_service.write_audit(
            db,
            event=event,
            slot_id=slot.id,
            workflow_id=slot.workflow_id,
            client_ip=ip,
            user_agent=ua,
            file_name=fname,
            file_size=fsize,
            mime=fmime,
        )
        await db.commit()
        raise HTTPException(status_code=code, detail=detail)

    if slot.status != "pending":
        await reject("rejected_consumed", status.HTTP_409_CONFLICT, "Upload link already used")

    now = datetime.now(timezone.utc)
    expires = slot.expires_at
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if now > expires:
        await reject("rejected_expired", status.HTTP_410_GONE, "Upload link expired")

    # Cap the read at the smaller of the slot limit and the platform-wide limit so
    # file_storage.store_file (which enforces settings.file_max_size_mb) never 500s.
    from app.services.upload_limits import configured_upload_limit_bytes

    effective_max = min(slot.max_size_bytes, configured_upload_limit_bytes())
    try:
        file_bytes = await read_upload_file_limited(file, max_bytes=effective_max)
    except HTTPException as exc:
        if exc.status_code == status.HTTP_413_CONTENT_TOO_LARGE:
            await reject(
                "rejected_oversize",
                status.HTTP_413_CONTENT_TOO_LARGE,
                f"File exceeds {effective_max // (1024 * 1024)} MB limit",
                fname=file.filename,
                fmime=file.content_type,
            )
        raise

    mime = file.content_type or "application/octet-stream"
    allowed = file_intake_service.is_mime_allowed(slot.allowed_mime, mime, file.filename or "")
    if mime == "application/octet-stream":
        # curl and many other clients send a type they cannot name as octet-stream
        # (curl names only images, text, HTML, PDF and XML), so judge it by its extension
        # as well. A compressed file (`report.csv.gz`) is not what its inner extension says.
        guessed, encoding = mimetypes.guess_type(file.filename or "")
        if guessed and encoding is None:
            allowed = allowed or file_intake_service.is_mime_allowed(
                slot.allowed_mime, guessed, file.filename or ""
            )
            mime = guessed
    if not allowed:
        await reject(
            "rejected_mime",
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            "File type not allowed",
            fname=file.filename,
            fsize=len(file_bytes),
            fmime=mime,
        )

    # Single-use: only the winner of the atomic flip proceeds.
    if not await file_intake_service.consume_slot(db, slot.id):
        await reject("rejected_consumed", status.HTTP_409_CONFLICT, "Upload link already used")

    workflow = (
        await db.execute(select(Workflow).where(Workflow.id == slot.workflow_id))
    ).scalar_one_or_none()
    if workflow is None:
        raise HTTPException(status_code=404, detail="Workflow not found")

    stored = await file_storage.store_file(
        db,
        owner_id=workflow.owner_id,
        file_bytes=file_bytes,
        filename=file.filename or "upload.bin",
        mime_type=mime,
        workflow_id=workflow.id,
        source_node_id=slot.trigger_node_id,
        source_node_label=slot.trigger_node_label,
    )
    # Link the file before execution: a cleanup node may delete it during the run, and
    # ON DELETE SET NULL then clears this reference. Reassigning it after the run would
    # violate the foreign key and roll back the execution history.
    slot.uploaded_file_id = stored.id
    # The run reads the file on its own connection (a thread), so commit both rows first.
    await db.commit()

    base = build_public_base_url(request)
    file_payload = {
        "id": str(stored.id),
        "name": stored.filename,
        "mime": stored.mime_type,
        "size": stored.size_bytes,
        "download_url": f"{base}/api/files/{stored.id}",
    }

    nodes = file_intake_service.with_trigger_inputs(
        workflow.nodes,
        slot.trigger_node_id,
        {"file": file_payload, "uploaded_at": now.isoformat()},
    )

    # Lazy imports to avoid import cycles with the workflows/mcp API modules.
    from app.api.mcp import get_credentials_context_for_user
    from app.api.workflows import collect_referenced_workflows
    from app.services.global_variables_service import get_global_variables_context

    credentials_context = await get_credentials_context_for_user(db, workflow.owner_id)
    global_variables_context = await get_global_variables_context(db, workflow.owner_id)
    workflow_cache = await collect_referenced_workflows(db, nodes, actor_user_id=workflow.owner_id)

    # Only a dashboard link is minted for the person who drops the file.
    dropped_by = (
        actor_inputs(await db.get(User, slot.created_by_user_id))
        if slot.mint_source == "dashboard"
        else {}
    )

    if "text/event-stream" in request.headers.get("accept", ""):
        await db.commit()
    execution_id = uuid.uuid4()
    run_inputs = {
        "headers": {},
        "query": {},
        "body": dict(slot.initial_inputs or {}),
        **dropped_by,
    }

    async def complete_upload(db: AsyncSession, slot: FileUploadSlot) -> dict:
        cancel_event = register_execution(
            workflow_id=workflow.id,
            execution_id=execution_id,
            inputs=run_inputs,
            trigger_source=file_intake_service.upload_trigger_source(slot.mint_source),
            actor_user_id=workflow.owner_id,
            recoverable=False,
        )
        try:
            try:
                execution_result = await asyncio.to_thread(
                    execute_workflow,
                    workflow_id=workflow.id,
                    nodes=nodes,
                    edges=workflow.edges,
                    inputs=run_inputs,
                    workflow_cache=workflow_cache,
                    test_run=False,
                    credentials_context=credentials_context,
                    global_variables_context=global_variables_context,
                    trace_user_id=workflow.owner_id,
                    actor_user_id=workflow.owner_id,
                    cancel_event=cancel_event,
                    execution_id=str(execution_id),
                    timeout_seconds=getattr(workflow, "workflow_timeout_seconds", None),
                )
            except WorkflowCancelledError as exc:
                execution_result = ExecutionResult(
                    workflow_id=workflow.id,
                    status="cancelled",
                    outputs={"error": str(exc)},
                    execution_time_ms=0.0,
                )
            except Exception:
                logger.exception("Upload-triggered workflow execution failed for slot %s", slot.id)
                execution_result = ExecutionResult(
                    workflow_id=workflow.id,
                    status="error",
                    outputs={"error": "Workflow execution failed"},
                    execution_time_ms=0.0,
                )

            history_inputs = {
                "file": file_payload,
                **({"body": slot.initial_inputs} if slot.initial_inputs else {}),
                **dropped_by,
            }
            trigger_source = file_intake_service.upload_trigger_source(slot.mint_source)
            if needs_local_pending_persist(execution_result):
                # A run paused for review goes through the same fork as every other
                # trigger, which mints the review request a reviewer answers.
                history, _ = await persist_pending_execution(
                    db=db,
                    workflow=workflow,
                    enriched_inputs=history_inputs,
                    execution_result=execution_result,
                    trigger_source=trigger_source,
                    credentials_owner_id=workflow.owner_id,
                    trace_user_id=workflow.owner_id,
                    public_base_url=base,
                    history_entry_id=execution_id,
                )
            else:
                history = ExecutionHistory(
                    id=execution_id,
                    workflow_id=workflow.id,
                    inputs=history_inputs,
                    outputs=execution_result.outputs,
                    node_results=execution_result.node_results,
                    status=execution_result.status,
                    execution_time_ms=execution_result.execution_time_ms,
                    trigger_source=trigger_source,
                )
                db.add(history)
            await db.flush()

            slot.run_id = str(history.id)
            await file_intake_service.write_audit(
                db,
                event="upload_accepted",
                slot_id=slot.id,
                workflow_id=workflow.id,
                client_ip=ip,
                user_agent=ua,
                file_name=stored.filename,
                file_size=stored.size_bytes,
                mime=mime,
            )
            if execution_result.status not in ("success", "completed", "pending"):
                await file_intake_service.write_audit(
                    db,
                    event="run_failed",
                    slot_id=slot.id,
                    workflow_id=workflow.id,
                    client_ip=ip,
                )
            await db.commit()

            return {
                "run_id": str(history.id),
                "status": execution_result.status,
                "file": file_payload,
                "output": execution_result.outputs,
            }
        finally:
            clear_execution(execution_id, handle=getattr(cancel_event, "_execution_handle", None))

    if "text/event-stream" in request.headers.get("accept", ""):
        slot_id = slot.id

        async def detached_run() -> dict:
            async with async_session_maker() as run_db:
                run_slot = await run_db.get(FileUploadSlot, slot_id)
                if run_slot is None:
                    raise HTTPException(status_code=404, detail="Upload slot not found")
                await run_db.commit()
                return await complete_upload(run_db, run_slot)

        return stream_result(detached_run())
    return await complete_upload(db, slot)
