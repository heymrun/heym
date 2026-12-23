"""Telegram Bot API webhook endpoint."""

import hmac
import logging
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.analytics import upsert_workflow_analytics_snapshot
from app.api.workflows import (
    _persist_global_variables_from_execution,
    collect_referenced_workflows,
    get_credentials_context,
)
from app.db.models import Credential, CredentialType, ExecutionHistory, Workflow
from app.db.session import async_session_maker
from app.services.background_tasks import spawn_background_task
from app.services.cluster.dispatch import dispatch_workflow, log_offloaded_run
from app.services.encryption import decrypt_config
from app.services.global_variables_service import get_global_variables_context
from app.services.hitl_service import build_default_public_base_url
from app.services.pending_execution import (
    needs_local_pending_persist,
    persist_pending_execution,
)
from app.services.trigger_webhook_lookup import RequestVerifier, find_trigger_workflow

logger = logging.getLogger("telegram_webhook")

router = APIRouter()

_SENSITIVE_HEADERS: frozenset[str] = frozenset(
    {
        "authorization",
        "cookie",
        "set-cookie",
        "x-telegram-bot-api-secret-token",
        "x-execution-token",
        "proxy-authorization",
        "x-api-key",
        "x-auth-token",
        "x-session-token",
    }
)


def _extract_primary_message(update: dict[str, Any]) -> dict[str, Any]:
    """Return the most useful message-like payload from a Telegram update."""
    for key in ("message", "edited_message", "channel_post", "edited_channel_post"):
        payload = update.get(key)
        if isinstance(payload, dict):
            return payload

    callback_query = update.get("callback_query")
    if isinstance(callback_query, dict):
        callback_message = callback_query.get("message")
        if isinstance(callback_message, dict):
            return callback_message

    return {}


def _sanitize_headers(headers: Any) -> dict[str, str]:
    """Strip sensitive transport headers before exposing them to downstream nodes."""
    safe_headers: dict[str, str] = {}
    for key, value in headers.items():
        normalized = key.lower()
        if normalized in _SENSITIVE_HEADERS:
            continue
        safe_headers[normalized] = value
    return safe_headers


async def _find_workflow_by_node_id(
    db: AsyncSession,
    node_id: str,
    verifies: RequestVerifier,
) -> Workflow | None:
    """The workflow whose Telegram Trigger has this node id (see find_trigger_workflow)."""
    return await find_trigger_workflow(db, node_id, "telegramTrigger", verifies)


async def _get_telegram_config(db: AsyncSession, credential_id: str) -> dict[str, Any] | None:
    """Return decrypted config from a telegram credential."""
    try:
        cred_uuid = uuid.UUID(credential_id)
    except (ValueError, AttributeError):
        return None

    result = await db.execute(
        select(Credential).where(
            Credential.id == cred_uuid,
            Credential.type == CredentialType.telegram,
        )
    )
    credential = result.scalar_one_or_none()
    if not credential:
        return None

    return decrypt_config(credential.encrypted_config)


