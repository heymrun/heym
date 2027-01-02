import asyncio
import copy
import hmac
import json
import logging
import time
import uuid
from collections.abc import Coroutine, Iterable, Iterator
from concurrent.futures import CancelledError, ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Annotated, Any
from urllib.parse import parse_qs

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    Header,
    HTTPException,
    Query,
    Request,
    status,
)
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy import String, cast, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlalchemy.orm.attributes import flag_modified

from app.api.analytics import upsert_workflow_analytics_snapshot
from app.api.deps import (
    get_client_ip,
    get_current_user,
    get_current_user_optional,
    get_execution_caller,
)
from app.api.workflow_run_audit import RunActor, audit_workflow_run
from app.db.models import (
    ActiveWorkflowExecution,
    Credential,
    CredentialType,
    ExecutionHistory,
    RunHistory,
    Team,
    TeamMember,
    User,
    Workflow,
    WorkflowAnalysisNote,
    WorkflowAuthType,
    WorkflowExecutionToken,
    WorkflowShare,
    WorkflowTeamShare,
    WorkflowVersion,
)
from app.db.session import async_session_maker, get_db
from app.models.schemas import (
    ActiveExecutionItem,
    AnalysisNoteEditor,
    AnalysisNoteResponse,
    AnalysisNoteSaveRequest,
    ExecutionHistoryListResponse,
    ExecutionHistoryResponse,
    ExecutionHistoryWithWorkflowResponse,
    ExecutionTokenCreate,
    ExecutionTokenListItem,
    ExecutionTokenResponse,
    FileInputSchema,
    HighlightPayloadSchema,
    HistoryListResponse,
    InputFieldSchema,
    NodeResultSchema,
    OutputNodeSchema,
    PendingReviewSeedRequest,
    PendingReviewSeedResponse,
    RevertVersionRequest,
    RunHistoryEncryptionResponse,
    RunHistoryEncryptionUpdate,
    WorkflowCreate,
    WorkflowExecuteResponse,
    WorkflowExecutionStatusResponse,
    WorkflowListResponse,
    WorkflowListWithInputsResponse,
    WorkflowResponse,
    WorkflowShareRequest,
    WorkflowShareResponse,
    WorkflowTeamShareRequest,
    WorkflowTeamShareResponse,
    WorkflowUpdate,
    WorkflowVersionDiffResponse,
    WorkflowVersionResponse,
)
from app.services import file_intake_service, workflow_concurrency
from app.services.acting_user import actor_inputs
from app.services.active_execution_overview import collect_active_executions_for_user
from app.services.audit_log import OUTCOME_DENIED, OUTCOME_FAILURE, audit
from app.services.auth import create_workflow_execution_token, decode_token
from app.services.cache_rate_limit import rate_limiter, response_cache
from app.services.cluster.attribution import started_by_user_options
from app.services.cluster.dispatch import dispatch_workflow, resolve_placement
from app.services.cluster.run_history import html_terminal_summary, throw_error_http_status_code
from app.services.codex_followup_service import (
    is_codex_pending_execution,
    persist_pending_codex_followup_execution,
)
from app.services.collab.protocol import parse_collab_hash_header, parse_collab_session_header
from app.services.collab.saves import queue_collab_saved
from app.services.credential_access import get_accessible_credential
from app.services.credential_context import CredentialsContext, credential_context_value
from app.services.dashboard_widget_policy import dashboard_widget_blocked_nodes_error
from app.services.encryption import decrypt_config
from app.services.execution_cancellation import (
    cancel_execution as cancel_active_execution,
)
from app.services.execution_cancellation import (
    clear_execution as clear_active_execution,
)
from app.services.execution_cancellation import (
    complete_execution as complete_active_execution,
)
from app.services.execution_cancellation import (
    get_active_execution_events,
    get_active_execution_inputs,
    get_active_execution_stream_snapshot,
    get_completed_execution_result,
    register_execution,
    request_persisted_execution_cancel,
)
from app.services.global_variables_service import (
    get_global_variables_context,
    upsert_global_variable,
)
from app.services.heym_event_service import (
    EVENT_WORKFLOW_CREATED,
    EVENT_WORKFLOW_DELETED,
    publish_event,
    workflow_event_payload,
)
from app.services.highlight.highlight_builder import build_highlight_payload
from app.services.hitl_service import (
    build_public_base_url,
    persist_pending_hitl_execution,
    seed_pending_workflow_review,
)
from app.services.hitl_widget_service import ensure_saved_filter_allowed
from app.services.html_response import build_html_response, find_sole_html_terminal
from app.services.http_paths import encode_path_segment
from app.services.instance_admin import is_instance_admin
from app.services.json_text_search import json_text_ilike
from app.services.k8s_credentials.store import CredentialUnavailableError
from app.services.node_analytics_rollup import pending_on_first_write
from app.services.one_time_run_record import (
    ONE_TIME_RUN,
    TEMPORARY_WORKFLOW_KIND,
    one_time_node_results,
    one_time_run_name,
)
from app.services.pending_execution import needs_local_pending_persist
from app.services.pending_review_cancel import cancel_pending_review_execution
from app.services.queued_run_stream import queued_run_events
from app.services.run_history_encryption import (
    RunHistoryUnavailableError,
    ensure_user_key,
    is_sealed_queue_value,
    not_encrypted,
    open_active_inputs,
    open_active_node_results,
    open_run_payload,
    open_run_payload_or_placeholders,
    stored_run_payload,
    unseal_in_place,
)
from app.services.run_history_list import (
    apply_instance_filter,
    history_status_clause,
    run_history_rows,
)
from app.services.run_history_list import filters_to_workflow_runs as filters_to_workflow_runs
from app.services.run_history_meta import workflow_run_meta
from app.services.user_lookup import find_user_by_email
from app.services.widget_record_data import keep_stored_record_data
from app.services.workflow_access import (
    PERMISSION_WRITE,
    disable_alerts_without_access,
    get_workflow_permission,
    revoke_execution_tokens_without_access,
    user_can_write_workflow,
    user_has_workflow_access,
    workflow_access_clause,
)
from app.services.workflow_edits import clear_past_versions
from app.services.workflow_executor import (
    ExecutionResult,
    WorkflowCancelledError,
    WorkflowTimeoutError,
    _mask_node_result_row,
    _mask_sub_execution_dict,
    _serialize_sub_workflow_executions,
    _to_json_compatible,
    execute_workflow_streaming,
    mask_sensitive_output,
)
from app.services.workflow_inputs import start_input_fields
from app.services.workflow_last_trigger import (
    fetch_last_trigger_source,
    fetch_last_trigger_sources,
)
from app.services.workflow_lifecycle import (
    OWNER_DEACTIVATED_MARKER,
    close_expired_reviews,
    has_unfinished_workflow_executions,
    release_analytics_snapshots,
    set_automatic_triggers_paused,
)
from app.services.workflow_run_scope import scope_workflow_run
from app.services.workflow_save import (
    WorkflowSnapshot,
    add_workflow_version,
    announce_workflow_saved,
    sync_dashboard_widget,
)
from app.services.workflow_status import (
    compute_trigger_status,
    refine_manual_status,
)
from app.services.workflow_version import calculate_workflow_diff

_SENSITIVE_HEADERS: frozenset[str] = frozenset(
    {
        "authorization",
        "cookie",
        "set-cookie",
        "x-execution-token",
        "x-mcp-key",
        "proxy-authorization",
        "x-api-key",
        "x-auth-token",
        "x-csrf-token",
        "x-session-token",
    }
)
_INTERNAL_STREAM_TRIGGER_SOURCES: frozenset[str] = frozenset({"Canvas", "Quick Drawer", "RERUN"})
WORKFLOW_SSE_KEEPALIVE_SECONDS = 10.0
WORKFLOW_STREAM_QUEUE_POLL_SECONDS = 0.01
# Observe-stream polls at 0.25s; give a vanished execution 10s to surface its
# history entry before telling the canvas the run is gone for good.
WORKFLOW_OBSERVE_MISSING_TICK_LIMIT = 40


@contextmanager
def _non_blocking_thread_pool(max_workers: int) -> Iterator[ThreadPoolExecutor]:
    """Release a request-owned executor without blocking the async event loop."""
    pool = ThreadPoolExecutor(max_workers=max_workers)
    try:
        yield pool
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


_DETACHED_TASKS: set[asyncio.Task[None]] = set()


def _spawn_detached_task(coro: Coroutine[Any, Any, None]) -> None:
    """Run a coroutine outside the request that started it, holding a strong reference."""
    task = asyncio.create_task(coro)
    _DETACHED_TASKS.add(task)
    task.add_done_callback(_DETACHED_TASKS.discard)


def _coerce_bool(value: object, *, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _sanitize_headers(
    raw_headers: dict[str, str],
    extra_sensitive: Iterable[str] | None = None,
) -> dict[str, str]:
    """Return lowercased headers with sensitive entries removed.

    ``extra_sensitive`` carries request-scoped names, notably the workflow's own
    ``auth_header_key``, which is a shared secret the fixed denylist cannot know.
    Matching is case-insensitive, as HTTP header names are.
    """
    denied = set(_SENSITIVE_HEADERS)
    if extra_sensitive:
        denied.update(name.lower() for name in extra_sensitive if name)
    return {k.lower(): v for k, v in raw_headers.items() if k.lower() not in denied}


def _webhook_secret_names(workflow: Workflow) -> tuple[str, ...]:
    """Return the request-scoped secret header names configured on this workflow."""
    key = getattr(workflow, "auth_header_key", None)
    return (key,) if key else ()


def _sanitize_invalid_unicode(value: Any) -> Any:
    """Replace lone surrogate code points so workflow JSON always serializes as UTF-8."""
    if isinstance(value, str):
        return "".join("\ufffd" if 0xD800 <= ord(char) <= 0xDFFF else char for char in value)
    if isinstance(value, list):
        return [_sanitize_invalid_unicode(item) for item in value]
    if isinstance(value, dict):
        return {
            _sanitize_invalid_unicode(key): _sanitize_invalid_unicode(item)
            for key, item in value.items()
        }
    return value


def _build_workflow_response(workflow: Workflow, viewer_id: uuid.UUID) -> WorkflowResponse:
    """Return a workflow response with UTF-8-safe payloads and owner-only secrets."""
    response = WorkflowResponse.model_validate(workflow)
    response.nodes = _sanitize_invalid_unicode(response.nodes)
    response.edges = _sanitize_invalid_unicode(response.edges)
    response.sse_node_config = _sanitize_invalid_unicode(response.sse_node_config or {})
    response.auth_header_value_set = bool(workflow.auth_header_value)
    if workflow.owner_id != viewer_id:
        response.auth_header_value = None
    return response


def _build_workflow_version_response(
    version: WorkflowVersion,
    *,
    is_owner: bool,
) -> WorkflowVersionResponse:
    """Return a version response, masking the webhook secret for collaborators."""
    response = WorkflowVersionResponse.model_validate(version)
    response.auth_header_value_set = bool(version.auth_header_value)
    if not is_owner:
        response.auth_header_value = None
    return response


async def _persist_global_variables_from_execution(
    db: AsyncSession,
    owner_id: uuid.UUID,
    workflow_nodes: list[dict],
    workflow_cache: dict[str, dict],
    node_results: list[dict],
    sub_workflow_executions: list,
) -> None:
    """Extract isGlobal variable node outputs and upsert to global variables."""

    async def _upsert_from_results(nodes: list[dict], results: list[dict]) -> None:
        nodes_by_id = {n.get("id"): n for n in nodes if n.get("id")}
        for nr in results:
            if not isinstance(nr, dict) or nr.get("node_type") != "variable":
                continue
            node_id = nr.get("node_id")
            node = nodes_by_id.get(node_id) if node_id else None
            if not node or not node.get("data", {}).get("isGlobal"):
                continue
            output = nr.get("output") or {}
            name = output.get("name")
            value = output.get("value")
            value_type = output.get("type", "string")
            if name is not None:
                await upsert_global_variable(db, owner_id, name, value, value_type)

    await _upsert_from_results(workflow_nodes, node_results)

    for sub in sub_workflow_executions:
        sub_node_results = (
            sub.node_results if hasattr(sub, "node_results") else sub.get("node_results", [])
        )
        sub_wf_id = sub.workflow_id if hasattr(sub, "workflow_id") else sub.get("workflow_id", "")
        sub_wf = workflow_cache.get(str(sub_wf_id), {})
        sub_nodes = sub_wf.get("nodes", [])
        await _upsert_from_results(sub_nodes, sub_node_results)


def _persist_playwright_save_steps(
    workflow: Workflow,
    node_results: list[dict],
    db: AsyncSession,
) -> None:
    """Persist saveSteps from Playwright node outputs into workflow steps."""

    def _apply_saved_steps(steps: list[dict], save_steps: dict) -> bool:
        changed = False
        for idx_str, saved_steps in save_steps.items():
            try:
                idx = int(idx_str)
            except (ValueError, TypeError):
                continue
            if 0 <= idx < len(steps) and steps[idx].get("action") == "aiStep":
                steps[idx]["savedSteps"] = saved_steps
                changed = True
        return changed

    nodes = workflow.nodes if isinstance(workflow.nodes, list) else []
    if not nodes:
        return
    nodes_by_id = {n.get("id"): n for n in nodes if n.get("id")}
    modified = False
    for nr in node_results or []:
        if nr.get("node_type") != "playwright":
            continue
        output = nr.get("output") or {}
        save_steps = output.get("saveSteps")
        if not save_steps or not isinstance(save_steps, dict):
            continue
        node_id = nr.get("node_id")
        node = nodes_by_id.get(node_id)
        if not node:
            continue
        data = node.get("data") or {}
        steps = data.get("playwrightSteps") or []
        if not steps:
            continue
        if any(key in save_steps for key in ("main", "fallback")):
            main_save_steps = save_steps.get("main")
            if isinstance(main_save_steps, dict):
                modified = _apply_saved_steps(steps, main_save_steps) or modified

            fallback_steps = data.get("playwrightAuthFallbackSteps") or []
            fallback_save_steps = save_steps.get("fallback")
            if isinstance(fallback_save_steps, dict) and fallback_steps:
                modified = _apply_saved_steps(fallback_steps, fallback_save_steps) or modified
        else:
            modified = _apply_saved_steps(steps, save_steps) or modified
    if modified:
        flag_modified(workflow, "nodes")


async def persist_stream_execution_result(
    db: AsyncSession,
    *,
    workflow: Workflow,
    execution_id: uuid.UUID,
    enriched_inputs: dict,
    trigger_source: str,
    raw_body: Any,
    query_params: dict[str, str],
    workflow_cache: dict[str, dict],
    credentials_owner_id: uuid.UUID,
    final_result: dict,
    was_cancelled: bool,
    test_run: bool = False,
    started_by_user_id: uuid.UUID | None = None,
) -> bool:
    """Record a streamed run's terminal state. Returns False when there is nothing to write.

    Pending (HITL/Codex) runs are persisted while streaming because their history id has to
    reach the client, so they are skipped here.
    """
    if was_cancelled:
        parent_node_results = (
            final_result.get("node_results", []) if isinstance(final_result, dict) else []
        )
        parent_outputs = final_result.get("outputs", {}) if isinstance(final_result, dict) else {}
        parent_exec_time = (
            final_result.get("execution_time_ms", 0.0) if isinstance(final_result, dict) else 0.0
        )
        credentials_ctx: dict[str, str] | None = None
        if credentials_owner_id:
            try:
                credentials_ctx = await get_credentials_context(db, credentials_owner_id)
                if credentials_ctx:
                    parent_outputs = mask_sensitive_output(parent_outputs, credentials_ctx)
                    if isinstance(parent_node_results, list):
                        masked_parent_node_results = []
                        for row in parent_node_results:
                            if isinstance(row, dict):
                                rc = copy.deepcopy(row)
                                _mask_node_result_row(rc, credentials_ctx)
                                masked_parent_node_results.append(rc)
                            else:
                                masked_parent_node_results.append(row)
                        parent_node_results = masked_parent_node_results
            except Exception:
                pass
        db.add(
            ExecutionHistory(
                id=execution_id,
                workflow_id=workflow.id,
                inputs=enriched_inputs,
                outputs=parent_outputs,
                node_results=parent_node_results,
                status="cancelled",
                execution_time_ms=float(parent_exec_time),
                trigger_source=trigger_source,
                executed_by_user_id=started_by_user_id,
            )
        )
        await upsert_workflow_analytics_snapshot(
            db,
            workflow_id=workflow.id,
            owner_id=workflow.owner_id,
            workflow_name_snapshot=workflow.name,
            status="cancelled",
            execution_time_ms=float(parent_exec_time),
        )
        sub_workflow_executions = (
            final_result.get("sub_workflow_executions", [])
            if isinstance(final_result, dict)
            else []
        )
        for sub_exec in sub_workflow_executions:
            if credentials_ctx:
                sub_exec = _mask_sub_execution_dict(sub_exec, credentials_ctx)
            sub_id = uuid.UUID(str(sub_exec["workflow_id"]))
            db.add(
                ExecutionHistory(
                    workflow_id=sub_id,
                    inputs=sub_exec["inputs"],
                    outputs=sub_exec["outputs"],
                    node_results=sub_exec.get("node_results", []),
                    status=sub_exec["status"],
                    execution_time_ms=sub_exec["execution_time_ms"],
                    trigger_source=sub_exec.get("trigger_source", "SUB_WORKFLOW"),
                )
            )
            await upsert_workflow_analytics_snapshot(
                db,
                workflow_id=sub_id,
                owner_id=None,
                workflow_name_snapshot=sub_exec.get("workflow_name") or "Sub-workflow",
                status=sub_exec["status"],
                execution_time_ms=float(sub_exec["execution_time_ms"]),
            )
        return True

    if not final_result or final_result.get("status") == "pending":
        return False

    status_value = final_result.get("status", "error")
    node_results = final_result.get("node_results", [])
    sub_workflow_executions = final_result.get("sub_workflow_executions", [])

    if (
        not test_run
        and workflow.cache_ttl_seconds
        and workflow.cache_ttl_seconds > 0
        and status_value == "success"
    ):
        await response_cache.set(
            db,
            str(workflow.id),
            raw_body,
            query_params,
            {"outputs": final_result.get("outputs", {})},
            workflow.cache_ttl_seconds,
        )

    if status_value == "success":
        _persist_playwright_save_steps(workflow, node_results, db)

    await _persist_global_variables_from_execution(
        db,
        credentials_owner_id,
        workflow.nodes,
        workflow_cache,
        node_results,
        sub_workflow_executions,
    )
    db.add(
        ExecutionHistory(
            id=execution_id,
            workflow_id=workflow.id,
            inputs=enriched_inputs,
            outputs=final_result.get("outputs", {}),
            node_results=node_results,
            status=status_value,
            execution_time_ms=final_result.get("execution_time_ms", 0),
            trigger_source=trigger_source,
            executed_by_user_id=started_by_user_id,
        )
    )
    await upsert_workflow_analytics_snapshot(
        db,
        workflow_id=workflow.id,
        owner_id=workflow.owner_id,
        workflow_name_snapshot=workflow.name,
        status=status_value,
        execution_time_ms=float(final_result.get("execution_time_ms", 0)),
    )

    for sub_exec in sub_workflow_executions:
        db.add(
            ExecutionHistory(
                workflow_id=uuid.UUID(sub_exec["workflow_id"]),
                inputs=sub_exec["inputs"],
                outputs=sub_exec["outputs"],
                node_results=sub_exec.get("node_results", []),
                status=sub_exec["status"],
                execution_time_ms=sub_exec["execution_time_ms"],
                trigger_source=sub_exec.get("trigger_source", "SUB_WORKFLOW"),
            )
        )
        await upsert_workflow_analytics_snapshot(
            db,
            workflow_id=uuid.UUID(sub_exec["workflow_id"]),
            owner_id=None,
            workflow_name_snapshot=sub_exec.get("workflow_name") or "Sub-workflow",
            status=sub_exec["status"],
            execution_time_ms=float(sub_exec["execution_time_ms"]),
        )

    # This endpoint streams in process, so dispatch_workflow's seam never sees it.
    if status_value == "error" and not test_run:
        from app.services.error_workflow_runner import maybe_run_error_workflow

        await maybe_run_error_workflow(
            db,
            workflow,
            status=status_value,
            node_results=node_results,
            run_id=str(execution_id),
            actor_user_id=credentials_owner_id,
        )
    return True


async def _finalize_allow_downstream_history(
    *,
    history_entry_id: uuid.UUID,
    workflow_id: uuid.UUID,
    workflow_name: str,
    owner_id: uuid.UUID,
    credentials_owner_id: uuid.UUID,
    workflow_nodes: list[dict],
    workflow_cache: dict[str, dict],
    execution_result: ExecutionResult,
) -> None:
    """Persist output allowDownstream work after the API response has returned."""
    try:
        try:
            await asyncio.to_thread(execution_result.join_allow_downstream)
        except WorkflowTimeoutError as exc:
            logger.warning(
                "join_allow_downstream timed out for execution %s: %s",
                history_entry_id,
                exc,
            )
            execution_result.status = "error"
            execution_result.outputs.setdefault("error", str(exc) or "Workflow execution timed out")
        except (WorkflowCancelledError, CancelledError, asyncio.CancelledError):
            logger.info("join_allow_downstream cancelled for execution %s", history_entry_id)
            execution_result.status = "cancelled"
        except Exception as exc:
            logger.exception(
                "join_allow_downstream failed unexpectedly for execution %s",
                history_entry_id,
            )
            if execution_result.status != "cancelled":
                execution_result.status = "error"
            execution_result.outputs.setdefault("error", str(exc))

        async with async_session_maker() as bg_db:
            history_result = await bg_db.execute(
                select(ExecutionHistory)
                .where(ExecutionHistory.id == history_entry_id)
                .with_for_update()
            )
            history_entry = history_result.scalar_one_or_none()
            if history_entry is None:
                logger.warning(
                    "_finalize_allow_downstream_history: parent ExecutionHistory %s not found, skipping finalization",
                    history_entry_id,
                )
                return
            await unseal_in_place(bg_db, history_entry)

            is_already_finalized = any(
                isinstance(nr, dict) and nr.get("metadata", {}).get("_downstream_finalized")
                for nr in (history_entry.node_results or [])
            ) or bool(
                isinstance(history_entry.outputs, dict)
                and history_entry.outputs.get("_downstream_finalized")
            )
            if is_already_finalized:
                logger.info(
                    "_finalize_allow_downstream_history: parent ExecutionHistory %s already finalized, skipping",
                    history_entry_id,
                )
                return

            node_results_json = _to_json_compatible(execution_result.node_results)
            marked = False
            if isinstance(node_results_json, list):
                for nr in node_results_json:
                    if isinstance(nr, dict):
                        nr.setdefault("metadata", {})["_downstream_finalized"] = True
                        marked = True
                        break

            outputs_json = _to_json_compatible(execution_result.outputs)
            if not marked:
                outputs_json["_downstream_finalized"] = True

            history_entry.outputs = outputs_json
            history_entry.node_results = (
                node_results_json if isinstance(node_results_json, list) else []
            )
            history_entry.status = execution_result.status
            history_entry.execution_time_ms = execution_result.execution_time_ms
            # The full node list is in now; let the node analytics rollup count it.
            history_entry.node_analytics_pending = True
            flag_modified(history_entry, "outputs")
            flag_modified(history_entry, "node_results")

            for idx, sub_exec in enumerate(execution_result.sub_workflow_executions):
                if sub_exec.history_written:
                    continue
                if not sub_exec.workflow_id:
                    continue

                inv_key = (
                    str(sub_exec.execution_id)
                    if sub_exec.execution_id
                    else f"{sub_exec.workflow_id}:{idx}"
                )
                sub_history_id = uuid.uuid5(history_entry_id, f"sub:{inv_key}")
                existing_sub = await bg_db.get(ExecutionHistory, sub_history_id)
                if existing_sub is not None:
                    continue

                sub_history = ExecutionHistory(
                    id=sub_history_id,
                    workflow_id=uuid.UUID(str(sub_exec.workflow_id)),
                    inputs=_to_json_compatible(sub_exec.inputs),
                    outputs=_to_json_compatible(sub_exec.outputs),
                    node_results=_to_json_compatible(sub_exec.node_results),
                    status=sub_exec.status,
                    execution_time_ms=sub_exec.execution_time_ms,
                    trigger_source=sub_exec.trigger_source,
                )
                bg_db.add(sub_history)
                await upsert_workflow_analytics_snapshot(
                    bg_db,
                    workflow_id=uuid.UUID(str(sub_exec.workflow_id)),
                    owner_id=None,
                    workflow_name_snapshot=sub_exec.workflow_name or "Sub-workflow",
                    status=sub_exec.status,
                    execution_time_ms=sub_exec.execution_time_ms,
                    started_at=history_entry.started_at,
                )

            await _persist_global_variables_from_execution(
                bg_db,
                credentials_owner_id,
                workflow_nodes,
                workflow_cache,
                _to_json_compatible(execution_result.node_results),
                execution_result.sub_workflow_executions,
            )
            if not execution_result.analytics_recorded:
                await upsert_workflow_analytics_snapshot(
                    bg_db,
                    workflow_id=workflow_id,
                    owner_id=owner_id,
                    workflow_name_snapshot=workflow_name,
                    status=execution_result.status,
                    execution_time_ms=execution_result.execution_time_ms,
                    started_at=history_entry.started_at,
                )
            await bg_db.commit()

            execution_result.analytics_recorded = True
            for sub_exec in execution_result.sub_workflow_executions:
                sub_exec.history_written = True

    except Exception:
        logger.exception("Failed to finalize allow_downstream execution %s", history_entry_id)


logger = logging.getLogger(__name__)

router = APIRouter()


async def get_workflow_for_user(
    db: AsyncSession, workflow_id: uuid.UUID, user_id: uuid.UUID
) -> Workflow | None:
    result = await db.execute(
        select(Workflow).where(
            Workflow.id == workflow_id,
            workflow_access_clause(user_id),
        )
    )
    return result.scalar_one_or_none()


async def require_workflow_write(db: AsyncSession, workflow: Workflow, user_id: uuid.UUID) -> None:
    """Raise 403 unless ``user_id`` may edit ``workflow``.

    A read share lets a collaborator open and run the workflow; every route that changes
    it (canvas, settings, notes, agent memory) must call this after loading the workflow.
    """
    if not await user_can_write_workflow(db, workflow, user_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You have read-only access to this workflow",
        )


def extract_input_fields_from_workflow(workflow: Workflow) -> list[InputFieldSchema]:
    return [
        InputFieldSchema(key=field["key"], default_value=field["defaultValue"])
        for field in start_input_fields(workflow.nodes, workflow.edges)
    ]


def extract_file_input_from_workflow(workflow: Workflow) -> FileInputSchema | None:
    """The file a File Upload trigger asks for, so a run form can offer a drop zone."""
    node = file_intake_service.find_file_upload_trigger(workflow.nodes or [])
    if node is None:
        return None
    config = file_intake_service.resolve_slot_config(node)
    return FileInputSchema(
        label=str((node.get("data") or {}).get("label") or "file"),
        max_size_mb=config.max_size_bytes // (1024 * 1024),
        allowed_types=config.allowed_mime or [],
    )


def get_node_output_expression(node: dict) -> str | None:
    node_type = node.get("type", "")
    node_data = node.get("data", {})
    label = node_data.get("label", "")

    if node_type == "output":
        return node_data.get("message")
    if node_type == "llm":
        output_type = node_data.get("outputType", "text")
        if output_type == "image":
            return f"${label}.image"
        return f"${label}.text"
    if node_type == "agent":
        return f"${label}.text"
    if node_type == "http":
        return f"${label}.body"
    if node_type == "set":
        mappings = node_data.get("mappings", [])
        if mappings:
            keys = [m.get("key") for m in mappings if m.get("key")]
            if len(keys) == 1:
                return f"${label}.{keys[0]}"
            if keys:
                return f"${label}.{{{', '.join(keys)}}}"
        return f"${label}.text"
    if node_type == "jsonOutputMapper":
        mappings = node_data.get("mappings", [])
        if mappings:
            keys = [m.get("key") for m in mappings if m.get("key")]
            if len(keys) == 1:
                return f"${label}.{keys[0]}"
            if keys:
                return f"${label}.{{{', '.join(keys)}}}"
        return f"${label} (JSON response body when sole terminal)"
    if node_type == "variable":
        return f"${label}.value"
    if node_type == "execute":
        return f"${label}.outputs.output.result"
    if node_type == "condition":
        return f"${label} (branches: true/false)"
    if node_type == "switch":
        return f"${label} (branches: case-0, case-1, ...)"
    if node_type == "loop":
        return f"${label}.results (array of iteration outputs)"
    if node_type == "merge":
        return f"${label}.merged"
    if node_type == "converter":
        return f"${label}.result"
    if node_type == "slack":
        return f"${label}.success"
    if node_type == "textInput":
        input_fields = node_data.get("inputFields", [{"key": "text"}])
        keys = [f.get("key", "text") for f in input_fields]
        if len(keys) == 1:
            return f"${label}.{keys[0]}"
        return f"${label}.{{{', '.join(keys)}}}"
    return None


def extract_output_node_from_workflow(workflow: Workflow) -> OutputNodeSchema | None:
    nodes = workflow.nodes or []
    edges = workflow.edges or []

    if not nodes:
        return None

    source_node_ids = {edge.get("source") for edge in edges if edge.get("source")}

    end_nodes = [
        node
        for node in nodes
        if node.get("id") not in source_node_ids
        and node.get("data", {}).get("active") is not False
        and node.get("type") not in ("sticky", "errorHandler")
    ]

    output_nodes = [n for n in end_nodes if n.get("type") == "output"]
    if output_nodes:
        node = output_nodes[0]
        node_data = node.get("data", {})
        return OutputNodeSchema(
            label=node_data.get("label", ""),
            node_type="output",
            output_expression=node_data.get("message"),
        )

    json_mapper_nodes = [n for n in end_nodes if n.get("type") == "jsonOutputMapper"]
    if json_mapper_nodes:
        node = json_mapper_nodes[0]
        node_data = node.get("data", {})
        return OutputNodeSchema(
            label=node_data.get("label", ""),
            node_type="jsonOutputMapper",
            output_expression=get_node_output_expression(node),
        )

    if end_nodes:
        node = end_nodes[0]
        node_data = node.get("data", {})
        return OutputNodeSchema(
            label=node_data.get("label", ""),
            node_type=node.get("type", ""),
            output_expression=get_node_output_expression(node),
        )

    return None


def get_first_node_type(workflow: Workflow) -> str | None:
    nodes = workflow.nodes or []
    edges = workflow.edges or []

    if not nodes:
        return None

    target_node_ids = {edge.get("target") for edge in edges if edge.get("target")}
    start_nodes = [
        node
        for node in nodes
        if node.get("id") not in target_node_ids
        and node.get("data", {}).get("active") is not False
        and node.get("type") not in ("sticky", "errorHandler")
    ]

    if start_nodes:
        return start_nodes[0].get("type")

    active_nodes = [
        node
        for node in nodes
        if node.get("data", {}).get("active") is not False
        and node.get("type") not in ("sticky", "errorHandler")
    ]
    if active_nodes:
        return active_nodes[0].get("type")

    return None


@router.get("", response_model=list[WorkflowListResponse])
async def list_workflows(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[WorkflowListResponse]:
    result = await db.execute(
        select(Workflow)
        .where(workflow_access_clause(current_user.id))
        .where(Workflow.kind == "workflow")
        .order_by(Workflow.updated_at.desc())
    )
    workflows = result.scalars().all()

    shares_result = await db.execute(
        select(WorkflowShare).where(WorkflowShare.user_id == current_user.id)
    )
    shares_map = {s.workflow_id: s for s in shares_result.scalars().all()}

    last_trigger_sources = await fetch_last_trigger_sources(db, [w.id for w in workflows])

    admin = is_instance_admin(current_user)
    owner_emails: dict[uuid.UUID, str] = {}
    if admin and workflows:
        owners = await db.execute(
            select(User.id, User.email).where(User.id.in_({w.owner_id for w in workflows}))
        )
        owner_emails = dict(owners.all())

    response_list = []
    for w in workflows:
        if w.owner_id == current_user.id:
            folder_id = w.folder_id
            scheduled_for_deletion = w.scheduled_for_deletion
        else:
            share = shares_map.get(w.id)
            folder_id = share.folder_id if share else None
            scheduled_for_deletion = None

        response = WorkflowListResponse(
            id=w.id,
            name=w.name,
            description=w.description,
            folder_id=folder_id,
            first_node_type=get_first_node_type(w),
            trigger_status=refine_manual_status(
                compute_trigger_status(w.nodes, w.edges), last_trigger_sources.get(w.id)
            ),
            scheduled_for_deletion=w.scheduled_for_deletion if admin else scheduled_for_deletion,
            owner_email=owner_emails.get(w.owner_id),
            is_owner=w.owner_id == current_user.id,
            created_at=w.created_at,
            updated_at=w.updated_at,
        )
        response_list.append(response)

    return response_list


@router.get("/with-inputs", response_model=list[WorkflowListWithInputsResponse])
async def list_workflows_with_inputs(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[WorkflowListWithInputsResponse]:
    result = await db.execute(
        select(Workflow)
        .where(workflow_access_clause(current_user.id))
        .where(Workflow.kind == "workflow")
        .order_by(Workflow.updated_at.desc())
    )
    workflows = result.scalars().all()

    return [
        WorkflowListWithInputsResponse(
            id=w.id,
            name=w.name,
            description=w.description,
            input_fields=extract_input_fields_from_workflow(w),
            file_input=extract_file_input_from_workflow(w),
            output_node=extract_output_node_from_workflow(w),
            created_at=w.created_at,
            updated_at=w.updated_at,
        )
        for w in workflows
    ]


def _run_history_display_name(run: RunHistory) -> str:
    if run.run_type == "dashboard_chat":
        return "Dashboard Chat"
    if run.run_type == "workflow_assistant":
        return "Workflow Assistant"
    if run.run_type == ONE_TIME_RUN:
        return one_time_run_name(run.inputs)
    return run.run_type


def _execution_run_type(workflow: Workflow) -> str:
    """A one-time run that waits for a review still has its temporary workflow."""
    is_temporary = getattr(workflow, "kind", None) == TEMPORARY_WORKFLOW_KIND
    return ONE_TIME_RUN if is_temporary else "workflow"


def _run_steps_to_node_results(steps: list) -> list:
    """Convert run_history.steps (tool call steps) to node_results shape for API."""
    out = []
    for i, step in enumerate(steps or []):
        if not isinstance(step, dict):
            continue
        label = step.get("label", "Step")
        tool = step.get("tool")
        request = step.get("request", {})
        response_summary = step.get("response_summary", "")
        step_ms = step.get("execution_time_ms", 0.0)
        if not isinstance(step_ms, (int, float)):
            step_ms = 0.0
        out.append(
            {
                "node_id": f"step-{i}",
                "node_label": label,
                "node_type": tool if tool else "assistant",
                "status": "success",
                "output": {"request": request, "response_summary": response_summary},
                "execution_time_ms": float(step_ms),
                "error": None,
            }
        )
    return out


def _output_summary_for_chat(outputs: dict) -> str:
    """Short summary of outputs for chat tool (avoid huge payloads)."""
    if not outputs or not isinstance(outputs, dict):
        return ""
    keys = list(outputs.keys())[:3]
    if not keys:
        return ""
    parts = []
    for k in keys:
        v = outputs.get(k)
        if isinstance(v, str):
            parts.append(f"{k}: {v[:80]}{'...' if len(v) > 80 else ''}")
        else:
            parts.append(f"{k}: {str(v)[:60]}{'...' if len(str(v)) > 60 else ''}")
    return " | ".join(parts) if parts else str(outputs)[:120]


async def count_encrypted_recent_executions_for_user(
    db: AsyncSession, user_id: uuid.UUID, since_hours: int | None = 24
) -> int:
    """Encrypted runs `get_recent_executions_for_user` leaves out, for the chat to mention."""
    query = (
        select(func.count())
        .select_from(ExecutionHistory)
        .join(Workflow, ExecutionHistory.workflow_id == Workflow.id)
        .where(workflow_access_clause(user_id), ~not_encrypted())
    )
    if since_hours:
        since = datetime.now(timezone.utc) - timedelta(hours=since_hours)
        query = query.where(ExecutionHistory.started_at >= since)
    return int((await db.execute(query)).scalar_one() or 0)


async def get_recent_executions_for_user(
    db: AsyncSession,
    user_id: uuid.UUID,
    limit: int = 50,
    since_hours: int | None = 24,
) -> list[dict]:
    """
    Return recent execution and run history for the user, for dashboard chat.
    Each item: workflow_name, run_type, started_at (iso), status, execution_time_ms,
    trigger_source, output_summary. Encrypted runs are left out.
    """
    now = datetime.now(timezone.utc)
    since = (now - timedelta(hours=since_hours)) if since_hours else None

    exec_query = (
        select(ExecutionHistory, Workflow)
        .join(Workflow, ExecutionHistory.workflow_id == Workflow.id)
        .where(workflow_access_clause(user_id), not_encrypted())
        .order_by(ExecutionHistory.started_at.desc())
        .limit(limit)
    )
    if since is not None:
        exec_query = exec_query.where(ExecutionHistory.started_at >= since)
    exec_result = await db.execute(exec_query)
    exec_rows = exec_result.all()

    run_query = (
        select(RunHistory)
        .where(RunHistory.user_id == user_id)
        .order_by(RunHistory.started_at.desc())
        .limit(limit)
    )
    if since is not None:
        run_query = run_query.where(RunHistory.started_at >= since)
    run_result = await db.execute(run_query)
    run_rows = run_result.scalars().all()

    items: list[dict] = []
    for history, workflow in exec_rows:
        started = history.started_at
        if started.tzinfo is None:
            started = started.replace(tzinfo=timezone.utc)
        items.append(
            {
                "workflow_name": workflow.name,
                "run_type": _execution_run_type(workflow),
                "started_at": started.isoformat(),
                "status": history.status,
                "execution_time_ms": history.execution_time_ms or 0,
                "trigger_source": history.trigger_source or "",
                "output_summary": _output_summary_for_chat(history.outputs or {}),
            }
        )
    for run in run_rows:
        started = run.started_at
        if started.tzinfo is None:
            started = started.replace(tzinfo=timezone.utc)
        items.append(
            {
                "workflow_name": _run_history_display_name(run),
                "run_type": run.run_type,
                "started_at": started.isoformat(),
                "status": run.status,
                "execution_time_ms": run.execution_time_ms or 0,
                "trigger_source": run.trigger_source or "",
                "output_summary": _output_summary_for_chat(run.outputs or {}),
            }
        )
    items.sort(key=lambda x: x["started_at"], reverse=True)
    return items[:limit]


@router.get(
    "/history/all/{entry_id}",
    response_model=ExecutionHistoryWithWorkflowResponse,
)
async def get_execution_history_entry(
    entry_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ExecutionHistoryWithWorkflowResponse:
    """Get full detail of a single execution history entry (workflow or run)."""
    # Try ExecutionHistory first
    exec_result = await db.execute(
        select(ExecutionHistory, Workflow)
        .join(Workflow, ExecutionHistory.workflow_id == Workflow.id)
        .where(ExecutionHistory.id == entry_id)
        .where(workflow_access_clause(current_user.id))
    )
    row = exec_result.first()
    if row:
        history, workflow = row
        return ExecutionHistoryWithWorkflowResponse(
            id=history.id,
            workflow_id=history.workflow_id,
            workflow_name=workflow.name,
            run_type=_execution_run_type(workflow),
            inputs=history.inputs,
            outputs=history.outputs,
            node_results=history.node_results or [],
            status=history.status,
            execution_time_ms=history.execution_time_ms,
            started_at=history.started_at,
            trigger_source=history.trigger_source,
            recovered=history.recovered,
            encrypted=history.encrypted,
            highlight=build_highlight_payload(
                history.node_results or [], workflow.nodes or [], history.inputs or {}
            ),
        )
    # Try RunHistory
    run_result = await db.execute(
        select(RunHistory).where(
            RunHistory.id == entry_id,
            RunHistory.user_id == current_user.id,
        )
    )
    run = run_result.scalar_one_or_none()
    if run:
        steps = getattr(run, "steps", None) or []
        run_node_results = (
            one_time_node_results(steps)
            if run.run_type == ONE_TIME_RUN
            else _run_steps_to_node_results(steps)
        )
        return ExecutionHistoryWithWorkflowResponse(
            id=run.id,
            workflow_id=run.workflow_id,
            workflow_name=_run_history_display_name(run),
            run_type=run.run_type,
            inputs=run.inputs,
            outputs=run.outputs,
            node_results=run_node_results,
            status=run.status,
            execution_time_ms=run.execution_time_ms,
            started_at=run.started_at,
            trigger_source=run.trigger_source,
            highlight=build_highlight_payload(run_node_results, [], run.inputs or {}),
        )
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail="Execution history entry not found",
    )


@router.post(
    "/history/all/{entry_id}/unlock",
    response_model=ExecutionHistoryWithWorkflowResponse,
)
async def unlock_execution_history_entry(
    entry_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ExecutionHistoryWithWorkflowResponse:
    """Decrypt one encrypted run for a user who can at least read its workflow.

    Owners, collaborators and instance administrators alike: every unlock is audited.
    """
    row = (
        await db.execute(
            select(ExecutionHistory, Workflow)
            .join(Workflow, ExecutionHistory.workflow_id == Workflow.id)
            .where(ExecutionHistory.id == entry_id)
            .where(workflow_access_clause(current_user.id))
        )
    ).first()
    if row is None:
        audit(
            action="workflow.history_unlock",
            outcome=OUTCOME_DENIED,
            actor=current_user,
            target_type="execution",
            target_id=entry_id,
            reason="not_found_or_no_access",
        )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Execution history entry not found",
        )
    history, workflow = row
    if not history.encrypted:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This run is not encrypted",
        )
    permission = await get_workflow_permission(db, workflow, current_user.id)
    try:
        payload = await open_run_payload(db, history)
    except RunHistoryUnavailableError:
        audit(
            action="workflow.history_unlock",
            outcome=OUTCOME_FAILURE,
            actor=current_user,
            target_type="workflow",
            target_id=workflow.id,
            target_name=workflow.name,
            execution_id=history.id,
            reason="undecryptable",
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This run can no longer be decrypted",
        )
    audit(
        action="workflow.history_unlock",
        actor=current_user,
        target_type="workflow",
        target_id=workflow.id,
        target_name=workflow.name,
        execution_id=history.id,
        owned=workflow.owner_id == current_user.id,
        permission=permission,
        admin=is_instance_admin(current_user),
    )
    return ExecutionHistoryWithWorkflowResponse(
        id=history.id,
        workflow_id=history.workflow_id,
        workflow_name=workflow.name,
        run_type="workflow",
        inputs=payload.inputs,
        outputs=payload.outputs,
        node_results=payload.node_results,
        status=history.status,
        execution_time_ms=history.execution_time_ms,
        started_at=history.started_at,
        trigger_source=history.trigger_source,
        recovered=history.recovered,
        encrypted=True,
        highlight=build_highlight_payload(
            payload.node_results, workflow.nodes or [], payload.inputs
        ),
    )


@router.get("/history/all", response_model=HistoryListResponse)
async def list_all_execution_history(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    limit: Annotated[int, Query(ge=0)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    search: str | None = None,
    execution_status: str | None = Query(default=None, alias="status"),
    trigger_source: str | None = Query(default=None),
    workflow_id: str | None = Query(default=None),
    instance_id: str | None = Query(default=None),
) -> HistoryListResponse:
    """List execution history (lightweight, paginated)."""
    combined = run_history_rows(
        current_user.id,
        search=search,
        execution_status=execution_status,
        trigger_source=trigger_source,
        workflow_id=workflow_id,
        instance_id=instance_id,
        name_one_time_runs=True,
    )

    count_result = await db.execute(select(func.count()).select_from(combined))
    total: int = count_result.scalar_one()

    items_result = await db.execute(
        select(combined).order_by(combined.c.started_at.desc()).limit(limit).offset(offset)
    )
    rows = items_result.all()
    # A one-time run with a workflow is one whose temporary workflow still waits for a review.
    executions = {
        row.id
        for row in rows
        if row.run_type == "workflow" or (row.run_type == ONE_TIME_RUN and row.workflow_id)
    }
    meta = await workflow_run_meta(
        db, [row.id for row in rows if row.id in executions], current_user.id
    )
    items = []
    for row in rows:
        if row.id in executions:
            run_meta = meta.get(row.id)
            starter_id = run_meta.user_id if run_meta else None
            starter_name = run_meta.user_name if run_meta else None
            can_delete = run_meta.can_delete if run_meta else False
        else:
            starter_id, starter_name, can_delete = current_user.id, current_user.name, True
        items.append(
            ExecutionHistoryListResponse(
                id=row.id,
                workflow_id=row.workflow_id,
                workflow_name=row.workflow_name,
                run_type=row.run_type,
                started_at=row.started_at,
                status=row.status,
                execution_time_ms=row.execution_time_ms,
                trigger_source=row.trigger_source,
                recovered=row.recovered,
                encrypted=row.encrypted,
                executed_by_instance_id=row.executed_by_instance_id,
                executed_by_instance_name=row.executed_by_instance_name,
                executed_by_user_id=starter_id,
                executed_by_user_name=starter_name,
                can_delete=can_delete,
            )
        )
    return HistoryListResponse(total=total, items=items)


@router.delete("/history/all/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_execution_history_entry(
    entry_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Delete one run: a workflow run of a workflow the caller owns, or the caller's own chat run."""
    row = (
        await db.execute(
            select(ExecutionHistory, Workflow)
            .join(Workflow, ExecutionHistory.workflow_id == Workflow.id)
            .where(ExecutionHistory.id == entry_id)
            .where(workflow_access_clause(current_user.id))
        )
    ).first()
    if row is not None:
        history, workflow = row
        await _delete_workflow_run(db, current_user, workflow, history)
        return

    run_deleted = await db.execute(
        RunHistory.__table__.delete().where(
            RunHistory.id == entry_id, RunHistory.user_id == current_user.id
        )
    )
    if not run_deleted.rowcount:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Execution history entry not found",
        )
    audit(
        action="workflow.history_delete",
        actor=current_user,
        target_type="execution",
        target_id=entry_id,
        run_type="chat",
    )


async def _delete_workflow_run(
    db: AsyncSession, current_user: User, workflow: Workflow, history: ExecutionHistory
) -> None:
    """Delete one workflow run for its owner; anyone else with access is refused and audited."""
    if workflow.owner_id != current_user.id:
        audit(
            action="workflow.history_delete",
            outcome=OUTCOME_DENIED,
            actor=current_user,
            target_type="workflow",
            target_id=workflow.id,
            target_name=workflow.name,
            execution_id=history.id,
            reason="not_owner",
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the owner can delete a run",
        )
    audit(
        action="workflow.history_delete",
        actor=current_user,
        target_type="workflow",
        target_id=workflow.id,
        target_name=workflow.name,
        execution_id=history.id,
        encrypted=bool(history.encrypted),
    )
    await db.execute(ExecutionHistory.__table__.delete().where(ExecutionHistory.id == history.id))


@router.delete("/history/all", status_code=status.HTTP_204_NO_CONTENT)
async def clear_all_execution_history(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    owned_workflows = select(Workflow.id).where(Workflow.owner_id == current_user.id)
    workflow_history = await db.execute(
        ExecutionHistory.__table__.delete().where(ExecutionHistory.workflow_id.in_(owned_workflows))
    )
    run_history = await db.execute(
        RunHistory.__table__.delete().where(RunHistory.user_id == current_user.id)
    )
    audit(
        action="workflow.history_clear_all",
        actor=current_user,
        target_type="user",
        target_id=current_user.id,
        workflow_runs_deleted=workflow_history.rowcount or 0,
        chat_runs_deleted=run_history.rowcount or 0,
    )


@router.get("/executions/active", response_model=list[ActiveExecutionItem])
async def list_active_workflow_executions(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[ActiveExecutionItem]:
    """Return running and pending-review executions for the authenticated user."""

    return await collect_active_executions_for_user(db, current_user.id)


@router.get(
    "/{workflow_id}/executions/{execution_id}/status",
    response_model=WorkflowExecutionStatusResponse,
)
async def get_workflow_execution_status(
    workflow_id: uuid.UUID,
    execution_id: uuid.UUID,
    request: Request,
    current_user: User | None = Depends(get_current_user_optional),
    db: AsyncSession = Depends(get_db),
) -> WorkflowExecutionStatusResponse:
    """Status of one run, read with the credential that started it.

    An anonymous workflow has no credential to check, so its queued runs are read with
    the run token the 202 returned, from a header only. Anything that does not match
    is a 404, so the response never tells a guesser that an execution exists.
    """
    not_found = HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Execution not found")
    workflow = await db.get(Workflow, workflow_id)
    if workflow is None:
        raise not_found
    if workflow.auth_type == WorkflowAuthType.anonymous:
        stored_hash = await workflow_concurrency.status_token_hash_for(workflow_id, execution_id)
        presented = request.headers.get(workflow_concurrency.RUN_TOKEN_HEADER)
        if not workflow_concurrency.status_token_matches(stored_hash, presented):
            raise not_found
    else:
        await validate_workflow_auth(workflow, request, current_user, db)
    body = await workflow_concurrency.build_status_body(
        workflow_id,
        execution_id,
        run_token=request.headers.get(workflow_concurrency.RUN_TOKEN_HEADER),
    )
    if body is None:
        raise not_found
    return WorkflowExecutionStatusResponse.model_validate(body)


@router.get("/{workflow_id}/executions/{execution_id}/stream")
async def stream_active_workflow_execution(
    workflow_id: uuid.UUID,
    execution_id: uuid.UUID,
    request: Request,
    unlock: bool = Query(default=False),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    """Stream a running execution into any authorized workflow canvas.

    A run of a workflow with run history encryption answers 423 until the viewer confirms
    the unlock (``unlock=true``); that request is audited before the stream starts.
    """
    workflow = await get_workflow_for_user(db, workflow_id, current_user.id)
    if workflow is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workflow not found",
        )

    initial_inputs = get_active_execution_inputs(
        execution_id,
        workflow_id=workflow_id,
    )
    persisted_inputs = None
    if initial_inputs is None:
        async with async_session_maker() as stream_db:
            active_inputs_result = await stream_db.execute(
                select(ActiveWorkflowExecution.inputs).where(
                    ActiveWorkflowExecution.execution_id == execution_id,
                    ActiveWorkflowExecution.workflow_id == workflow_id,
                    ActiveWorkflowExecution.cancel_requested_at.is_(None),
                )
            )
            persisted_inputs = active_inputs_result.scalar_one_or_none()
    run_encrypted = workflow.encrypt_run_history is True or is_sealed_queue_value(persisted_inputs)
    if run_encrypted and not unlock:
        raise HTTPException(
            status_code=status.HTTP_423_LOCKED,
            detail="This run is encrypted. Unlock it to watch it live.",
        )
    if run_encrypted:
        audit(
            action="workflow.live_run_unlock",
            actor=current_user,
            target_type="workflow",
            target_id=workflow.id,
            target_name=workflow.name,
            execution_id=execution_id,
            owned=workflow.owner_id == current_user.id,
            permission=await get_workflow_permission(db, workflow, current_user.id),
            admin=is_instance_admin(current_user),
        )
    if initial_inputs is None:
        async with async_session_maker() as stream_db:
            initial_inputs = dict(
                await open_active_inputs(
                    stream_db,
                    workflow_id=workflow_id,
                    execution_id=execution_id,
                    inputs=persisted_inputs,
                )
            )

    async def event_generator():
        emitted_result_count = 0
        emitted_running_node_ids: set[str] = set()
        missing_ticks = 0
        # "derived" rebuilds coarse node lifecycle from the progress snapshot (used for
        # runs owned by another worker); "events" replays the runner's own SSE stream,
        # which also carries agent tool progress and sub-agent node lifecycle.
        stream_mode = "derived"
        event_cursor = 0
        loop = asyncio.get_running_loop()
        last_keepalive_at = loop.time()

        def derived_catch_up_frames(
            running_node_ids: list[str],
            running_node_started_at_ms: dict[str, float],
            node_results: list[dict],
        ) -> Iterator[str]:
            """Rebuild node lifecycle frames from a coarse progress snapshot."""
            nonlocal emitted_result_count, emitted_running_node_ids
            for node_result in node_results[emitted_result_count:]:
                yield f"data: {json.dumps({'type': 'node_complete', **node_result})}\n\n"
            emitted_result_count = max(emitted_result_count, len(node_results))
            current_running_node_ids = set(running_node_ids)
            for node_id in sorted(current_running_node_ids - emitted_running_node_ids):
                event: dict[str, str | float] = {"type": "node_start", "node_id": node_id}
                started_at_ms = running_node_started_at_ms.get(node_id)
                if isinstance(started_at_ms, (int, float)) and not isinstance(started_at_ms, bool):
                    event["started_at_ms"] = float(started_at_ms)
                yield "data: " + json.dumps(event) + "\n\n"
            emitted_running_node_ids = current_running_node_ids

        yield (
            "data: "
            + json.dumps(
                {
                    "type": "execution_started",
                    "execution_id": str(execution_id),
                    "inputs": initial_inputs,
                    "server_now_ms": time.time() * 1000,
                }
            )
            + "\n\n"
        )

        while True:
            if await request.is_disconnected():
                break

            running_node_ids: list[str] = []
            running_node_started_at_ms: dict[str, float] = {}
            node_results: list[dict] = []
            active_found = False

            snapshot = get_active_execution_stream_snapshot(
                execution_id,
                workflow_id=workflow_id,
            )
            if snapshot is not None and snapshot.publishes_progress_events:
                missing_ticks = 0
                emitted_event = False
                if stream_mode == "derived":
                    nothing_emitted_yet = emitted_result_count == 0 and not emitted_running_node_ids
                    if nothing_emitted_yet and snapshot.dropped_event_count == 0:
                        # Attaching mid-run: replay the whole stream so the canvas shows
                        # the agent log from the beginning.
                        for payload in snapshot.events:
                            yield f"data: {payload}\n\n"
                            emitted_event = True
                    else:
                        # The buffer already lost its head: fall back to the snapshot for
                        # the catch-up, then follow the live events from here on.
                        for frame in derived_catch_up_frames(
                            snapshot.running_node_ids,
                            snapshot.running_node_started_at_ms,
                            snapshot.node_results,
                        ):
                            yield frame
                            emitted_event = True
                    event_cursor = snapshot.next_event_seq
                    stream_mode = "events"
                else:
                    pending_events = get_active_execution_events(
                        execution_id,
                        workflow_id=workflow_id,
                        after_seq=event_cursor,
                    )
                    if pending_events is not None:
                        payloads, next_seq = pending_events
                        for payload in payloads:
                            yield f"data: {payload}\n\n"
                            emitted_event = True
                        event_cursor = next_seq

                now = loop.time()
                if emitted_event:
                    last_keepalive_at = now
                elif now - last_keepalive_at >= WORKFLOW_SSE_KEEPALIVE_SECONDS:
                    last_keepalive_at = now
                    yield ": keepalive\n\n"
                await asyncio.sleep(0.25)
                continue

            if snapshot is not None:
                active_found = True
                running_node_ids = snapshot.running_node_ids
                running_node_started_at_ms = snapshot.running_node_started_at_ms
                node_results = snapshot.node_results
            else:
                completed_result = get_completed_execution_result(
                    execution_id,
                    workflow_id=workflow_id,
                )
                # A queue worker leaves an empty payload: its run is read from history below.
                if completed_result:
                    yield f"data: {json.dumps(completed_result)}\n\n"
                    break
                async with async_session_maker() as stream_db:
                    active_result = await stream_db.execute(
                        select(ActiveWorkflowExecution).where(
                            ActiveWorkflowExecution.execution_id == execution_id,
                            ActiveWorkflowExecution.workflow_id == workflow_id,
                            ActiveWorkflowExecution.cancel_requested_at.is_(None),
                        )
                    )
                    active = active_result.scalar_one_or_none()
                    if active is not None:
                        node_results = (
                            await open_active_node_results(
                                stream_db,
                                workflow_id=workflow_id,
                                execution_id=execution_id,
                                node_results=active.node_results,
                                sealed=active.encrypted_node_results,
                            )
                            if run_encrypted
                            else list(active.node_results or [])
                        )
                if active is not None:
                    active_found = True
                    running_node_ids = list(active.running_node_ids or [])
                    running_node_started_at_ms = dict(active.running_node_started_at_ms or {})

            if active_found:
                missing_ticks = 0
                emitted_event = False
                # Once the runner's own events have been streamed, never fall back to the
                # coarse snapshot: its node results were already emitted as live events.
                if stream_mode == "derived":
                    for frame in derived_catch_up_frames(
                        running_node_ids,
                        running_node_started_at_ms,
                        node_results,
                    ):
                        yield frame
                        emitted_event = True
                now = loop.time()
                if emitted_event:
                    last_keepalive_at = now
                elif now - last_keepalive_at >= WORKFLOW_SSE_KEEPALIVE_SECONDS:
                    last_keepalive_at = now
                    yield ": keepalive\n\n"
                await asyncio.sleep(0.25)
                continue

            async with async_session_maker() as stream_db:
                history_result = await stream_db.execute(
                    select(ExecutionHistory).where(
                        ExecutionHistory.id == execution_id,
                        ExecutionHistory.workflow_id == workflow_id,
                    )
                )
                history = history_result.scalar_one_or_none()
                # The viewer unlocked this live view, so the finished run opens for them too.
                final = None
                if history is not None:
                    final = (
                        await open_run_payload_or_placeholders(stream_db, history)
                        if run_encrypted
                        else stored_run_payload(history)
                    )

            if history is not None and final is not None:
                final_node_results = list(final.node_results)
                final_event = {
                    "type": "execution_complete",
                    "workflow_id": str(workflow_id),
                    "status": history.status,
                    "outputs": final.outputs,
                    "execution_time_ms": history.execution_time_ms,
                    "node_results": final_node_results,
                    "execution_history_id": str(history.id),
                    "encrypted": history.encrypted,
                    "highlight": build_highlight_payload(
                        final_node_results,
                        workflow.nodes or [],
                        final.inputs,
                    ),
                }
                yield f"data: {json.dumps(final_event)}\n\n"
                break

            missing_ticks += 1
            if missing_ticks >= WORKFLOW_OBSERVE_MISSING_TICK_LIMIT:
                yield (
                    "data: "
                    + json.dumps(
                        {
                            "type": "error",
                            "code": "execution_gone",
                            "message": "Execution is no longer active",
                        }
                    )
                    + "\n\n"
                )
                break
            await asyncio.sleep(0.25)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("", response_model=WorkflowResponse, status_code=status.HTTP_201_CREATED)
async def create_workflow(
    workflow_data: WorkflowCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> WorkflowResponse:
    workflow = Workflow(
        name=workflow_data.name,
        description=workflow_data.description,
        owner_id=current_user.id,
        nodes=[],
        edges=[],
    )
    db.add(workflow)
    # Commit (not just flush) before returning so the new row is durably visible
    # to immediate follow-up requests (e.g. the import flow's create-then-update),
    # which would otherwise race the get_db() teardown commit and 404 on the update.
    await db.commit()
    await db.refresh(workflow)
    await publish_event(
        name=EVENT_WORKFLOW_CREATED,
        payload=workflow_event_payload(workflow, actor_user_id=current_user.id),
        owner_id=workflow.owner_id,
        workflow_id=workflow.id,
        dedupe_key=f"{EVENT_WORKFLOW_CREATED}:{workflow.id}",
    )
    audit(
        action="workflow.create",
        actor=current_user,
        target_type="workflow",
        target_id=workflow.id,
        target_name=workflow.name,
        kind=getattr(workflow, "kind", "workflow"),
        nodes=len(workflow.nodes or []),
    )
    return _build_workflow_response(workflow, current_user.id)


@router.get("/{workflow_id}", response_model=WorkflowResponse)
async def get_workflow(
    workflow_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> WorkflowResponse:
    workflow = await get_workflow_for_user(db, workflow_id, current_user.id)

    if workflow is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workflow not found",
        )

    response = _build_workflow_response(workflow, current_user.id)
    # Fail closed: an access path the permission lookup cannot see is treated as read-only.
    response.permission = (
        "write"
        if await get_workflow_permission(db, workflow, current_user.id) == PERMISSION_WRITE
        else "read"
    )
    if workflow.owner_id != current_user.id:
        share_result = await db.execute(
            select(WorkflowShare).where(
                WorkflowShare.workflow_id == workflow_id,
                WorkflowShare.user_id == current_user.id,
            )
        )
        share = share_result.scalar_one_or_none()
        response.folder_id = share.folder_id if share else None

    if workflow.owner_id == current_user.id:
        response.owner_name = current_user.name
    else:
        owner_result = await db.execute(select(User.name).where(User.id == workflow.owner_id))
        response.owner_name = owner_result.scalar_one_or_none()

    return response


def _as_utc(value: datetime) -> datetime:
    """Treat a naive timestamp as UTC so stored and client-supplied values are comparable."""
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def _reject_stale_update(workflow: Workflow, base_updated_at: datetime | None) -> None:
    """Refuse an update whose base revision is older than the stored one.

    Optimistic concurrency, like the analysis note's ``base_revision``: the check happens in the
    same request that writes, so there is no window between checking and saving. Clients that omit
    ``base_updated_at`` are explicitly overriding and are never rejected.
    """
    if base_updated_at is None or workflow.updated_at is None:
        return
    if _as_utc(workflow.updated_at) > _as_utc(base_updated_at):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": "Workflow was updated by someone else",
                "updated_at": _as_utc(workflow.updated_at).isoformat(),
            },
        )


# The "Run with cURL" configuration: everything that decides how an outside caller
# reaches this workflow and what it costs the owner. An anonymous run borrows the
# owner's credential and global-variable context, so this whole block is the owner's
# boundary to set rather than shared canvas state (GHSA-5939-m9jm-7gf5).
# The error workflow runs with the failed run's context, which is the owner's for
# anonymous and triggered runs, so a collaborator pointing it at a workflow they own
# would run their own nodes as the owner (GHSA-c3f4-2mrj-jfqr).
# The run settings (timeout, concurrency, recovery, time saved) shape every production run
# and the owner's analytics, so they are the owner's on every client, not only in the
# editor's settings panel.
OWNER_ONLY_EXECUTION_FIELDS = (
    "auth_type",
    "auth_header_key",
    "webhook_body_mode",
    "http_method",
    "cache_ttl_seconds",
    "rate_limit_requests",
    "rate_limit_window_seconds",
    "sse_enabled",
    "sse_node_config",
    "error_workflow_id",
    "auto_recover_runs",
    "minutes_saved_per_run",
    "workflow_timeout_seconds",
    "concurrency_limit",
    "concurrency_max_queue",
    "concurrency_max_wait_seconds",
)

# Fields where zero (or less) clears the stored value.
_POSITIVE_OR_CLEARED_FIELDS = (
    "cache_ttl_seconds",
    "rate_limit_requests",
    "rate_limit_window_seconds",
    "minutes_saved_per_run",
    "workflow_timeout_seconds",
    "concurrency_limit",
    "concurrency_max_queue",
    "concurrency_max_wait_seconds",
)


def _normalized_execution_value(field: str, value: Any) -> Any:
    """Coerce a requested value the way ``update_workflow`` would before storing it.

    The comparison has to be against the effective value, or a collaborator echoing
    ``http_method="post"`` or a cleared ``cache_ttl_seconds=0`` would be rejected as a
    change when storing it would have been a no-op.
    """
    if field == "http_method":
        return value.strip().upper()
    if field in _POSITIVE_OR_CLEARED_FIELDS:
        return value if value > 0 else None
    # An unset key/config reads back as "" or {} through the API, so a client echoing
    # what it was given must not look like a change against the stored NULL.
    if field in ("auth_header_key", "sse_node_config"):
        return value or None
    # Empty UUID (all-zeros) is how a client clears the error workflow.
    if field == "error_workflow_id":
        return None if value == uuid.UUID(int=0) else value
    return value


def _reject_non_owner_auth_change(
    workflow: Workflow,
    workflow_data: WorkflowUpdate,
    user_id: uuid.UUID,
) -> None:
    """Refuse a collaborator's change to the owner-only execution configuration.

    A shared collaborator reaches this workflow through ``get_workflow_for_user``, which
    accepts direct and team shares alike. Downgrading ``auth_type`` to ``anonymous`` would
    publish it to unauthenticated callers running as the owner, so the owner keeps the whole
    boundary. A write matching the stored value is allowed, so a client echoing the current
    config still saves.
    """
    if workflow.owner_id == user_id:
        return

    for field in OWNER_ONLY_EXECUTION_FIELDS:
        requested = getattr(workflow_data, field)
        if requested is None:
            continue
        if _normalized_execution_value(field, requested) != getattr(workflow, field):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only the workflow owner can change execution settings",
            )


@router.put("/{workflow_id}", response_model=WorkflowResponse)
async def update_workflow(
    workflow_id: uuid.UUID,
    workflow_data: WorkflowUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    collab_session: Annotated[str | None, Header(alias="X-Heym-Collab-Session")] = None,
    collab_hash: Annotated[str | None, Header(alias="X-Heym-Collab-Hash")] = None,
) -> WorkflowResponse:
    workflow = await get_workflow_for_user(db, workflow_id, current_user.id)

    if workflow is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workflow not found",
        )

    await require_workflow_write(db, workflow, current_user.id)
    _reject_stale_update(workflow, workflow_data.base_updated_at)
    _reject_non_owner_auth_change(workflow, workflow_data, current_user.id)

    should_create_version = False
    old_description = workflow.description
    old_nodes = workflow.nodes
    old_edges = workflow.edges
    old_auth_type = workflow.auth_type
    old_auth_header_key = workflow.auth_header_key
    old_auth_header_value = workflow.auth_header_value
    old_webhook_body_mode = workflow.webhook_body_mode
    old_cache_ttl_seconds = workflow.cache_ttl_seconds
    old_rate_limit_requests = workflow.rate_limit_requests
    old_rate_limit_window_seconds = workflow.rate_limit_window_seconds
    # Per-record checklists are written only by the dashboards' markdown-task endpoints.
    sanitized_nodes = keep_stored_record_data(
        _sanitize_invalid_unicode(workflow_data.nodes), old_nodes
    )
    sanitized_edges = _sanitize_invalid_unicode(workflow_data.edges)
    sanitized_sse_node_config = _sanitize_invalid_unicode(workflow_data.sse_node_config)

    if getattr(workflow, "kind", None) == "dashboard_widget" and (
        sanitized_nodes is not None or sanitized_edges is not None
    ):
        candidate_nodes = sanitized_nodes if sanitized_nodes is not None else workflow.nodes
        blocked_error = dashboard_widget_blocked_nodes_error(candidate_nodes)
        if blocked_error is not None:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=blocked_error)
        # A HITL widget pointed at another workflow on the canvas: only one whose reviews the
        # saver may see. Reads re-check the viewer either way.
        await ensure_saved_filter_allowed(db, current_user.id, workflow.nodes, candidate_nodes)

    description_sent = "description" in workflow_data.model_fields_set
    if workflow_data.name is not None:
        workflow.name = workflow_data.name
    if description_sent:
        workflow.description = workflow_data.description
    if sanitized_nodes is not None:
        if sanitized_nodes != old_nodes:
            should_create_version = True
        workflow.nodes = sanitized_nodes
    if sanitized_edges is not None:
        if sanitized_edges != old_edges:
            should_create_version = True
        workflow.edges = sanitized_edges
    if workflow_data.auth_type is not None:
        if workflow_data.auth_type != old_auth_type:
            should_create_version = True
        workflow.auth_type = workflow_data.auth_type
    if workflow_data.auth_header_key is not None:
        workflow.auth_header_key = workflow_data.auth_header_key
    # Only the owner reads this secret, so only the owner may write it. Without
    # this guard a collaborator whose editor rendered the masked (empty) field
    # would silently overwrite the owner's secret on the next autosave.
    if workflow_data.auth_header_value is not None and workflow.owner_id == current_user.id:
        workflow.auth_header_value = workflow_data.auth_header_value
    if workflow_data.webhook_body_mode is not None:
        if workflow_data.webhook_body_mode != old_webhook_body_mode:
            should_create_version = True
        workflow.webhook_body_mode = workflow_data.webhook_body_mode
    if workflow_data.cache_ttl_seconds is not None:
        workflow.cache_ttl_seconds = (
            workflow_data.cache_ttl_seconds if workflow_data.cache_ttl_seconds > 0 else None
        )
    if workflow_data.rate_limit_requests is not None:
        workflow.rate_limit_requests = (
            workflow_data.rate_limit_requests if workflow_data.rate_limit_requests > 0 else None
        )
    if workflow_data.rate_limit_window_seconds is not None:
        workflow.rate_limit_window_seconds = (
            workflow_data.rate_limit_window_seconds
            if workflow_data.rate_limit_window_seconds > 0
            else None
        )
    if workflow_data.http_method is not None:
        method = workflow_data.http_method.strip().upper()
        if method not in ALLOWED_WORKFLOW_HTTP_METHODS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"http_method must be one of {sorted(ALLOWED_WORKFLOW_HTTP_METHODS)}",
            )
        workflow.http_method = method
    if workflow_data.sse_enabled is not None:
        workflow.sse_enabled = workflow_data.sse_enabled
    if workflow_data.sse_node_config is not None:
        workflow.sse_node_config = sanitized_sse_node_config
    if workflow_data.auto_recover_runs is not None:
        workflow.auto_recover_runs = workflow_data.auto_recover_runs
    # Echoing the stored value is a no-op, so it is not looked up again as the caller: a
    # collaborator usually cannot open the owner's error workflow.
    if workflow_data.error_workflow_id is not None and (
        _normalized_execution_value("error_workflow_id", workflow_data.error_workflow_id)
        != workflow.error_workflow_id
    ):
        # Empty UUID (all-zeros) clears the setting; a workflow cannot target itself.
        if workflow_data.error_workflow_id == uuid.UUID(int=0):
            workflow.error_workflow_id = None
        elif workflow_data.error_workflow_id == workflow_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="A workflow cannot be its own error workflow",
            )
        else:
            target = await get_workflow_for_user(
                db, workflow_data.error_workflow_id, current_user.id
            )
            if target is None:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Error workflow not found or not accessible",
                )
            workflow.error_workflow_id = workflow_data.error_workflow_id
    if workflow_data.minutes_saved_per_run is not None:
        workflow.minutes_saved_per_run = (
            workflow_data.minutes_saved_per_run if workflow_data.minutes_saved_per_run > 0 else None
        )
    if workflow_data.workflow_timeout_seconds is not None:
        workflow.workflow_timeout_seconds = (
            workflow_data.workflow_timeout_seconds
            if workflow_data.workflow_timeout_seconds > 0
            else None
        )
    concurrency_changed = False
    for field_name in (
        "concurrency_limit",
        "concurrency_max_queue",
        "concurrency_max_wait_seconds",
    ):
        value = getattr(workflow_data, field_name)
        if value is not None:
            setattr(workflow, field_name, value if value > 0 else None)
            concurrency_changed = True

    # Keep the dashboard widget metadata/cache in sync when its hidden workflow
    # is edited on the canvas (canvas -> dashboard direction).
    await sync_dashboard_widget(
        db,
        workflow,
        renamed=workflow_data.name is not None,
        described=description_sent and workflow_data.description != old_description,
        graph_changed=sanitized_nodes is not None or sanitized_edges is not None,
    )

    if should_create_version:
        await add_workflow_version(
            db,
            workflow,
            WorkflowSnapshot(
                nodes=old_nodes,
                edges=old_edges,
                auth_type=old_auth_type,
                auth_header_key=old_auth_header_key,
                auth_header_value=old_auth_header_value,
                webhook_body_mode=old_webhook_body_mode,
                cache_ttl_seconds=old_cache_ttl_seconds,
                rate_limit_requests=old_rate_limit_requests,
                rate_limit_window_seconds=old_rate_limit_window_seconds,
            ),
            current_user.id,
        )

    # Delivered when this transaction commits; peers on the canvas adopt the new revision.
    await queue_collab_saved(
        db,
        workflow.id,
        current_user.id,
        session=parse_collab_session_header(collab_session),
        state_hash=parse_collab_hash_header(collab_hash),
    )
    await db.flush()
    await db.commit()
    await db.refresh(workflow)
    await announce_workflow_saved(workflow, current_user.id, publish=publish_event)
    if concurrency_changed:
        # A raised or removed limit must not wait for the next sweep to start held runs.
        try:
            await workflow_concurrency.promote(workflow.id)
        except Exception:
            logger.exception("Could not promote held runs for workflow %s", workflow.id)
    audit(
        action="workflow.update",
        actor=current_user,
        target_type="workflow",
        target_id=workflow.id,
        target_name=workflow.name,
        owned=workflow.owner_id == current_user.id,
        versioned=should_create_version,
        nodes=len(workflow.nodes or []),
    )
    return _build_workflow_response(workflow, current_user.id)