async def _execute_workflow_background(
    workflow: Workflow,
    node_id: str,
    update_body: dict[str, Any],
    safe_headers: dict[str, str],
) -> None:
    """Run workflow execution after returning 200 to Telegram."""
    logger.info("Executing workflow %s via Telegram trigger node %s", workflow.id, node_id)

    try:
        inputs: dict[str, Any] = {
            "triggered_by": "telegram",
            "trigger_node_id": node_id,
            "triggered_at": datetime.now(timezone.utc).isoformat(),
            "update": update_body,
            "message": _extract_primary_message(update_body),
            "callback_query": update_body.get("callback_query", {}),
            "headers": safe_headers,
        }

        async with async_session_maker() as db:
            workflow_result = await db.execute(select(Workflow).where(Workflow.id == workflow.id))
            fresh_workflow = workflow_result.scalar_one_or_none()
            if not fresh_workflow:
                logger.error("Workflow %s not found for Telegram execution", workflow.id)
                return

            workflow_cache = await collect_referenced_workflows(
                db, fresh_workflow.nodes, actor_user_id=fresh_workflow.owner_id
            )
            credentials_context = await get_credentials_context(db, fresh_workflow.owner_id)
            global_variables_context = await get_global_variables_context(
                db, fresh_workflow.owner_id
            )

            from app.services.execution_cancellation import clear_execution, register_execution

            execution_id = uuid.uuid4()
            cancel_event = register_execution(
                workflow_id=fresh_workflow.id,
                execution_id=execution_id,
                inputs=inputs,
                trigger_source="telegram",
                actor_user_id=fresh_workflow.owner_id,
            )
            try:
                result = await dispatch_workflow(
                    workflow_id=fresh_workflow.id,
                    nodes=fresh_workflow.nodes,
                    edges=fresh_workflow.edges,
                    inputs=inputs,
                    workflow_cache=workflow_cache,
                    trigger_source="telegram",
                    credentials_owner_id=fresh_workflow.owner_id,
                    execution_id=execution_id,
                    credentials_context=credentials_context,
                    global_variables_context=global_variables_context,
                    trace_user_id=fresh_workflow.owner_id,
                    actor_user_id=fresh_workflow.owner_id,
                    cancel_event=cancel_event,
                    timeout_seconds=getattr(fresh_workflow, "workflow_timeout_seconds", None),
                    concurrency_limit=fresh_workflow.concurrency_limit,
                    run_in_thread=True,
                )
            finally:
                clear_execution(
                    execution_id, handle=getattr(cancel_event, "_execution_handle", None)
                )

            # An offloaded run's history is written where it ran, or by the
            # dispatcher itself when the queue retired it before it ran.
            if getattr(result, "history_written", False):
                log_offloaded_run(
                    logger, workflow_id=workflow.id, trigger="Telegram trigger", result=result
                )
                return

            if needs_local_pending_persist(result):
                history_entry, _ = await persist_pending_execution(
                    db=db,
                    workflow=fresh_workflow,
                    enriched_inputs=inputs,
                    execution_result=result,
                    trigger_source="telegram",
                    credentials_owner_id=fresh_workflow.owner_id,
                    trace_user_id=fresh_workflow.owner_id,
                    public_base_url=build_default_public_base_url(),
                    history_entry_id=execution_id,
                )
                await upsert_workflow_analytics_snapshot(
                    db,
                    workflow_id=fresh_workflow.id,
                    owner_id=fresh_workflow.owner_id,
                    workflow_name_snapshot=fresh_workflow.name,
                    status=result.status,
                    execution_time_ms=result.execution_time_ms,
                    started_at=getattr(history_entry, "started_at", None),
                )
                await db.commit()
                logger.info("Workflow %s paused for human review via Telegram", workflow.id)
                return

            history_entry = ExecutionHistory(
                id=execution_id,
                workflow_id=fresh_workflow.id,
                inputs=inputs,
                outputs=result.outputs,
                node_results=result.node_results,
                status=result.status,
                execution_time_ms=result.execution_time_ms,
                trigger_source="telegram",
            )
            db.add(history_entry)
            await upsert_workflow_analytics_snapshot(
                db,
                workflow_id=fresh_workflow.id,
                owner_id=fresh_workflow.owner_id,
                workflow_name_snapshot=fresh_workflow.name,
                status=result.status,
                execution_time_ms=result.execution_time_ms,
            )

            for sub_exec in result.sub_workflow_executions:
                sub_history = ExecutionHistory(
                    workflow_id=uuid.UUID(sub_exec.workflow_id),
                    inputs=sub_exec.inputs,
                    outputs=sub_exec.outputs,
                    node_results=sub_exec.node_results,
                    status=sub_exec.status,
                    execution_time_ms=sub_exec.execution_time_ms,
                    trigger_source=sub_exec.trigger_source,
                )
                db.add(sub_history)
                await upsert_workflow_analytics_snapshot(
                    db,
                    workflow_id=uuid.UUID(sub_exec.workflow_id),
                    owner_id=None,
                    workflow_name_snapshot=sub_exec.workflow_name or "Sub-workflow",
                    status=sub_exec.status,
                    execution_time_ms=sub_exec.execution_time_ms,
                )

            await _persist_global_variables_from_execution(
                db,
                fresh_workflow.owner_id,
                fresh_workflow.nodes,
                workflow_cache,
                result.node_results,
                result.sub_workflow_executions,
            )

            await db.commit()

            logger.info(
                "Workflow %s executed via Telegram trigger, status: %s",
                workflow.id,
                result.status,
            )

    except Exception:
        logger.exception(
            "Failed to execute workflow %s via Telegram trigger node %s",
            workflow.id,
            node_id,
        )


@router.post("/webhook/{node_id}")
async def telegram_webhook(node_id: str, request: Request) -> dict[str, Any]:
    """Receive Telegram webhook updates and dispatch matching workflows."""
    try:
        body: dict[str, Any] = await request.json()
    except Exception:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid JSON body")

    incoming_secret = request.headers.get("x-telegram-bot-api-secret-token", "")

    async def secret_matches(db: AsyncSession, credential_id: str) -> bool:
        config = await _get_telegram_config(db, credential_id) or {}
        secret = str(config.get("secret_token") or "").strip()
        return bool(secret and incoming_secret and hmac.compare_digest(secret, incoming_secret))

    async with async_session_maker() as db:
        workflow = await _find_workflow_by_node_id(db, node_id, secret_matches)

    if not workflow:
        logger.warning("No workflow found for Telegram trigger node_id=%s", node_id)
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No workflow found for this webhook URL",
        )

    trigger_node = next(
        (
            node
            for node in workflow.nodes
            if node.get("id") == node_id and node.get("type") == "telegramTrigger"
        ),
        None,
    )
    credential_id = None
    if trigger_node:
        credential_id = trigger_node.get("data", {}).get("credentialId") or None

    # SECURITY: Telegram webhook secret-token verification must fail closed.
    # See security advisory GHSA-pm6h-x3h5-j38h, finding H2. Previously, a missing
    # credential_id, missing config, or empty secret_token caused verification to
    # be skipped entirely, allowing anyone with the webhook URL to trigger the
    # workflow with the owner's credentials.
    #
    # Client-facing error is a single generic message so probing the webhook URL
    # does not reveal which nodes are misconfigured. The specific reason is logged
    # server-side only.
    if not credential_id:
        logger.warning(
            "Telegram webhook rejected: no credential_id on trigger node_id=%s",
            node_id,
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="invalid webhook credential configuration",
        )

    async with async_session_maker() as db:
        telegram_config = await _get_telegram_config(db, credential_id)

    if not telegram_config:
        logger.warning(
            "Telegram webhook rejected: credential_id=%s not found (node_id=%s)",
            credential_id,
            node_id,
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="invalid webhook credential configuration",
        )

    secret_token = str(telegram_config.get("secret_token") or "").strip()
    if not secret_token:
        logger.warning(
            "Telegram webhook rejected: credential_id=%s has no secret_token (node_id=%s)",
            credential_id,
            node_id,
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="invalid webhook credential configuration",
        )

    if not incoming_secret or not hmac.compare_digest(secret_token, incoming_secret):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid Telegram secret token",
        )

    safe_headers = _sanitize_headers(request.headers)
    spawn_background_task(_execute_workflow_background(workflow, node_id, body, safe_headers))
    return {"ok": True}