async def _set_workflow_triggers_paused(
    workflow_id: uuid.UUID,
    paused: bool,
    current_user: User,
    db: AsyncSession,
) -> WorkflowResponse:
    if not is_instance_admin(current_user):
        raise HTTPException(status_code=403, detail="Instance administrator access required")
    workflow = await get_workflow_for_user(db, workflow_id, current_user.id)
    if workflow is None:
        raise HTTPException(status_code=404, detail="Workflow not found")
    nodes = set_automatic_triggers_paused(workflow.nodes or [], paused=paused)
    response = await update_workflow(
        workflow_id,
        WorkflowUpdate(nodes=nodes, base_updated_at=workflow.updated_at),
        current_user,
        db,
    )
    audit(
        action="workflow.pause_triggers" if paused else "workflow.resume_triggers",
        actor=current_user,
        target_type="workflow",
        target_id=workflow.id,
        target_name=workflow.name,
        owner_id=str(workflow.owner_id),
    )
    return response


async def set_owner_triggers_paused(
    owner_id: uuid.UUID, paused: bool, current_user: User, db: AsyncSession
) -> int:
    """Pause or resume the automatic triggers of every workflow one account owns.

    Used when an administrator deactivates or reactivates that account. Each save goes
    through `update_workflow`, like the per-workflow pause, so Edit History and trigger
    resync stay identical. Returns how many workflows changed.
    """
    result = await db.execute(
        select(Workflow).where(Workflow.owner_id == owner_id).order_by(Workflow.created_at)
    )
    changed = 0
    for workflow in result.scalars().all():
        current_nodes = workflow.nodes or []
        nodes = set_automatic_triggers_paused(
            current_nodes, paused=paused, marker=OWNER_DEACTIVATED_MARKER
        )
        if nodes == current_nodes:
            continue
        await update_workflow(
            workflow.id,
            WorkflowUpdate(nodes=nodes, base_updated_at=workflow.updated_at),
            current_user,
            db,
        )
        changed += 1
    return changed


@router.post("/{workflow_id}/pause-triggers", response_model=WorkflowResponse)
async def pause_workflow_triggers(
    workflow_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> WorkflowResponse:
    """Disable automatic triggers while allowing already-started runs to finish."""
    return await _set_workflow_triggers_paused(workflow_id, True, current_user, db)


@router.post("/{workflow_id}/resume-triggers", response_model=WorkflowResponse)
async def resume_workflow_triggers(
    workflow_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> WorkflowResponse:
    """Resume automatic triggers disabled by an administrator."""
    return await _set_workflow_triggers_paused(workflow_id, False, current_user, db)


@router.delete("/{workflow_id}/cache", status_code=status.HTTP_204_NO_CONTENT)
async def clear_workflow_response_cache(
    workflow_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    workflow = await get_workflow_for_user(db, workflow_id, current_user.id)

    if workflow is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workflow not found",
        )
    await require_workflow_write(db, workflow, current_user.id)

    await response_cache.clear_workflow(db, workflow_id)


@router.put(
    "/{workflow_id}/run-history-encryption",
    response_model=RunHistoryEncryptionResponse,
)
async def set_run_history_encryption(
    workflow_id: uuid.UUID,
    body: RunHistoryEncryptionUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> RunHistoryEncryptionResponse:
    """Turn run history encryption on or off for runs written from now on. Owner only."""
    workflow = await get_workflow_for_user(db, workflow_id, current_user.id)
    if workflow is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workflow not found",
        )
    if workflow.owner_id != current_user.id:
        audit(
            action="workflow.run_history_encryption",
            outcome=OUTCOME_DENIED,
            actor=current_user,
            target_type="workflow",
            target_id=workflow.id,
            target_name=workflow.name,
            enabled=body.enabled,
            reason="not_owner",
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the workflow owner can change run history encryption",
        )
    previous = bool(workflow.encrypt_run_history)
    if body.enabled:
        await ensure_user_key(db, workflow.owner_id)
    # updated_at stays: an open editor's next save would otherwise read as a conflict.
    await db.execute(
        update(Workflow)
        .where(Workflow.id == workflow.id)
        .values(encrypt_run_history=body.enabled, updated_at=Workflow.updated_at)
    )
    await db.commit()
    audit(
        action="workflow.run_history_encryption",
        actor=current_user,
        target_type="workflow",
        target_id=workflow.id,
        target_name=workflow.name,
        enabled=body.enabled,
        previous=previous,
    )
    return RunHistoryEncryptionResponse(encrypt_run_history=body.enabled)


@router.delete("/{workflow_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_workflow(
    workflow_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    workflow = await get_workflow_for_user(db, workflow_id, current_user.id)

    if workflow is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workflow not found",
        )

    if workflow.owner_id != current_user.id and not is_instance_admin(current_user):
        audit(
            action="workflow.delete",
            outcome=OUTCOME_DENIED,
            actor=current_user,
            target_type="workflow",
            target_id=workflow.id,
            target_name=workflow.name,
            reason="not_owner",
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the owner or an instance administrator can delete this workflow",
        )

    # Close reviews nobody can answer any more while the workflow still exists, so a
    # board card parked on one is released instead of staying pending without it.
    await close_expired_reviews(db, workflow_id)
    if await has_unfinished_workflow_executions(db, workflow_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This workflow has unfinished runs. Pause its triggers, then wait for runs "
            "to finish before deleting it.",
        )

    audit(
        action="workflow.delete",
        actor=current_user,
        target_type="workflow",
        target_id=workflow.id,
        target_name=workflow.name,
        kind=getattr(workflow, "kind", "workflow"),
        owner_id=str(workflow.owner_id),
        admin_override=workflow.owner_id != current_user.id,
    )

    # Capture the identity before the row goes away; the event reports a workflow
    # that no longer exists by the time anyone reads it.
    deleted_payload = workflow_event_payload(workflow, actor_user_id=current_user.id)
    deleted_owner_id = workflow.owner_id
    deleted_workflow_id = workflow.id
    deleted_kind = getattr(workflow, "kind", "workflow")

    await release_analytics_snapshots(db, workflow_id)
    await db.delete(workflow)
    await db.commit()

    # Publish only after deletion is durable, so both event consumers and the
    # caller observe the same result as soon as this endpoint returns.
    if deleted_kind == "workflow":
        await publish_event(
            name=EVENT_WORKFLOW_DELETED,
            payload=deleted_payload,
            owner_id=deleted_owner_id,
            workflow_id=deleted_workflow_id,
            dedupe_key=f"{EVENT_WORKFLOW_DELETED}:{deleted_workflow_id}",
        )


@router.put("/{workflow_id}/schedule-deletion", response_model=WorkflowListResponse)
async def schedule_workflow_for_deletion(
    workflow_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> WorkflowListResponse:
    from datetime import datetime, timezone

    workflow = await get_workflow_for_user(db, workflow_id, current_user.id)

    if workflow is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workflow not found",
        )

    if workflow.owner_id != current_user.id and not is_instance_admin(current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the owner or an instance administrator can schedule this workflow for deletion",
        )

    workflow.scheduled_for_deletion = datetime.now(timezone.utc)
    workflow.folder_id = None
    await db.flush()
    await db.refresh(workflow)

    audit(
        action="workflow.schedule_deletion",
        actor=current_user,
        target_type="workflow",
        target_id=workflow.id,
        target_name=workflow.name,
        owner_id=str(workflow.owner_id),
    )

    return WorkflowListResponse(
        id=workflow.id,
        name=workflow.name,
        description=workflow.description,
        folder_id=workflow.folder_id,
        first_node_type=get_first_node_type(workflow),
        trigger_status=refine_manual_status(
            compute_trigger_status(workflow.nodes, workflow.edges),
            await fetch_last_trigger_source(db, workflow.id),
        ),
        scheduled_for_deletion=workflow.scheduled_for_deletion,
        created_at=workflow.created_at,
        updated_at=workflow.updated_at,
    )


@router.delete("/{workflow_id}/schedule-deletion", response_model=WorkflowListResponse)
async def unschedule_workflow_for_deletion(
    workflow_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> WorkflowListResponse:
    workflow = await get_workflow_for_user(db, workflow_id, current_user.id)

    if workflow is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workflow not found",
        )

    if workflow.owner_id != current_user.id and not is_instance_admin(current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the owner or an instance administrator can unschedule this workflow for deletion",
        )

    workflow.scheduled_for_deletion = None
    await db.flush()
    await db.refresh(workflow)

    audit(
        action="workflow.unschedule_deletion",
        actor=current_user,
        target_type="workflow",
        target_id=workflow.id,
        target_name=workflow.name,
        owner_id=str(workflow.owner_id),
    )

    return WorkflowListResponse(
        id=workflow.id,
        name=workflow.name,
        description=workflow.description,
        folder_id=workflow.folder_id,
        first_node_type=get_first_node_type(workflow),
        trigger_status=refine_manual_status(
            compute_trigger_status(workflow.nodes, workflow.edges),
            await fetch_last_trigger_source(db, workflow.id),
        ),
        scheduled_for_deletion=workflow.scheduled_for_deletion,
        created_at=workflow.created_at,
        updated_at=workflow.updated_at,
    )


@router.get("/{workflow_id}/versions", response_model=list[WorkflowVersionResponse])
async def list_workflow_versions(
    workflow_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    limit: Annotated[int, Query(ge=0)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[WorkflowVersionResponse]:
    workflow = await get_workflow_for_user(db, workflow_id, current_user.id)

    if workflow is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workflow not found",
        )

    result = await db.execute(
        select(WorkflowVersion)
        .where(WorkflowVersion.workflow_id == workflow_id)
        .order_by(WorkflowVersion.version_number.desc())
        .limit(limit)
        .offset(offset)
    )
    versions = result.scalars().all()

    is_owner = workflow.owner_id == current_user.id
    return [_build_workflow_version_response(version, is_owner=is_owner) for version in versions]


@router.get("/{workflow_id}/versions/{version_id}", response_model=WorkflowVersionResponse)
async def get_workflow_version(
    workflow_id: uuid.UUID,
    version_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> WorkflowVersionResponse:
    workflow = await get_workflow_for_user(db, workflow_id, current_user.id)

    if workflow is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workflow not found",
        )

    result = await db.execute(
        select(WorkflowVersion).where(
            WorkflowVersion.id == version_id, WorkflowVersion.workflow_id == workflow_id
        )
    )
    version = result.scalar_one_or_none()

    if version is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Version not found",
        )

    return _build_workflow_version_response(version, is_owner=workflow.owner_id == current_user.id)


@router.get(
    "/{workflow_id}/versions/{version_id}/diff",
    response_model=WorkflowVersionDiffResponse,
)
async def get_workflow_version_diff(
    workflow_id: uuid.UUID,
    version_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    compare_to: uuid.UUID | None = None,
) -> WorkflowVersionDiffResponse:
    workflow = await get_workflow_for_user(db, workflow_id, current_user.id)

    if workflow is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workflow not found",
        )

    result = await db.execute(
        select(WorkflowVersion).where(
            WorkflowVersion.id == version_id, WorkflowVersion.workflow_id == workflow_id
        )
    )
    version = result.scalar_one_or_none()

    if version is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Version not found",
        )

    is_owner = workflow.owner_id == current_user.id

    def _diff_config(source: Workflow | WorkflowVersion) -> dict[str, Any]:
        """Build the comparable config, masking the webhook secret for collaborators.

        Both sides are masked identically, so a hidden secret never shows up as a
        phantom change in the diff.
        """
        return {
            "auth_type": source.auth_type,
            "auth_header_key": source.auth_header_key,
            "auth_header_value": source.auth_header_value if is_owner else None,
            "webhook_body_mode": source.webhook_body_mode,
            "cache_ttl_seconds": source.cache_ttl_seconds,
            "rate_limit_requests": source.rate_limit_requests,
            "rate_limit_window_seconds": source.rate_limit_window_seconds,
        }

    if compare_to:
        compare_result = await db.execute(
            select(WorkflowVersion).where(
                WorkflowVersion.id == compare_to,
                WorkflowVersion.workflow_id == workflow_id,
            )
        )
        compare_version = compare_result.scalar_one_or_none()
        if compare_version is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Compare version not found",
            )
        old_nodes = compare_version.nodes
        old_edges = compare_version.edges
        old_config = _diff_config(compare_version)
        compared_to_version_id = str(compare_version.id)
        compared_to_version_number = compare_version.version_number
        new_nodes = version.nodes
        new_edges = version.edges
        new_config = _diff_config(version)
    else:
        old_nodes = version.nodes
        old_edges = version.edges
        old_config = _diff_config(version)
        compared_to_version_id = None
        compared_to_version_number = None
        new_nodes = workflow.nodes
        new_edges = workflow.edges
        new_config = _diff_config(workflow)

    diff = calculate_workflow_diff(
        old_nodes=old_nodes,
        old_edges=old_edges,
        old_config=old_config,
        new_nodes=new_nodes,
        new_edges=new_edges,
        new_config=new_config,
        version_id=str(version.id),
        version_number=version.version_number,
        compared_to_version_id=compared_to_version_id,
        compared_to_version_number=compared_to_version_number,
    )

    return diff


@router.post("/{workflow_id}/versions/{version_id}/revert", response_model=WorkflowResponse)
async def revert_workflow_to_version(
    workflow_id: uuid.UUID,
    version_id: uuid.UUID,
    revert_data: RevertVersionRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> WorkflowResponse:
    workflow = await get_workflow_for_user(db, workflow_id, current_user.id)

    if workflow is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workflow not found",
        )

    if workflow.owner_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the owner can revert this workflow",
        )

    result = await db.execute(
        select(WorkflowVersion).where(
            WorkflowVersion.id == version_id, WorkflowVersion.workflow_id == workflow_id
        )
    )
    version = result.scalar_one_or_none()

    if version is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Version not found",
        )

    if not revert_data.confirm:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Revert confirmation required",
        )

    # A version's per-record checklists are older than the stored ones, which stay.
    reverted_nodes = keep_stored_record_data(
        _sanitize_invalid_unicode(version.nodes), workflow.nodes
    )
    reverted_edges = _sanitize_invalid_unicode(version.edges)
    if getattr(workflow, "kind", None) == "dashboard_widget":
        blocked_error = dashboard_widget_blocked_nodes_error(reverted_nodes)
        if blocked_error is not None:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=blocked_error)

    # A revert is a save: keep the state it replaces in Edit History, so the work on the
    # canvas before the revert can be restored like any other version.
    before = WorkflowSnapshot.capture(workflow)
    restored = WorkflowSnapshot(
        nodes=reverted_nodes,
        edges=reverted_edges,
        auth_type=version.auth_type,
        auth_header_key=version.auth_header_key,
        auth_header_value=version.auth_header_value,
        webhook_body_mode=version.webhook_body_mode,
        cache_ttl_seconds=version.cache_ttl_seconds,
        rate_limit_requests=version.rate_limit_requests,
        rate_limit_window_seconds=version.rate_limit_window_seconds,
    )
    if before != restored:
        await add_workflow_version(db, workflow, before, current_user.id)
    renamed = version.name != workflow.name
    described = version.description != workflow.description

    workflow.name = version.name
    workflow.description = version.description
    workflow.nodes = reverted_nodes
    workflow.edges = reverted_edges
    workflow.auth_type = version.auth_type
    workflow.auth_header_key = version.auth_header_key
    workflow.auth_header_value = version.auth_header_value
    workflow.webhook_body_mode = version.webhook_body_mode
    workflow.cache_ttl_seconds = version.cache_ttl_seconds
    workflow.rate_limit_requests = version.rate_limit_requests
    workflow.rate_limit_window_seconds = version.rate_limit_window_seconds
    await sync_dashboard_widget(
        db,
        workflow,
        renamed=renamed,
        described=described,
        graph_changed=(before.nodes, before.edges) != (reverted_nodes, reverted_edges),
    )

    await queue_collab_saved(db, workflow.id, current_user.id, session=None, state_hash=None)
    await db.flush()
    await db.commit()
    await db.refresh(workflow)
    await announce_workflow_saved(workflow, current_user.id, publish=publish_event)

    audit(
        action="workflow.version_revert",
        actor=current_user,
        target_type="workflow",
        target_id=workflow.id,
        target_name=workflow.name,
        version_id=version_id,
    )
    return _build_workflow_response(workflow, current_user.id)


@router.delete("/{workflow_id}/versions", status_code=status.HTTP_204_NO_CONTENT)
async def clear_workflow_versions(
    workflow_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    workflow = await get_workflow_for_user(db, workflow_id, current_user.id)

    if workflow is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workflow not found",
        )

    if workflow.owner_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the owner can clear version history",
        )

    await clear_past_versions(db, workflow_id)
    await db.commit()


@router.get("/{workflow_id}/shares", response_model=list[WorkflowShareResponse])
async def list_workflow_shares(
    workflow_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[WorkflowShareResponse]:
    workflow = await get_workflow_for_user(db, workflow_id, current_user.id)
    if workflow is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workflow not found",
        )
    if workflow.owner_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only owner can list shares",
        )

    result = await db.execute(
        select(WorkflowShare, User)
        .join(User, User.id == WorkflowShare.user_id)
        .where(
            WorkflowShare.workflow_id == workflow_id,
            WorkflowShare.is_explicit_share.is_(True),
        )
        .order_by(User.email.asc())
    )
    shares = []
    for share, user in result.all():
        shares.append(
            WorkflowShareResponse(
                id=share.id,
                user_id=user.id,
                email=user.email,
                name=user.name,
                mcp_enabled=share.mcp_enabled,
                folder_id=share.folder_id,
                permission=share.permission,
                shared_at=share.created_at,
            )
        )
    return shares


@router.post("/{workflow_id}/shares", response_model=WorkflowShareResponse)
async def create_workflow_share(
    workflow_id: uuid.UUID,
    share_data: WorkflowShareRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> WorkflowShareResponse:
    workflow = await get_workflow_for_user(db, workflow_id, current_user.id)
    if workflow is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workflow not found",
        )
    if workflow.owner_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only owner can add shares",
        )

    target_user = await find_user_by_email(db, share_data.email)
    if target_user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )

    if target_user.id == workflow.owner_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot share with owner",
        )

    share_result = await db.execute(
        select(WorkflowShare).where(
            WorkflowShare.workflow_id == workflow.id,
            WorkflowShare.user_id == target_user.id,
        )
    )
    share = share_result.scalar_one_or_none()
    if share is None:
        share = WorkflowShare(
            workflow_id=workflow.id, user_id=target_user.id, permission=share_data.permission
        )
        db.add(share)
        await db.flush()
        await db.refresh(share)
        audit(
            action="workflow.share_add",
            actor=current_user,
            target_type="workflow",
            target_id=workflow.id,
            target_name=workflow.name,
            grantee_id=target_user.id,
            grantee_email=target_user.email,
            permission=share.permission,
        )
    elif not share.is_explicit_share:
        # A row already exists only because this user filed the workflow into a personal
        # folder while reaching it through a team share. An explicit invite now turns that
        # into a real grant, same as if no row had existed.
        share.is_explicit_share = True
        share.permission = share_data.permission
        await db.flush()
        await db.refresh(share)
        audit(
            action="workflow.share_add",
            actor=current_user,
            target_type="workflow",
            target_id=workflow.id,
            target_name=workflow.name,
            grantee_id=target_user.id,
            grantee_email=target_user.email,
            permission=share.permission,
        )
    elif share.permission != share_data.permission:
        previous_permission = share.permission
        share.permission = share_data.permission
        await db.flush()
        await db.refresh(share)
        audit(
            action="workflow.share_update",
            actor=current_user,
            target_type="workflow",
            target_id=workflow.id,
            target_name=workflow.name,
            grantee_id=target_user.id,
            grantee_email=target_user.email,
            permission=share.permission,
            previous_permission=previous_permission,
        )

    return WorkflowShareResponse(
        id=share.id,
        user_id=target_user.id,
        email=target_user.email,
        name=target_user.name,
        permission=share.permission,
        shared_at=share.created_at,
    )


async def _stop_alerts_without_access(db: AsyncSession, workflow: Workflow, actor: User) -> None:
    for alert in await disable_alerts_without_access(db, workflow):
        audit(
            action="alert.disable_on_access_revoke",
            actor=actor,
            target_type="alert",
            target_id=alert.id,
            target_name=alert.name,
            workflow_id=workflow.id,
            alert_owner_id=alert.owner_id,
        )


@router.delete("/{workflow_id}/shares/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_workflow_share(
    workflow_id: uuid.UUID,
    user_id: uuid.UUID,
    stop_alerts: Annotated[bool, Query()] = True,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    workflow = await get_workflow_for_user(db, workflow_id, current_user.id)
    if workflow is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workflow not found",
        )
    if workflow.owner_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only owner can remove shares",
        )

    result = await db.execute(
        select(WorkflowShare).where(
            WorkflowShare.workflow_id == workflow_id, WorkflowShare.user_id == user_id
        )
    )
    share = result.scalar_one_or_none()
    if share is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Share not found",
        )

    audit(
        action="workflow.share_remove",
        actor=current_user,
        target_type="workflow",
        target_id=workflow_id,
        target_name=workflow.name,
        grantee_id=user_id,
    )
    await db.delete(share)
    await db.flush()
    await revoke_execution_tokens_without_access(db, workflow)
    if stop_alerts:
        await _stop_alerts_without_access(db, workflow, current_user)
    await db.commit()


@router.get("/{workflow_id}/team-shares", response_model=list[WorkflowTeamShareResponse])
async def list_workflow_team_shares(
    workflow_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[WorkflowTeamShareResponse]:
    workflow = await get_workflow_for_user(db, workflow_id, current_user.id)
    if workflow is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workflow not found",
        )
    if workflow.owner_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only owner can list team shares",
        )
    result = await db.execute(
        select(WorkflowTeamShare, Team)
        .join(Team, Team.id == WorkflowTeamShare.team_id)
        .where(WorkflowTeamShare.workflow_id == workflow_id)
        .order_by(Team.name.asc())
    )
    return [
        WorkflowTeamShareResponse(
            id=share.id,
            team_id=team.id,
            team_name=team.name,
            permission=share.permission,
            shared_at=share.created_at,
        )
        for share, team in result.all()
    ]


@router.post("/{workflow_id}/team-shares", response_model=WorkflowTeamShareResponse)
async def create_workflow_team_share(
    workflow_id: uuid.UUID,
    payload: WorkflowTeamShareRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> WorkflowTeamShareResponse:
    workflow = await get_workflow_for_user(db, workflow_id, current_user.id)
    if workflow is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workflow not found",
        )
    if workflow.owner_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only owner can add team shares",
        )
    team_result = await db.execute(
        select(Team)
        .join(TeamMember, TeamMember.team_id == Team.id)
        .where(Team.id == payload.team_id, TeamMember.user_id == current_user.id)
    )
    team = team_result.scalar_one_or_none()
    if not team:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Team not found or you are not a member",
        )
    existing = await db.execute(
        select(WorkflowTeamShare).where(
            WorkflowTeamShare.workflow_id == workflow_id,
            WorkflowTeamShare.team_id == payload.team_id,
        )
    )
    share = existing.scalar_one_or_none()
    if share:
        if share.permission != payload.permission:
            previous_permission = share.permission
            share.permission = payload.permission
            await db.flush()
            await db.refresh(share)
            await db.commit()
            audit(
                action="workflow.team_share_update",
                actor=current_user,
                target_type="workflow",
                target_id=workflow_id,
                target_name=workflow.name,
                team_id=team.id,
                team_name=team.name,
                permission=share.permission,
                previous_permission=previous_permission,
            )
        return WorkflowTeamShareResponse(
            id=share.id,
            team_id=team.id,
            team_name=team.name,
            permission=share.permission,
            shared_at=share.created_at,
        )
    share = WorkflowTeamShare(
        workflow_id=workflow_id, team_id=payload.team_id, permission=payload.permission
    )
    db.add(share)
    await db.flush()
    await db.refresh(share)
    await db.commit()
    audit(
        action="workflow.team_share_add",
        actor=current_user,
        target_type="workflow",
        target_id=workflow_id,
        target_name=workflow.name,
        team_id=team.id,
        team_name=team.name,
        permission=share.permission,
    )
    return WorkflowTeamShareResponse(
        id=share.id,
        team_id=team.id,
        team_name=team.name,
        permission=share.permission,
        shared_at=share.created_at,
    )


@router.delete("/{workflow_id}/team-shares/{team_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_workflow_team_share(
    workflow_id: uuid.UUID,
    team_id: uuid.UUID,
    stop_alerts: Annotated[bool, Query()] = True,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    workflow = await get_workflow_for_user(db, workflow_id, current_user.id)
    if workflow is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workflow not found",
        )
    if workflow.owner_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only owner can remove team shares",
        )
    result = await db.execute(
        select(WorkflowTeamShare).where(
            WorkflowTeamShare.workflow_id == workflow_id,
            WorkflowTeamShare.team_id == team_id,
        )
    )
    share = result.scalar_one_or_none()
    if share is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Team share not found",
        )
    audit(
        action="workflow.team_share_remove",
        actor=current_user,
        target_type="workflow",
        target_id=workflow_id,
        target_name=workflow.name,
        team_id=team_id,
    )
    await db.delete(share)
    await db.flush()
    await revoke_execution_tokens_without_access(db, workflow)
    if stop_alerts:
        await _stop_alerts_without_access(db, workflow, current_user)
    await db.commit()


async def get_credentials_context(
    db: AsyncSession, user_id: uuid.UUID, include_shared: bool = True
) -> dict[str, str]:
    from app.db.models import CredentialShare, CredentialTeamShare, TeamMember

    owned_result = await db.execute(select(Credential).where(Credential.owner_id == user_id))
    owned_credentials = owned_result.scalars().all()

    shared_credentials = []
    team_shared_credentials = []
    if include_shared:
        shared_result = await db.execute(
            select(Credential)
            .join(CredentialShare, CredentialShare.credential_id == Credential.id)
            .where(CredentialShare.user_id == user_id)
        )
        shared_credentials = shared_result.scalars().all()

        team_shared_result = await db.execute(
            select(Credential)
            .join(CredentialTeamShare, CredentialTeamShare.credential_id == Credential.id)
            .join(TeamMember, TeamMember.team_id == CredentialTeamShare.team_id)
            .where(TeamMember.user_id == user_id)
        )
        team_shared_credentials = team_shared_result.scalars().all()

    all_credentials = []
    seen_ids: set[uuid.UUID] = set()
    for cred in [*owned_credentials, *shared_credentials, *team_shared_credentials]:
        if cred.id in seen_ids:
            continue
        seen_ids.add(cred.id)
        all_credentials.append(cred)

    context = CredentialsContext()
    for cred in all_credentials:
        try:
            value = await credential_context_value(cred, decrypt_config(cred.encrypted_config))
        except CredentialUnavailableError as exc:
            context.unavailable[cred.name] = str(exc)
            continue
        except Exception:
            continue
        if value is not None:
            context[cred.name] = value
    return context


@router.post("/{workflow_id}/execution-tokens", response_model=ExecutionTokenResponse)
async def create_execution_token_endpoint(
    workflow_id: uuid.UUID,
    body: ExecutionTokenCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ExecutionTokenResponse:
    result = await db.execute(select(Workflow).where(Workflow.id == workflow_id))
    workflow = result.scalar_one_or_none()
    if workflow is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow not found")
    if not await user_has_workflow_access(db, workflow, current_user.id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow not found")
    token_str, jti, expires_at = create_workflow_execution_token(
        current_user.id, workflow_id, body.ttl_seconds
    )
    row = WorkflowExecutionToken(
        jti=jti,
        token=token_str,
        user_id=current_user.id,
        workflow_id=workflow_id,
        expires_at=expires_at,
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    audit(
        action="workflow.execution_token_create",
        actor=current_user,
        target_type="workflow",
        target_id=workflow_id,
        target_name=workflow.name,
        jti=jti,
        expires_at=expires_at,
    )
    return ExecutionTokenResponse.model_validate(row)


@router.get("/{workflow_id}/execution-tokens", response_model=list[ExecutionTokenListItem])
async def list_execution_tokens_endpoint(
    workflow_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[ExecutionTokenListItem]:
    """List execution tokens as metadata only; the token value is returned once, at creation.

    The workflow owner can see every token minted against their workflow, since the owner is
    the one able to revoke a collaborator's access. A non-owner collaborator sees only the
    tokens they minted themselves.
    """
    workflow = await get_workflow_for_user(db, workflow_id, current_user.id)
    if workflow is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow not found")

    conditions = [WorkflowExecutionToken.workflow_id == workflow_id]
    if workflow.owner_id != current_user.id:
        conditions.append(WorkflowExecutionToken.user_id == current_user.id)

    result = await db.execute(
        select(WorkflowExecutionToken, User)
        .join(User, User.id == WorkflowExecutionToken.user_id)
        .where(*conditions)
        .order_by(WorkflowExecutionToken.created_at.desc())
    )
    return [
        ExecutionTokenListItem(
            id=token.id,
            creator_id=token.user_id,
            creator_email=creator.email,
            expires_at=token.expires_at,
            created_at=token.created_at,
            revoked=token.revoked,
        )
        for token, creator in result.all()
    ]


@router.delete(
    "/{workflow_id}/execution-tokens/{token_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def revoke_execution_token_endpoint(
    workflow_id: uuid.UUID,
    token_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Revoke an execution token.

    The workflow owner may revoke any token minted against their workflow. A non-owner
    collaborator may revoke only a token they minted themselves.
    """
    workflow = await get_workflow_for_user(db, workflow_id, current_user.id)
    if workflow is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow not found")

    conditions = [
        WorkflowExecutionToken.id == token_id,
        WorkflowExecutionToken.workflow_id == workflow_id,
    ]
    if workflow.owner_id != current_user.id:
        conditions.append(WorkflowExecutionToken.user_id == current_user.id)

    result = await db.execute(select(WorkflowExecutionToken).where(*conditions))
    row = result.scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Token not found")
    row.revoked = True
    await db.commit()
    audit(
        action="workflow.execution_token_revoke",
        actor=current_user,
        target_type="workflow",
        target_id=workflow_id,
        jti=row.jti,
        token_owner_id=row.user_id,
    )


async def _resolve_execution_token_actor(db: AsyncSession, payload: dict) -> User:
    """Return the user a scoped execution token was minted by.

    A collaborator can mint a token for a workflow shared with them, so the run has to be
    attributed to them. Falling through to ``None`` here would hand the run the owner's
    credentials. A token whose user no longer exists is rejected rather than downgraded.
    """
    sub = payload.get("sub")
    actor = None
    if sub:
        try:
            actor_id = uuid.UUID(sub)
        except ValueError:
            actor = None
        else:
            actor_result = await db.execute(select(User).where(User.id == actor_id))
            actor = actor_result.scalar_one_or_none()
    if actor is None or not actor.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Execution token subject is no longer valid",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return actor


async def validate_workflow_auth(
    workflow: Workflow,
    request: Request,
    current_user: User | None,
    db: AsyncSession,
) -> User | None:
    """Authorize the request and return the user the run should execute as.

    Returning the actor matters: a caller with no session falls back to the workflow
    owner's credential and global-variable context. A scoped execution token names its
    minter in ``sub``, so the run must be attributed to that user rather than silently
    borrowing the owner's context (GHSA-5939-m9jm-7gf5).
    """
    if workflow.auth_type == WorkflowAuthType.anonymous:
        return current_user

    if workflow.auth_type == WorkflowAuthType.jwt:
        if current_user is None:
            auth_header = request.headers.get("Authorization", "")
            if auth_header.startswith("Bearer "):
                raw_token = auth_header[7:]
                payload = decode_token(raw_token)
                if payload and payload.get("scope") == "workflow:execute":
                    jti_str = payload.get("jti")
                    wid_str = payload.get("wid")
                    if jti_str and wid_str == str(workflow.id):
                        try:
                            jti = uuid.UUID(jti_str)
                        except ValueError:
                            pass
                        else:
                            token_result = await db.execute(
                                select(WorkflowExecutionToken).where(
                                    WorkflowExecutionToken.jti == jti,
                                    WorkflowExecutionToken.revoked.is_(False),
                                )
                            )
                            if token_result.scalar_one_or_none() is not None:
                                actor = await _resolve_execution_token_actor(db, payload)
                                if await user_has_workflow_access(db, workflow, actor.id):
                                    return actor
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="JWT authentication required",
                headers={"WWW-Authenticate": "Bearer"},
            )
        if not await user_has_workflow_access(db, workflow, current_user.id):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Workflow not found",
            )
        return current_user

    if workflow.auth_type == WorkflowAuthType.header_auth:
        if current_user is not None and await user_has_workflow_access(
            db, workflow, current_user.id
        ):
            return current_user

        if not workflow.auth_header_key or not workflow.auth_header_value:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication required",
            )

        header_value = request.headers.get(workflow.auth_header_key)
        if not header_value or not hmac.compare_digest(
            header_value.encode(), workflow.auth_header_value.encode()
        ):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or missing authentication header",
            )
        return current_user

    return current_user


async def _add_referenced_workflow_to_cache(
    db: AsyncSession,
    target_id: str,
    collected: dict[str, dict],
    actor_user_id: uuid.UUID | None,
) -> None:
    if not target_id or target_id in collected:
        return

    try:
        target_uuid = uuid.UUID(target_id)
    except ValueError:
        return

    result = await db.execute(select(Workflow).where(Workflow.id == target_uuid))
    target_workflow = result.scalar_one_or_none()
    if not target_workflow or not target_workflow.nodes:
        return

    if actor_user_id is not None and not await user_has_workflow_access(
        db,
        target_workflow,
        actor_user_id,
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Referenced workflow access denied",
        )

    input_fields = extract_input_fields_from_workflow(target_workflow)
    collected[target_id] = {
        "nodes": target_workflow.nodes,
        "edges": target_workflow.edges,
        "name": target_workflow.name or "",
        "input_fields": [f.model_dump(by_alias=True) for f in input_fields],
    }
    await collect_referenced_workflows(
        db,
        target_workflow.nodes,
        collected,
        actor_user_id=actor_user_id,
    )


async def collect_referenced_workflows(
    db: AsyncSession,
    nodes: list[dict],
    collected: dict[str, dict] | None = None,
    actor_user_id: uuid.UUID | None = None,
) -> dict[str, dict]:
    if collected is None:
        collected = {}

    for node in nodes:
        if node.get("type") == "execute":
            target_id = node.get("data", {}).get("executeWorkflowId", "")
            await _add_referenced_workflow_to_cache(db, target_id, collected, actor_user_id)

        if node.get("type") == "agent":
            for target_id in node.get("data", {}).get("subWorkflowIds") or []:
                await _add_referenced_workflow_to_cache(db, target_id, collected, actor_user_id)

    return collected


@router.get("/grist/columns")
async def get_grist_columns(
    doc_id: str,
    table_id: str,
    credential_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    """Fetch Grist table columns using an accessible Grist credential."""
    from app.services.grist_pool import get_grist_client

    credential = await get_accessible_credential(db, credential_id, current_user.id)
    if not credential or credential.type != CredentialType.grist:
        raise HTTPException(status_code=404, detail="Grist credential not found")

    try:
        config = decrypt_config(credential.encrypted_config)
        server_url = config.get("server_url", "").rstrip("/")
        api_key = config.get("api_key", "")

        if not server_url or not api_key:
            raise HTTPException(status_code=400, detail="Invalid Grist configuration")

        client = get_grist_client(server_url, api_key)
        doc_path = encode_path_segment(doc_id)
        table_path = encode_path_segment(table_id)
        response = client.get(f"/api/docs/{doc_path}/tables/{table_path}/columns")
        response.raise_for_status()

        data = response.json()
        columns = data.get("columns", [])

        formatted_columns = [
            {
                "id": str(col.get("id", "")),
                "name": col.get("fields", {}).get("label", ""),
                "type": col.get("fields", {}).get("type", col.get("type", "Text")),
            }
            for col in columns
        ]

        return JSONResponse({"columns": formatted_columns})
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)) from e


@dataclass(frozen=True)
class ParsedExecuteRequest:
    """Parsed payload and flags from a workflow execute request."""

    raw_body: object
    test_run: bool
    trigger_source: str
    simple_response: bool
    pinned_outputs: dict[str, Any] | None = None


async def parse_execute_request(request: Request) -> ParsedExecuteRequest:
    """Parse inputs, test_run, trigger_source, and optional ephemeral pinned_outputs."""
    raw_body: object = {}
    test_run = _coerce_bool(request.query_params.get("test_run"))
    trigger_source = str(request.query_params.get("trigger_source") or "").strip() or None
    simple_response = _coerce_bool(request.headers.get("x-simple-response", "true"), default=True)
    envelope_header = request.headers.get("x-heym-execute-envelope") == "1"
    pinned_outputs: dict[str, Any] | None = None
    if not trigger_source:
        trigger_source = str(request.headers.get("x-trigger-source") or "").strip() or None
    try:
        body_bytes = await request.body()
        if body_bytes:
            raw_body = json.loads(body_bytes.decode("utf-8"))
            if isinstance(raw_body, dict) and ("inputs" in raw_body or envelope_header):
                test_run = _coerce_bool(raw_body.get("test_run", test_run))
                body_trigger_source = str(raw_body.get("trigger_source") or "").strip()
                if body_trigger_source:
                    trigger_source = body_trigger_source
                raw_pinned = raw_body.get("pinned_outputs")
                if isinstance(raw_pinned, dict):
                    valid_pins = {k: v for k, v in raw_pinned.items() if isinstance(k, str)}
                    if valid_pins:
                        pinned_outputs = valid_pins
                raw_body = raw_body.get("inputs", {})
    except (json.JSONDecodeError, UnicodeDecodeError):
        raw_body = _form_body(request, body_bytes)
    return ParsedExecuteRequest(
        raw_body=raw_body,
        test_run=test_run,
        trigger_source=trigger_source or "API",
        simple_response=simple_response,
        pinned_outputs=pinned_outputs,
    )


async def parse_execute_body(request: Request) -> tuple[object, bool, str | None, bool]:
    parsed = await parse_execute_request(request)
    return parsed.raw_body, parsed.test_run, parsed.trigger_source, parsed.simple_response


def _form_body(request: Request, body: bytes) -> object:
    """A form-encoded webhook body as a dict of its fields, else `{}` as before.

    Twilio, Slack slash commands, Mailgun and PayPal post `application/x-www-form-urlencoded`.
    JSON is tried first, since `curl -d '{...}'` sends JSON under that same content type.
    A field sent once is a string, a repeated field a list.
    """
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type != "application/x-www-form-urlencoded":
        return {}
    fields = parse_qs(body.decode("utf-8", errors="replace"), keep_blank_values=True)
    return {key: values[0] if len(values) == 1 else values for key, values in fields.items()}


#: The verbs a workflow's execute endpoint can be configured to accept.
ALLOWED_WORKFLOW_HTTP_METHODS: frozenset[str] = frozenset({"GET", "POST", "PUT", "DELETE"})


def enforce_workflow_http_method(workflow: Workflow, request: Request, test_run: bool) -> None:
    """Reject a verb the workflow is not configured for.

    The editor's own test runs are exempt (see ``_editor_test_run``): its Run button and the
    debug panel always POST, and a workflow set to GET would otherwise be untestable from
    inside the product.
    """
    if test_run:
        return
    configured = (getattr(workflow, "http_method", None) or "POST").upper()
    if request.method.upper() != configured:
        raise HTTPException(
            status_code=status.HTTP_405_METHOD_NOT_ALLOWED,
            detail=f"This workflow accepts {configured} requests only",
            headers={"Allow": configured},
        )


async def _editor_test_run(
    db: AsyncSession, workflow: Workflow, session_user: User | None, requested: bool
) -> bool:
    """Whether a request that asks for a test run is the editor's own.

    ``test_run`` is read from the request, so any caller can send it. A test run skips the
    rate limit, the response cache and the HTTP method check, and uses pinned node outputs in
    place of live ones. Only a signed-in session that can open the workflow gets one; any
    other caller runs as a production call.
    """
    if not requested or session_user is None:
        return False
    return await user_has_workflow_access(db, workflow, session_user.id)


@router.post("/{workflow_id}/execute", response_model=WorkflowExecuteResponse)
@router.get("/{workflow_id}/execute", response_model=WorkflowExecuteResponse)
@router.put("/{workflow_id}/execute", response_model=WorkflowExecuteResponse)
@router.delete("/{workflow_id}/execute", response_model=WorkflowExecuteResponse)
async def execute_workflow_endpoint(
    workflow_id: uuid.UUID,
    request: Request,
    background_tasks: BackgroundTasks = None,
    current_user: User | None = Depends(get_execution_caller),
    db: AsyncSession = Depends(get_db),
) -> WorkflowExecuteResponse:
    raw_body, test_run, trigger_source, simple_response = await parse_execute_body(request)

    result = await db.execute(select(Workflow).where(Workflow.id == workflow_id))
    workflow = result.scalar_one_or_none()

    if workflow is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workflow not found",
        )

    session_user = current_user
    current_user = await validate_workflow_auth(workflow, request, current_user, db)
    started_by_user_id = current_user.id if current_user else None
    test_run = await _editor_test_run(db, workflow, session_user, test_run)
    enforce_workflow_http_method(workflow, request, test_run)

    enriched_inputs = {
        "headers": _sanitize_headers(dict(request.headers), _webhook_secret_names(workflow)),
        "query": dict(request.query_params),
        "body": raw_body,
    }
    if test_run and workflow.kind != "dashboard_widget":
        enriched_inputs.update(actor_inputs(session_user))

    client_ip = get_client_ip(request)
    workflow_id_str = str(workflow.id)

    if not test_run:
        if (
            workflow.rate_limit_requests
            and workflow.rate_limit_window_seconds
            and workflow.rate_limit_requests > 0
            and workflow.rate_limit_window_seconds > 0
        ):
            is_allowed, remaining, retry_after = rate_limiter.is_allowed(
                workflow_id_str,
                client_ip,
                workflow.rate_limit_requests,
                workflow.rate_limit_window_seconds,
            )
            if not is_allowed:
                history_entry = ExecutionHistory(
                    workflow_id=workflow.id,
                    inputs=enriched_inputs,
                    outputs={"error": "Rate limit exceeded"},
                    node_results=[],
                    status="rate_limited",
                    execution_time_ms=0,
                    trigger_source=trigger_source,
                    executed_by_user_id=started_by_user_id,
                )
                db.add(history_entry)
                await upsert_workflow_analytics_snapshot(
                    db,
                    workflow_id=workflow.id,
                    owner_id=workflow.owner_id,
                    workflow_name_snapshot=workflow.name,
                    status="rate_limited",
                    execution_time_ms=0.0,
                )
                await db.commit()

                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Rate limit exceeded",
                    headers={
                        "X-RateLimit-Limit": str(workflow.rate_limit_requests),
                        "X-RateLimit-Remaining": str(remaining),
                        "X-RateLimit-Reset": str(workflow.rate_limit_window_seconds),
                        "Retry-After": str(retry_after),
                    },
                )

        if workflow.cache_ttl_seconds and workflow.cache_ttl_seconds > 0:
            cache_hit, cached_response = await response_cache.get(
                db, workflow_id_str, raw_body, dict(request.query_params)
            )
            if cache_hit:
                history_entry = ExecutionHistory(
                    workflow_id=workflow.id,
                    inputs=enriched_inputs,
                    outputs=cached_response["outputs"],
                    node_results=[],
                    status="cached",
                    execution_time_ms=0,
                    trigger_source=trigger_source,
                    executed_by_user_id=started_by_user_id,
                )
                db.add(history_entry)
                await upsert_workflow_analytics_snapshot(
                    db,
                    workflow_id=workflow.id,
                    owner_id=workflow.owner_id,
                    workflow_name_snapshot=workflow.name,
                    status="cached",
                    execution_time_ms=0.0,
                )
                await db.flush()

                if simple_response:
                    html_node_id = find_sole_html_terminal(workflow.nodes, workflow.edges)
                    if html_node_id:
                        html_response = build_html_response(
                            None,
                            html_node_id,
                            outputs=cached_response.get("outputs"),
                            html_terminal=cached_response.get("html_terminal"),
                        )
                        if html_response is not None:
                            return html_response
                    return JSONResponse(content=cached_response["outputs"])
                return WorkflowExecuteResponse(
                    workflow_id=workflow.id,
                    status="cached",
                    outputs=cached_response["outputs"],
                    execution_time_ms=0,
                    execution_history_id=history_entry.id,
                )

    if not workflow.nodes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Workflow has no nodes",
        )

    upload_node = file_intake_service.find_file_upload_trigger(workflow.nodes)
    if upload_node is not None:
        minter_id = current_user.id if current_user else workflow.owner_id
        slot, token = await file_intake_service.mint_slot(
            db,
            workflow_id=workflow.id,
            node=upload_node,
            created_by_user_id=minter_id,
            mint_source=file_intake_service.mint_source_for(trigger_source, "http"),
        )
        await file_intake_service.write_audit(
            db,
            event="minted",
            slot_id=slot.id,
            workflow_id=workflow.id,
            client_ip=client_ip,
            user_agent=request.headers.get("user-agent"),
        )
        await db.commit()
        mint_payload = file_intake_service.build_mint_payload(
            base_url=build_public_base_url(request),
            token=token,
            expires_at_iso=slot.expires_at.isoformat(),
            max_size_bytes=slot.max_size_bytes,
            allowed_mime=slot.allowed_mime,
            slot_id=str(slot.id),
        )
        if simple_response:
            return JSONResponse(content=mint_payload)
        return WorkflowExecuteResponse(
            workflow_id=workflow.id,
            status="awaiting_file_upload",
            outputs=mint_payload,
            execution_time_ms=0,
            execution_history_id=None,
        )

    workflow_cache = await collect_referenced_workflows(
        db, workflow.nodes, actor_user_id=current_user.id if current_user else workflow.owner_id
    )

    credentials_owner_id = current_user.id if current_user else workflow.owner_id
    credentials_context = await get_credentials_context(db, credentials_owner_id)
    trace_user_id = current_user.id if current_user else workflow.owner_id
    global_variables_context = await get_global_variables_context(db, credentials_owner_id)

    execution_id = uuid.uuid4()
    cancel_event = register_execution(
        workflow_id=workflow.id,
        execution_id=execution_id,
        inputs=enriched_inputs,
        trigger_source=trigger_source,
        actor_user_id=credentials_owner_id,
    )
    await db.commit()
    try:
        execution_result = await dispatch_workflow(
            workflow_id=workflow.id,
            nodes=workflow.nodes,
            edges=workflow.edges,
            inputs=enriched_inputs,
            workflow_cache=workflow_cache,
            test_run=test_run,
            trigger_source=trigger_source,
            credentials_owner_id=credentials_owner_id,
            execution_id=execution_id,
            run_in_thread=True,
            credentials_context=credentials_context,
            global_variables_context=global_variables_context,
            trace_user_id=trace_user_id,
            actor_user_id=credentials_owner_id,
            started_by_user_id=started_by_user_id,
            cancel_event=cancel_event,
            timeout_seconds=getattr(workflow, "workflow_timeout_seconds", None),
            concurrency_limit=getattr(workflow, "concurrency_limit", None),
            concurrency_exempt=test_run,
            on_queued="return",
            # Anonymous callers read their run with it; for an encrypted workflow it is the
            # only way back to the outputs without an audited unlock.
            mint_status_token=getattr(workflow, "auth_type", None) == WorkflowAuthType.anonymous
            or bool(getattr(workflow, "encrypt_run_history", False)),
        )
    except WorkflowCancelledError:
        audit_workflow_run(
            workflow_id=workflow.id,
            workflow_name=workflow.name,
            status="cancelled",
            execution_time_ms=0,
            trigger_source=trigger_source,
            execution_id=execution_id,
            actor=RunActor.of(current_user),
            test_run=test_run,
        )
        if not test_run:
            history_entry = ExecutionHistory(
                id=execution_id,
                workflow_id=workflow.id,
                inputs=enriched_inputs,
                outputs={},
                node_results=[],
                status="cancelled",
                execution_time_ms=0,
                trigger_source=trigger_source,
                executed_by_user_id=started_by_user_id,
            )
            db.add(history_entry)
            await upsert_workflow_analytics_snapshot(
                db,
                workflow_id=workflow.id,
                owner_id=workflow.owner_id,
                workflow_name_snapshot=workflow.name,
                status="cancelled",
                execution_time_ms=0.0,
            )
            # Commit before raising so get_db's rollback-on-exception doesn't discard the entry.
            await db.commit()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Execution was cancelled",
        )
    finally:
        clear_active_execution(
            execution_id, handle=getattr(cancel_event, "_execution_handle", None)
        )

    if isinstance(execution_result, workflow_concurrency.Admission):
        if execution_result.kind == "queue_full":
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=workflow_concurrency.QUEUE_FULL_MESSAGE,
            )
        queued = workflow_concurrency.queued_body(
            execution_result, workflow_id=workflow.id, base_url=build_public_base_url(request)
        )
        audit_workflow_run(
            workflow_id=workflow.id,
            workflow_name=workflow.name,
            status="queued",
            execution_time_ms=0,
            trigger_source=trigger_source,
            execution_id=execution_id,
            actor=RunActor.of(current_user),
            test_run=test_run,
        )
        return JSONResponse(
            status_code=status.HTTP_202_ACCEPTED,
            content=queued,
            headers={"Location": queued["status_url"], "Retry-After": "5"},
        )

    audit_workflow_run(
        workflow_id=workflow.id,
        workflow_name=workflow.name,
        status=execution_result.status,
        execution_time_ms=execution_result.execution_time_ms,
        trigger_source=trigger_source,
        execution_id=execution_id,
        actor=RunActor.of(current_user),
        test_run=test_run,
    )

    if needs_local_pending_persist(execution_result):
        if is_codex_pending_execution(execution_result):
            history_entry, _ = await persist_pending_codex_followup_execution(
                db=db,
                workflow=workflow,
                enriched_inputs=enriched_inputs,
                execution_result=execution_result,
                trigger_source=trigger_source,
                credentials_owner_id=credentials_owner_id,
                trace_user_id=trace_user_id,
                public_base_url=build_public_base_url(request),
                history_entry_id=execution_id,
            )
        else:
            history_entry, _ = await persist_pending_hitl_execution(
                db=db,
                workflow=workflow,
                enriched_inputs=enriched_inputs,
                execution_result=execution_result,
                trigger_source=trigger_source,
                credentials_owner_id=credentials_owner_id,
                trace_user_id=trace_user_id,
                public_base_url=build_public_base_url(request),
                history_entry_id=execution_id,
            )
        history_entry.executed_by_user_id = started_by_user_id
        await upsert_workflow_analytics_snapshot(
            db,
            workflow_id=workflow.id,
            owner_id=workflow.owner_id,
            workflow_name_snapshot=workflow.name,
            status=execution_result.status,
            execution_time_ms=execution_result.execution_time_ms,
            started_at=getattr(history_entry, "started_at", None),
        )
        await db.flush()
        if simple_response:
            return JSONResponse(content=execution_result.outputs)
        return WorkflowExecuteResponse(
            workflow_id=execution_result.workflow_id,
            status=execution_result.status,
            outputs=execution_result.outputs,
            node_results=execution_result.node_results,
            execution_time_ms=execution_result.execution_time_ms,
            execution_history_id=history_entry.id,
            highlight=build_highlight_payload(
                execution_result.node_results, workflow.nodes or [], enriched_inputs
            ),
        )

    if (
        not test_run
        and workflow.cache_ttl_seconds
        and workflow.cache_ttl_seconds > 0
        and execution_result.status == "success"
    ):
        cached_payload: dict[str, Any] = {"outputs": execution_result.outputs}
        cached_html_terminal = html_terminal_summary(execution_result)
        if cached_html_terminal is not None:
            cached_payload["html_terminal"] = cached_html_terminal
        await response_cache.set(
            db,
            workflow_id_str,
            raw_body,
            dict(request.query_params),
            cached_payload,
            workflow.cache_ttl_seconds,
        )

    history_entry: ExecutionHistory | None = None
    # An offloaded run wrote its history on the instance that executed it;
    # writing it again here would collide on the execution id.
    already_written = getattr(execution_result, "history_written", False)
    remote_history_id = execution_id if already_written and not test_run else None
    if not test_run and not already_written:
        history_entry = ExecutionHistory(
            id=execution_id,
            workflow_id=workflow.id,
            inputs=enriched_inputs,
            outputs=execution_result.outputs,
            node_results=execution_result.node_results,
            status=execution_result.status,
            execution_time_ms=execution_result.execution_time_ms,
            trigger_source=trigger_source,
            node_analytics_pending=pending_on_first_write(execution_result),
            executed_by_user_id=started_by_user_id,
        )
        db.add(history_entry)
        if not execution_result.allow_downstream_pending:
            await upsert_workflow_analytics_snapshot(
                db,
                workflow_id=workflow.id,
                owner_id=workflow.owner_id,
                workflow_name_snapshot=workflow.name,
                status=execution_result.status,
                execution_time_ms=execution_result.execution_time_ms,
            )
            execution_result.analytics_recorded = True
        await db.flush()
        # The error workflow hook moved to dispatch_workflow, which sees offloaded
        # runs too and is shared with every other trigger.
        if execution_result.allow_downstream_pending:
            if background_tasks is None:
                background_tasks = BackgroundTasks()
            background_tasks.add_task(
                _finalize_allow_downstream_history,
                history_entry_id=history_entry.id,
                workflow_id=workflow.id,
                workflow_name=workflow.name,
                owner_id=workflow.owner_id,
                credentials_owner_id=credentials_owner_id,
                workflow_nodes=copy.deepcopy(workflow.nodes),
                workflow_cache=copy.deepcopy(workflow_cache),
                execution_result=execution_result,
            )
            if simple_response:
                html_node_id = find_sole_html_terminal(workflow.nodes, workflow.edges)
                html_terminal = (
                    getattr(execution_result, "html_terminal", None)
                    if execution_result.status == "success"
                    else None
                )
                html_response = (
                    build_html_response(
                        execution_result.node_results,
                        html_node_id,
                        outputs=execution_result.outputs,
                        html_terminal=html_terminal,
                    )
                    if html_node_id
                    else None
                )
                await db.commit()
                if html_response is not None:
                    html_response.background = background_tasks
                    return html_response
                return JSONResponse(
                    content=execution_result.outputs,
                    background=background_tasks,
                )
            await db.commit()
            return WorkflowExecuteResponse(
                workflow_id=execution_result.workflow_id,
                status=execution_result.status,
                outputs=execution_result.outputs,
                node_results=execution_result.node_results,
                execution_time_ms=execution_result.execution_time_ms,
                execution_history_id=history_entry.id,
                highlight=build_highlight_payload(
                    execution_result.node_results, workflow.nodes or [], enriched_inputs
                ),
            )

        for sub_exec in execution_result.sub_workflow_executions:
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
            sub_exec.history_written = True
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
        credentials_owner_id,
        workflow.nodes,
        workflow_cache,
        execution_result.node_results,
        execution_result.sub_workflow_executions,
    )
    await db.flush()

    if execution_result.status == "error":
        custom_status_code = throw_error_http_status_code(execution_result)

        if custom_status_code:
            if simple_response:
                return JSONResponse(
                    status_code=custom_status_code, content=execution_result.outputs
                )
            payload: dict[str, object] = {
                "workflow_id": str(execution_result.workflow_id),
                "status": execution_result.status,
                "outputs": execution_result.outputs,
                "node_results": execution_result.node_results,
                "execution_time_ms": execution_result.execution_time_ms,
            }
            if history_entry is not None:
                payload["execution_history_id"] = str(history_entry.id)
            elif remote_history_id is not None:
                payload["execution_history_id"] = str(remote_history_id)
            return JSONResponse(
                status_code=custom_status_code,
                content=payload,
            )

    if simple_response:
        html_node_id = find_sole_html_terminal(workflow.nodes, workflow.edges)
        if html_node_id:
            html_terminal = (
                getattr(execution_result, "html_terminal", None)
                if execution_result.status == "success"
                else None
            )
            html_response = build_html_response(
                execution_result.node_results,
                html_node_id,
                outputs=execution_result.outputs,
                html_terminal=html_terminal,
            )
            if html_response is not None:
                return html_response
        return JSONResponse(content=execution_result.outputs)
    return WorkflowExecuteResponse(
        workflow_id=execution_result.workflow_id,
        status=execution_result.status,
        outputs=execution_result.outputs,
        node_results=execution_result.node_results,
        execution_time_ms=execution_result.execution_time_ms,
        execution_history_id=history_entry.id if history_entry is not None else remote_history_id,
        highlight=build_highlight_payload(
            execution_result.node_results, workflow.nodes or [], enriched_inputs
        ),
    )


@router.get(
    "/{workflow_id}/history/{entry_id}",
    response_model=ExecutionHistoryResponse,
)
async def get_workflow_execution_history_entry(
    workflow_id: uuid.UUID,
    entry_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ExecutionHistoryResponse:
    """Get full detail of a single workflow execution history entry."""
    workflow = await get_workflow_for_user(db, workflow_id, current_user.id)
    if workflow is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workflow not found",
        )
    result = await db.execute(
        select(ExecutionHistory).where(
            ExecutionHistory.id == entry_id,
            ExecutionHistory.workflow_id == workflow_id,
        )
    )
    history = result.scalar_one_or_none()
    if history is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Execution history entry not found",
        )
    response = ExecutionHistoryResponse.model_validate(history)
    response.highlight = HighlightPayloadSchema.model_validate(
        build_highlight_payload(
            history.node_results or [], workflow.nodes or [], history.inputs or {}
        )
    )
    return response


@router.get("/{workflow_id}/history/{entry_id}/stream")
async def stream_workflow_execution_history_entry(
    workflow_id: uuid.UUID,
    entry_id: uuid.UUID,
    request: Request,
    unlock: bool = Query(default=False),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    """Stream changes for a single workflow execution history entry.

    An encrypted entry streams its placeholders, or, after the viewer confirmed the unlock
    (``unlock=true``, audited here), its real values.
    """
    workflow = await get_workflow_for_user(db, workflow_id, current_user.id)
    if workflow is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workflow not found",
        )

    initial_result = await db.execute(
        select(ExecutionHistory).where(
            ExecutionHistory.id == entry_id,
            ExecutionHistory.workflow_id == workflow_id,
        )
    )
    initial_history = initial_result.scalar_one_or_none()
    if initial_history is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Execution history entry not found",
        )
    open_encrypted = unlock and bool(initial_history.encrypted)
    if open_encrypted:
        audit(
            action="workflow.live_run_unlock",
            actor=current_user,
            target_type="workflow",
            target_id=workflow.id,
            target_name=workflow.name,
            execution_id=entry_id,
            owned=workflow.owner_id == current_user.id,
            permission=await get_workflow_permission(db, workflow, current_user.id),
            admin=is_instance_admin(current_user),
        )

    async def event_generator():
        last_payload = ""
        keepalive_tick = 0

        while True:
            if await request.is_disconnected():
                break

            async with async_session_maker() as stream_db:
                result = await stream_db.execute(
                    select(ExecutionHistory).where(
                        ExecutionHistory.id == entry_id,
                        ExecutionHistory.workflow_id == workflow_id,
                    )
                )
                history = result.scalar_one_or_none()
                payload = (
                    await open_run_payload_or_placeholders(stream_db, history)
                    if history is not None and open_encrypted
                    else None
                )

            if history is None:
                error_event = {
                    "type": "error",
                    "message": "Execution history entry not found",
                }
                yield f"data: {json.dumps(error_event)}\n\n"
                break

            entry_response = ExecutionHistoryResponse.model_validate(history)
            if payload is not None:
                entry_response = entry_response.model_copy(
                    update={
                        "inputs": payload.inputs,
                        "outputs": payload.outputs,
                        "node_results": [
                            NodeResultSchema.model_validate(item)
                            for item in payload.node_results
                            if isinstance(item, dict)
                        ],
                    }
                )
            entry_response.highlight = HighlightPayloadSchema.model_validate(
                build_highlight_payload(
                    payload.node_results if payload is not None else history.node_results or [],
                    workflow.nodes or [],
                    payload.inputs if payload is not None else history.inputs or {},
                )
            )
            entry_payload = entry_response.model_dump(mode="json")
            serialized_payload = json.dumps(entry_payload, sort_keys=True)
            if serialized_payload != last_payload:
                update_event = {"type": "history_update", "entry": entry_payload}
                yield f"data: {json.dumps(update_event)}\n\n"
                last_payload = serialized_payload
                keepalive_tick = 0

                if history.status != "pending":
                    yield f"data: {json.dumps({'type': 'done'})}\n\n"
                    break
            else:
                keepalive_tick += 1
                if keepalive_tick >= 15:
                    keepalive_tick = 0
                    yield ": keepalive\n\n"

            await asyncio.sleep(1)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/{workflow_id}/history", response_model=HistoryListResponse)
async def get_execution_history(
    workflow_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    limit: Annotated[int, Query(ge=0)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    search: str | None = None,
    trigger_source: str | None = Query(default=None),
    instance_id: str | None = Query(default=None),
    execution_status: str | None = Query(default=None, alias="status"),
    latest_only: bool = False,
) -> HistoryListResponse:
    """List workflow execution history (lightweight, paginated).

    ``latest_only`` is for a status badge: it returns the newest run, ignores ``limit``,
    ``offset`` and ``search``, and is not audited because it opens no history view.
    """
    workflow = await get_workflow_for_user(db, workflow_id, current_user.id)
    if workflow is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workflow not found",
        )
    if latest_only:
        limit, offset, search = 1, 0, None
    status_clause = history_status_clause(ExecutionHistory.status, execution_status)
    total_query = (
        select(func.count())
        .select_from(ExecutionHistory)
        .where(ExecutionHistory.workflow_id == workflow_id)
    )
    if status_clause is not None:
        total_query = total_query.where(status_clause)
    if trigger_source:
        total_query = total_query.where(ExecutionHistory.trigger_source == trigger_source)
    if search:
        pattern = f"%{search}%"
        total_query = total_query.where(
            or_(
                ExecutionHistory.status.ilike(pattern),
                ExecutionHistory.trigger_source.ilike(pattern),
                # jsonb: its text holds the characters, never JSON escapes.
                cast(ExecutionHistory.inputs, String).ilike(pattern),
                cast(ExecutionHistory.outputs, String).ilike(pattern),
                json_text_ilike(ExecutionHistory.node_results, search),
            )
        )
    total_query = apply_instance_filter(total_query, instance_id)
    total_result = await db.execute(total_query)
    total = total_result.scalar() or 0
    history_query = select(ExecutionHistory).where(ExecutionHistory.workflow_id == workflow_id)
    history_query = apply_instance_filter(history_query, instance_id)
    if status_clause is not None:
        history_query = history_query.where(status_clause)
    if trigger_source:
        history_query = history_query.where(ExecutionHistory.trigger_source == trigger_source)
    if search:
        pattern = f"%{search}%"
        history_query = history_query.where(
            or_(
                ExecutionHistory.status.ilike(pattern),
                ExecutionHistory.trigger_source.ilike(pattern),
                # jsonb: its text holds the characters, never JSON escapes.
                cast(ExecutionHistory.inputs, String).ilike(pattern),
                cast(ExecutionHistory.outputs, String).ilike(pattern),
                json_text_ilike(ExecutionHistory.node_results, search),
            )
        )
    history_result = await db.execute(
        history_query.order_by(ExecutionHistory.started_at.desc()).limit(limit).offset(offset)
    )
    history = history_result.scalars().all()
    meta = await workflow_run_meta(db, [h.id for h in history], current_user.id)
    items = [
        ExecutionHistoryListResponse(
            id=h.id,
            workflow_id=h.workflow_id,
            workflow_name=workflow.name,
            run_type="workflow",
            started_at=h.started_at,
            status=h.status,
            execution_time_ms=h.execution_time_ms,
            trigger_source=h.trigger_source,
            recovered=h.recovered,
            encrypted=h.encrypted,
            executed_by_instance_id=h.executed_by_instance_id,
            executed_by_instance_name=h.executed_by_instance_name,
            executed_by_user_id=meta[h.id].user_id if h.id in meta else None,
            executed_by_user_name=meta[h.id].user_name if h.id in meta else None,
            can_delete=meta[h.id].can_delete if h.id in meta else False,
        )
        for h in history
    ]
    if not latest_only:
        audit(
            action="workflow.history_view",
            actor=current_user,
            target_type="workflow",
            target_id=workflow_id,
            target_name=workflow.name,
            owned=workflow.owner_id == current_user.id,
            returned=len(items),
            total=total,
        )
    return HistoryListResponse(total=total, items=items)


@router.delete("/{workflow_id}/history", status_code=status.HTTP_204_NO_CONTENT)
async def clear_execution_history(
    workflow_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    workflow = await get_workflow_for_user(db, workflow_id, current_user.id)

    if workflow is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workflow not found",
        )

    if workflow.owner_id != current_user.id:
        audit(
            action="workflow.history_clear",
            outcome=OUTCOME_DENIED,
            actor=current_user,
            target_type="workflow",
            target_id=workflow.id,
            target_name=workflow.name,
            reason="not_owner",
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the owner can clear history",
        )

    audit(
        action="workflow.history_clear",
        actor=current_user,
        target_type="workflow",
        target_id=workflow_id,
        target_name=workflow.name,
    )
    await db.execute(
        ExecutionHistory.__table__.delete().where(ExecutionHistory.workflow_id == workflow_id)
    )


@router.delete("/{workflow_id}/history/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_workflow_execution_history_entry(
    workflow_id: uuid.UUID,
    entry_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Delete one run of a workflow. Only the owner can, as with clearing the whole history."""
    workflow = await get_workflow_for_user(db, workflow_id, current_user.id)
    if workflow is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workflow not found",
        )
    history = (
        await db.execute(
            select(ExecutionHistory).where(
                ExecutionHistory.id == entry_id,
                ExecutionHistory.workflow_id == workflow_id,
            )
        )
    ).scalar_one_or_none()
    if history is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Execution history entry not found",
        )
    await _delete_workflow_run(db, current_user, workflow, history)


@router.post("/{workflow_id}/execute/stream")
@router.get("/{workflow_id}/execute/stream")
@router.put("/{workflow_id}/execute/stream")
@router.delete("/{workflow_id}/execute/stream")
async def execute_workflow_stream(
    workflow_id: uuid.UUID,
    request: Request,
    current_user: User | None = Depends(get_execution_caller),
    db: AsyncSession = Depends(get_db),
    run_until_node_id: Annotated[
        str | None,
        Query(description="Canvas test run: execute this node and its upstream dependencies"),
    ] = None,
) -> StreamingResponse:
    parsed = await parse_execute_request(request)
    raw_body = parsed.raw_body
    test_run = parsed.test_run
    trigger_source = parsed.trigger_source
    simple_response = parsed.simple_response

    result = await db.execute(select(Workflow).where(Workflow.id == workflow_id))
    workflow = result.scalar_one_or_none()

    if workflow is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workflow not found",
        )

    if run_until_node_id is not None:
        if not test_run:
            raise HTTPException(status_code=400, detail="Partial execution requires a test run")
        if current_user is None or not await user_has_workflow_access(
            db, workflow, current_user.id
        ):
            raise HTTPException(
                status_code=403, detail="Workflow access required for partial execution"
            )

    session_user = current_user
    current_user = await validate_workflow_auth(workflow, request, current_user, db)
    started_by_user_id = current_user.id if current_user else None
    test_run = await _editor_test_run(db, workflow, session_user, test_run)
    ephemeral_pinned_outputs = parsed.pinned_outputs if test_run else None
    enforce_workflow_http_method(workflow, request, test_run)

    if not workflow.sse_enabled and trigger_source not in _INTERNAL_STREAM_TRIGGER_SOURCES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="SSE streaming is disabled for this workflow",
        )

    execution_graph = scope_workflow_run(workflow.nodes, workflow.edges, run_until_node_id)

    enriched_inputs = {
        "headers": _sanitize_headers(dict(request.headers), _webhook_secret_names(workflow)),
        "query": dict(request.query_params),
        "body": raw_body,
    }
    if test_run and workflow.kind != "dashboard_widget":
        enriched_inputs.update(actor_inputs(session_user))

    client_ip = get_client_ip(request)
    workflow_id_str = str(workflow.id)

    if not test_run:
        if (
            workflow.rate_limit_requests
            and workflow.rate_limit_window_seconds
            and workflow.rate_limit_requests > 0
            and workflow.rate_limit_window_seconds > 0
        ):
            is_allowed, remaining, retry_after = rate_limiter.is_allowed(
                workflow_id_str,
                client_ip,
                workflow.rate_limit_requests,
                workflow.rate_limit_window_seconds,
            )
            if not is_allowed:
                history_entry = ExecutionHistory(
                    workflow_id=workflow.id,
                    inputs=enriched_inputs,
                    outputs={"error": "Rate limit exceeded"},
                    node_results=[],
                    status="rate_limited",
                    execution_time_ms=0,
                    executed_by_user_id=started_by_user_id,
                )
                db.add(history_entry)
                await upsert_workflow_analytics_snapshot(
                    db,
                    workflow_id=workflow.id,
                    owner_id=workflow.owner_id,
                    workflow_name_snapshot=workflow.name,
                    status="rate_limited",
                    execution_time_ms=0.0,
                )
                await db.commit()

                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Rate limit exceeded",
                    headers={
                        "X-RateLimit-Limit": str(workflow.rate_limit_requests),
                        "X-RateLimit-Remaining": str(remaining),
                        "X-RateLimit-Reset": str(workflow.rate_limit_window_seconds),
                        "Retry-After": str(retry_after),
                    },
                )

        if workflow.cache_ttl_seconds and workflow.cache_ttl_seconds > 0:
            cache_hit, cached_response = await response_cache.get(
                db, workflow_id_str, raw_body, dict(request.query_params)
            )
            if cache_hit:
                history_entry = ExecutionHistory(
                    workflow_id=workflow.id,
                    inputs=enriched_inputs,
                    outputs=cached_response["outputs"],
                    node_results=[],
                    status="cached",
                    execution_time_ms=0,
                    trigger_source=trigger_source,
                    executed_by_user_id=started_by_user_id,
                )
                db.add(history_entry)
                await upsert_workflow_analytics_snapshot(
                    db,
                    workflow_id=workflow.id,
                    owner_id=workflow.owner_id,
                    workflow_name_snapshot=workflow.name,
                    status="cached",
                    execution_time_ms=0.0,
                )
                await db.flush()

                async def cached_event_generator():
                    event_data = (
                        {"outputs": cached_response["outputs"]}
                        if simple_response
                        else {
                            "type": "execution_complete",
                            "status": "cached",
                            "outputs": cached_response["outputs"],
                            "execution_time_ms": 0,
                        }
                    )
                    yield f"data: {json.dumps(event_data)}\n\n"

                return StreamingResponse(
                    cached_event_generator(),
                    media_type="text/event-stream",
                    headers={
                        "Cache-Control": "no-cache, no-transform",
                        "Connection": "keep-alive",
                        "X-Accel-Buffering": "no",
                    },
                )

    if not execution_graph.nodes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Workflow has no nodes",
        )

    upload_node = file_intake_service.find_file_upload_trigger(execution_graph.nodes)
    # Partial test runs and ephemeral-pinned history re-runs use trigger sample/pinned data.
    # An upload slot would later start a separate production run without this node boundary.
    upload_is_ephemerally_pinned = bool(
        upload_node is not None
        and ephemeral_pinned_outputs
        and upload_node.get("id") in ephemeral_pinned_outputs
    )
    if upload_node is not None and run_until_node_id is None and not upload_is_ephemerally_pinned:
        minter_id = current_user.id if current_user else workflow.owner_id
        slot, token = await file_intake_service.mint_slot(
            db,
            workflow_id=workflow.id,
            node=upload_node,
            created_by_user_id=minter_id,
            mint_source=file_intake_service.mint_source_for(trigger_source, "canvas"),
        )
        await file_intake_service.write_audit(
            db,
            event="minted",
            slot_id=slot.id,
            workflow_id=workflow.id,
            client_ip=client_ip,
            user_agent=request.headers.get("user-agent"),
        )
        await db.commit()
        mint_payload = file_intake_service.build_mint_payload(
            base_url=build_public_base_url(request),
            token=token,
            expires_at_iso=slot.expires_at.isoformat(),
            max_size_bytes=slot.max_size_bytes,
            allowed_mime=slot.allowed_mime,
            slot_id=str(slot.id),
        )

        async def mint_event_generator():
            yield "data: " + json.dumps({"type": "file_upload_required", **mint_payload}) + "\n\n"

        return StreamingResponse(
            mint_event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache, no-transform",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    workflow_cache = await collect_referenced_workflows(
        db,
        execution_graph.nodes,
        actor_user_id=current_user.id if current_user else workflow.owner_id,
    )

    credentials_owner_id = current_user.id if current_user else workflow.owner_id
    credentials_context = await get_credentials_context(db, credentials_owner_id)
    trace_user_id = current_user.id if current_user else workflow.owner_id
    global_variables_context = await get_global_variables_context(db, credentials_owner_id)
    public_base_url = build_public_base_url(request)
    # Read now: finalize_execution audits the run after this request's session is gone.
    run_actor = RunActor.of(current_user)
    run_workflow_name = workflow.name

    execution_id = uuid.uuid4()
    holds_slot = False
    if getattr(workflow, "concurrency_limit", None) is not None and not test_run:
        admission = await workflow_concurrency.admit(
            workflow_concurrency.HeldRun(
                workflow_id=workflow.id,
                execution_id=execution_id,
                placement=resolve_placement(execution_graph.nodes, workflow_cache),
                inputs=enriched_inputs,
                trigger_source=trigger_source,
                actor_user_id=credentials_owner_id,
                credentials_owner_id=credentials_owner_id,
                timeout_seconds=getattr(workflow, "workflow_timeout_seconds", None),
                run_options={
                    "run_error_workflow": True,
                    **started_by_user_options(started_by_user_id),
                },
            )
        )
        if admission.kind == "queue_full":
            await workflow_concurrency.record_queue_full(
                workflow_id=workflow.id,
                execution_id=execution_id,
                inputs=enriched_inputs,
                trigger_source=trigger_source,
            )
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=workflow_concurrency.QUEUE_FULL_MESSAGE,
            )
        if admission.kind == "queued":
            return StreamingResponse(
                queued_run_events(
                    workflow_id=workflow.id,
                    execution_id=execution_id,
                    is_disconnected=request.is_disconnected,
                    simple_response=simple_response,
                ),
                media_type="text/event-stream",
                headers={
                    "Cache-Control": "no-cache, no-transform",
                    "Connection": "keep-alive",
                    "X-Accel-Buffering": "no",
                },
            )
        holds_slot = admission.holds_slot

    import queue

    cancel_event = register_execution(
        workflow_id=workflow.id,
        execution_id=execution_id,
        inputs=enriched_inputs,
        trigger_source=trigger_source,
        actor_user_id=credentials_owner_id,
    )
    event_queue: queue.Queue = queue.Queue()
    final_result: dict = {}
    executor_holder: dict = {}
    was_cancelled: bool = False
    run_released = False
    query_params = dict(request.query_params)

    def release_run() -> None:
        """End the client stream and hand observers this run's terminal payload.

        Called before draining fire-and-forget sub-workflows: the parent's own run is
        over once its nodes finish, and a dispatched sub-workflow must not keep the
        parent reported as running. Persistence is unaffected — ``finalize_execution``
        awaits the whole thread, drain included.

        The payload has to be handed over rather than the handle simply cleared:
        ``execution_complete`` is never buffered as a progress event, so an observer
        that loses the handle before the history row exists has no way left to learn
        the run ended. That window is normally tiny; a dispatched sub-workflow makes
        it as long as the sub-workflow runs.
        """
        nonlocal run_released
        if run_released:
            return
        run_released = True
        event_queue.put(None)
        if final_result:
            complete_active_execution(
                execution_id,
                workflow_id=workflow.id,
                result={
                    key: value for key, value in final_result.items() if not key.startswith("_")
                },
            )
        else:
            clear_active_execution(execution_id)

    def run_executor():
        nonlocal final_result, was_cancelled
        try:
            for event in execute_workflow_streaming(
                workflow_id=workflow.id,
                nodes=execution_graph.nodes,
                edges=execution_graph.edges,
                inputs=enriched_inputs,
                workflow_cache=workflow_cache,
                test_run=test_run,
                credentials_context=credentials_context,
                global_variables_context=global_variables_context,
                trace_user_id=trace_user_id,
                actor_user_id=credentials_owner_id,
                cancel_event=cancel_event,
                executor_holder=executor_holder,
                sse_node_config=workflow.sse_node_config or {},
                public_base_url=public_base_url,
                timeout_seconds=getattr(workflow, "workflow_timeout_seconds", None),
                execution_id=str(execution_id),
                ephemeral_pinned_outputs=ephemeral_pinned_outputs,
            ):
                event_queue.put(event)
                if event.get("type") == "execution_complete":
                    final_result = event
            # Drain executeDoNotWait background sub-workflows AFTER the run has been
            # released, so a dispatched sub-workflow never holds the parent open.
            release_run()
            wf_exec = executor_holder.get("executor")
            if wf_exec is not None:
                wf_exec.drain_bg_futures()
                extra = _serialize_sub_workflow_executions(wf_exec.sub_workflow_executions)
                if extra and final_result:
                    existing = final_result.get("sub_workflow_executions") or []
                    final_result["sub_workflow_executions"] = existing + extra[len(existing) :]
        except WorkflowTimeoutError as exc:
            # Surface as a failed run: emit a final event (so the canvas shows the
            # timeout) and set final_result so it is persisted with status "error".
            timeout_event = {
                "type": "execution_complete",
                "workflow_id": str(workflow.id),
                "status": "error",
                "outputs": {"error": str(exc)},
                "execution_time_ms": 0,
                "node_results": [],
                "sub_workflow_executions": [],
            }
            final_result = timeout_event
            event_queue.put(timeout_event)
            return
        except WorkflowCancelledError:
            was_cancelled = True
            wf_exec = executor_holder.get("executor")
            node_results = []
            node_outputs = {}
            sub_workflow_executions = []
            execution_time_ms = 0.0
            if wf_exec is not None:
                if getattr(wf_exec, "completed_node_results", None):
                    node_results = list(wf_exec.completed_node_results)
                if getattr(wf_exec, "node_outputs", None):
                    node_outputs = dict(wf_exec.node_outputs)
                if getattr(wf_exec, "execution_start_time", None):
                    execution_time_ms = (time.time() - wf_exec.execution_start_time) * 1000
                extra = _serialize_sub_workflow_executions(
                    wf_exec.sub_workflow_executions,
                    credentials_context=credentials_context,
                )
                if extra:
                    sub_workflow_executions = extra

            masked_outputs = (
                mask_sensitive_output(node_outputs, credentials_context)
                if credentials_context
                else _to_json_compatible(node_outputs)
            )
            masked_node_results = []
            for row in node_results:
                if isinstance(row, dict):
                    row_copy = copy.deepcopy(row)
                    if credentials_context:
                        _mask_node_result_row(row_copy, credentials_context)
                    masked_node_results.append(row_copy)
                else:
                    masked_node_results.append(row)

            cancelled_event = {
                "type": "execution_complete",
                "workflow_id": str(workflow.id),
                "status": "cancelled",
                "outputs": masked_outputs,
                "execution_time_ms": execution_time_ms,
                "node_results": masked_node_results,
                "sub_workflow_executions": sub_workflow_executions,
            }
            final_result = cancelled_event
            event_queue.put(cancelled_event)
            return
        finally:
            release_run()

    async def persist_terminal_result() -> None:
        async with async_session_maker() as session:
            run_workflow = await session.get(Workflow, workflow_id)
            if run_workflow is None:
                return
            written = await persist_stream_execution_result(
                session,
                workflow=run_workflow,
                execution_id=execution_id,
                enriched_inputs=enriched_inputs,
                trigger_source=trigger_source,
                raw_body=raw_body,
                query_params=query_params,
                workflow_cache=workflow_cache,
                credentials_owner_id=credentials_owner_id,
                final_result=final_result,
                was_cancelled=was_cancelled,
                test_run=test_run,
                started_by_user_id=started_by_user_id,
            )
            if written:
                await session.commit()

    async def finalize_execution(run_future: asyncio.Future[Any]) -> None:
        """Persist the run once it ends, whether or not anyone is still reading the stream.

        Starlette cancels the response task the moment the client disconnects, so a run
        recorded by ``event_generator`` would finish on the server and leave no history.
        """
        try:
            await run_future
        except Exception:
            logger.exception("Streaming execution %s failed", execution_id)
        audit_workflow_run(
            workflow_id=workflow_id,
            workflow_name=run_workflow_name,
            status="cancelled" if was_cancelled else str(final_result.get("status") or "error"),
            execution_time_ms=final_result.get("execution_time_ms"),
            trigger_source=trigger_source,
            execution_id=execution_id,
            actor=run_actor,
            test_run=test_run,
        )
        try:
            await persist_terminal_result()
        except Exception:
            logger.exception("Could not persist execution %s", execution_id)
        if holds_slot:
            try:
                await workflow_concurrency.release(execution_id)
            except Exception:
                logger.exception("Could not release the concurrency slot of %s", execution_id)

    async def event_generator():
        nonlocal final_result, was_cancelled
        loop = asyncio.get_event_loop()
        with _non_blocking_thread_pool(max_workers=1) as pool:
            future = loop.run_in_executor(pool, run_executor)
            _spawn_detached_task(finalize_execution(future))
            last_keepalive_at = loop.time()
            yield (
                "data: "
                + json.dumps(
                    {
                        "type": "execution_started",
                        "execution_id": str(execution_id),
                        "server_now_ms": time.time() * 1000,
                    }
                )
                + "\n\n"
            )
            last_keepalive_at = loop.time()

            while True:
                if await request.is_disconnected():
                    cancel_event.set()
                    await asyncio.shield(future)
                    break
                try:
                    event = event_queue.get_nowait()
                    if event is None:
                        break
                    last_keepalive_at = loop.time()
                    if (
                        event.get("type") == "execution_complete"
                        and event.get("status") == "pending"
                    ):
                        pending_result = ExecutionResult(
                            workflow_id=uuid.UUID(str(event["workflow_id"])),
                            status="pending",
                            outputs=event.get("outputs", {}),
                            execution_time_ms=event.get("execution_time_ms", 0),
                            node_results=event.get("node_results", []),
                            sub_workflow_executions=event.get("sub_workflow_executions", []),
                            pending_review=event.get("_pending_review"),
                            resume_snapshot=event.get("_resume_snapshot"),
                        )
                        if is_codex_pending_execution(pending_result):
                            history_entry, _ = await persist_pending_codex_followup_execution(
                                db=db,
                                workflow=workflow,
                                enriched_inputs=enriched_inputs,
                                execution_result=pending_result,
                                trigger_source=trigger_source,
                                credentials_owner_id=credentials_owner_id,
                                trace_user_id=trace_user_id,
                                public_base_url=public_base_url,
                                history_entry_id=execution_id,
                            )
                        else:
                            history_entry, _ = await persist_pending_hitl_execution(
                                db=db,
                                workflow=workflow,
                                enriched_inputs=enriched_inputs,
                                execution_result=pending_result,
                                trigger_source=trigger_source,
                                credentials_owner_id=credentials_owner_id,
                                trace_user_id=trace_user_id,
                                public_base_url=public_base_url,
                                history_entry_id=execution_id,
                            )
                        history_entry.executed_by_user_id = started_by_user_id
                        await upsert_workflow_analytics_snapshot(
                            db,
                            workflow_id=workflow.id,
                            owner_id=workflow.owner_id,
                            workflow_name_snapshot=workflow.name,
                            status="pending",
                            execution_time_ms=pending_result.execution_time_ms,
                            started_at=getattr(history_entry, "started_at", None),
                        )
                        event["outputs"] = pending_result.outputs
                        event["node_results"] = pending_result.node_results
                        event["execution_history_id"] = str(history_entry.id)
                        final_result = event
                    sanitized_event = {
                        key: value for key, value in event.items() if not key.startswith("_")
                    }
                    if simple_response and sanitized_event.get("type") == "execution_complete":
                        sanitized_event = {"outputs": sanitized_event.get("outputs", {})}
                    yield f"data: {json.dumps(sanitized_event)}\n\n"
                except queue.Empty:
                    if await request.is_disconnected():
                        cancel_event.set()
                        break
                    now = loop.time()
                    if now - last_keepalive_at >= WORKFLOW_SSE_KEEPALIVE_SECONDS:
                        last_keepalive_at = now
                        yield ": keepalive\n\n"
                        continue
                    if future.done():
                        while not event_queue.empty():
                            event = event_queue.get_nowait()
                            if event is None:
                                break
                            last_keepalive_at = loop.time()
                            if (
                                event.get("type") == "execution_complete"
                                and event.get("status") == "pending"
                            ):
                                pending_result = ExecutionResult(
                                    workflow_id=uuid.UUID(str(event["workflow_id"])),
                                    status="pending",
                                    outputs=event.get("outputs", {}),
                                    execution_time_ms=event.get("execution_time_ms", 0),
                                    node_results=event.get("node_results", []),
                                    sub_workflow_executions=event.get(
                                        "sub_workflow_executions", []
                                    ),
                                    pending_review=event.get("_pending_review"),
                                    resume_snapshot=event.get("_resume_snapshot"),
                                )
                                if is_codex_pending_execution(pending_result):
                                    (
                                        history_entry,
                                        _,
                                    ) = await persist_pending_codex_followup_execution(
                                        db=db,
                                        workflow=workflow,
                                        enriched_inputs=enriched_inputs,
                                        execution_result=pending_result,
                                        trigger_source=trigger_source,
                                        credentials_owner_id=credentials_owner_id,
                                        trace_user_id=trace_user_id,
                                        public_base_url=public_base_url,
                                        history_entry_id=execution_id,
                                    )
                                else:
                                    history_entry, _ = await persist_pending_hitl_execution(
                                        db=db,
                                        workflow=workflow,
                                        enriched_inputs=enriched_inputs,
                                        execution_result=pending_result,
                                        trigger_source=trigger_source,
                                        credentials_owner_id=credentials_owner_id,
                                        trace_user_id=trace_user_id,
                                        public_base_url=public_base_url,
                                        history_entry_id=execution_id,
                                    )
                                history_entry.executed_by_user_id = started_by_user_id
                                await upsert_workflow_analytics_snapshot(
                                    db,
                                    workflow_id=workflow.id,
                                    owner_id=workflow.owner_id,
                                    workflow_name_snapshot=workflow.name,
                                    status="pending",
                                    execution_time_ms=pending_result.execution_time_ms,
                                    started_at=getattr(history_entry, "started_at", None),
                                )
                                event["outputs"] = pending_result.outputs
                                event["node_results"] = pending_result.node_results
                                event["execution_history_id"] = str(history_entry.id)
                                final_result = event
                            sanitized_event = {
                                key: value
                                for key, value in event.items()
                                if not key.startswith("_")
                            }
                            if (
                                simple_response
                                and sanitized_event.get("type") == "execution_complete"
                            ):
                                sanitized_event = {"outputs": sanitized_event.get("outputs", {})}
                            yield f"data: {json.dumps(sanitized_event)}\n\n"
                        break
                    await asyncio.sleep(WORKFLOW_STREAM_QUEUE_POLL_SECONDS)
                except Exception:
                    cancel_event.set()
                    break

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/{workflow_id}/pending-review", response_model=PendingReviewSeedResponse)
async def seed_workflow_pending_review(
    workflow_id: uuid.UUID,
    body: PendingReviewSeedRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> PendingReviewSeedResponse:
    """Leave one review waiting on this workflow, without running it.

    A second call while that review still waits returns the same run.
    """
    workflow = await get_workflow_for_user(db, workflow_id, current_user.id)
    if workflow is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow not found")
    await require_workflow_write(db, workflow, current_user.id)
    review, created = await seed_pending_workflow_review(
        db,
        workflow,
        owner_id=current_user.id,
        summary=body.summary,
        draft_text=body.draft_text,
        trigger_source=body.trigger_source,
        inputs=body.inputs,
    )
    await db.commit()
    if created:
        audit(
            action="workflow.seed_pending_review",
            actor=current_user,
            target_type="workflow",
            target_id=workflow.id,
            target_name=workflow.name,
            execution_id=str(review.execution_history_id),
            owner_id=str(workflow.owner_id),
        )
    return PendingReviewSeedResponse(
        request_id=review.id,
        execution_history_id=review.execution_history_id,
        status="pending",
    )


@router.post("/{workflow_id}/executions/{execution_id}/cancel")
async def cancel_workflow_execution(
    workflow_id: uuid.UUID,
    execution_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    workflow = await get_workflow_for_user(db, workflow_id, current_user.id)
    if workflow is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workflow not found",
        )

    # A run parked on a HITL / Codex review has no worker handle or registry row to flag,
    # so it is cancelled by closing its pending review instead.
    if await cancel_pending_review_execution(
        db, workflow_id=workflow_id, execution_id=execution_id
    ):
        audit(
            action="workflow.cancel_execution",
            actor=current_user,
            target_type="workflow",
            target_id=workflow.id,
            target_name=workflow.name,
            execution_id=str(execution_id),
            owner_id=str(workflow.owner_id),
        )
        return {"status": "cancel_requested"}

    if await workflow_concurrency.cancel_held(workflow_id, execution_id):
        audit(
            action="workflow.cancel_execution",
            actor=current_user,
            target_type="workflow",
            target_id=workflow.id,
            target_name=workflow.name,
            execution_id=str(execution_id),
            owner_id=str(workflow.owner_id),
            queued=True,
        )
        return {"status": "cancel_requested"}

    cancelled_local = cancel_active_execution(workflow_id=workflow_id, execution_id=execution_id)
    cancelled_persisted = await request_persisted_execution_cancel(
        db,
        workflow_id=workflow_id,
        execution_id=execution_id,
    )
    if not cancelled_local and not cancelled_persisted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Execution not found or already finished",
        )

    audit(
        action="workflow.cancel_execution",
        actor=current_user,
        target_type="workflow",
        target_id=workflow.id,
        target_name=workflow.name,
        execution_id=str(execution_id),
        owner_id=str(workflow.owner_id),
    )
    return {"status": "cancel_requested"}


def _serialize_analysis_note(note: WorkflowAnalysisNote | None) -> AnalysisNoteResponse:
    if note is None:
        return AnalysisNoteResponse(content="", revision=0, updated_by=None, updated_at=None)
    editor = None
    if note.updated_by is not None:
        editor = AnalysisNoteEditor(id=note.updated_by.id, name=note.updated_by.name)
    return AnalysisNoteResponse(
        content=note.content,
        revision=note.revision,
        updated_by=editor,
        updated_at=note.updated_at,
    )


@router.get("/{workflow_id}/analysis-note", response_model=AnalysisNoteResponse)
async def get_workflow_analysis_note(
    workflow_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> AnalysisNoteResponse:
    workflow = await get_workflow_for_user(db, workflow_id, current_user.id)
    if workflow is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow not found")
    result = await db.execute(
        select(WorkflowAnalysisNote)
        .options(selectinload(WorkflowAnalysisNote.updated_by))
        .where(WorkflowAnalysisNote.workflow_id == workflow_id)
    )
    note = result.scalar_one_or_none()
    return _serialize_analysis_note(note)


@router.put("/{workflow_id}/analysis-note", response_model=AnalysisNoteResponse)
async def save_workflow_analysis_note(
    workflow_id: uuid.UUID,
    body: AnalysisNoteSaveRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> AnalysisNoteResponse:
    workflow = await get_workflow_for_user(db, workflow_id, current_user.id)
    if workflow is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow not found")
    await require_workflow_write(db, workflow, current_user.id)

    result = await db.execute(
        select(WorkflowAnalysisNote)
        .options(selectinload(WorkflowAnalysisNote.updated_by))
        .where(WorkflowAnalysisNote.workflow_id == workflow_id)
    )
    note = result.scalar_one_or_none()
    current_revision = note.revision if note is not None else 0

    if body.base_revision != current_revision:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=_serialize_analysis_note(note).model_dump(mode="json"),
        )

    if note is None:
        note = WorkflowAnalysisNote(
            workflow_id=workflow_id,
            content=body.content,
            revision=1,
            updated_by_id=current_user.id,
        )
        db.add(note)
    else:
        note.content = body.content
        note.revision = current_revision + 1
        note.updated_by_id = current_user.id

    await db.commit()
    return AnalysisNoteResponse(
        content=body.content,
        revision=current_revision + 1,
        updated_by=AnalysisNoteEditor(id=current_user.id, name=current_user.name),
        updated_at=None,
    )
