"""Persist an offloaded run's history on the instance that executed it.

Trigger call sites normally write ExecutionHistory themselves after
execute_workflow returns. When the run is offloaded, the caller never sees an
ExecutionResult - the objects inside it (NodeResult, SubWorkflowExecution, and
the Future fields for executeDoNotWait) do not survive a JSON round trip - so
the claiming instance writes history where the run actually happened, stamped
with its own label.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.api.analytics import upsert_workflow_analytics_snapshot
from app.db.models import ExecutionHistory, Workflow, execution_started_at
from app.db.session import async_session_maker
from app.services.cluster import identity
from app.services.cluster.attribution import attribution_fields
from app.services.run_history_encryption import seal_insert_values


def _coerce_status_code(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        if isinstance(value, int):
            return value if 100 <= value <= 599 else None
        if isinstance(value, float) and value.is_integer():
            code = int(value)
            return code if 100 <= code <= 599 else None
        if isinstance(value, str):
            stripped = value.strip()
            if stripped.isdigit():
                code = int(stripped)
                return code if 100 <= code <= 599 else None
    except (ValueError, TypeError):
        return None
    return None


def throw_error_http_status_code(result: Any) -> int | None:
    """Extract a failed throwError node's HTTP status code, if present.

    Checks node_results first for normal local execution, then falls back to
    http_status_code for an offloaded run.
    """
    if result is None:
        return None

    if isinstance(result, list):
        node_results = result
    else:
        node_results = getattr(result, "node_results", None)
        if node_results is None and isinstance(result, dict):
            node_results = result.get("node_results")

    for item in node_results or []:
        if isinstance(item, dict):
            if item.get("node_type") == "throwError" and item.get("status") == "error":
                output = item.get("output")
                if isinstance(output, dict):
                    code = _coerce_status_code(output.get("httpStatusCode"))
                    if code is not None:
                        return code
        else:
            if (
                getattr(item, "node_type", None) == "throwError"
                and getattr(item, "status", None) == "error"
            ):
                output = getattr(item, "output", None)
                if isinstance(output, dict):
                    code = _coerce_status_code(output.get("httpStatusCode"))
                    if code is not None:
                        return code

    raw_code = getattr(result, "http_status_code", None)
    if raw_code is None and isinstance(result, dict):
        raw_code = result.get("http_status_code")
    return _coerce_status_code(raw_code)


def failed_node_summary(node_results: Any) -> dict[str, Any] | None:
    """The first failing node, reduced to the fields an error context reads.

    A whole NodeResult carries outputs that need not survive JSON, so only these
    four strings travel; everything else stays in the history row.
    """
    for item in node_results or []:
        if isinstance(item, dict) and item.get("status") == "error":
            return {
                "status": "error",
                "error": item.get("error"),
                "node_label": item.get("node_label"),
                "node_type": item.get("node_type"),
            }
    return None


def failure_node_results(result: Any) -> list[dict[str, Any]]:
    """Node results for an error workflow's context, either side of the queue."""
    results = getattr(result, "node_results", None) or []
    if results:
        return list(results)
    failed = getattr(result, "failed_node", None)
    return [failed] if failed else []


def _normalize_html_terminal(raw: Any) -> dict[str, str] | None:
    if not isinstance(raw, dict):
        return None
    node_id = raw.get("node_id")
    node_label = raw.get("node_label")
    if not isinstance(node_id, str) or not node_id or not isinstance(node_label, str):
        return None
    return {"node_id": node_id, "node_label": node_label}


def html_terminal_summary(result: Any) -> dict[str, str] | None:
    """Identity of the sole succeeded htmlOutputMapper node, for offloaded/cached /execute.

    Only static graph metadata (``node_id`` and ``node_label``) travels here; the rendered
    HTML itself stays inside ``outputs`` so it is neither duplicated in the queue row nor
    stored outside ``_QUEUE_RESULT_FIELDS`` when run history encryption is enabled.
    """
    if result is None:
        return None

    existing = _normalize_html_terminal(getattr(result, "html_terminal", None))
    if isinstance(result, list):
        node_results = result
        outputs: Any = None
    else:
        status = getattr(result, "status", None)
        if status is None and isinstance(result, dict):
            status = result.get("status")
        if status != "success":
            return None
        node_results = getattr(result, "node_results", None)
        if node_results is None and isinstance(result, dict):
            node_results = result.get("node_results")
        outputs = getattr(result, "outputs", None)
        if outputs is None and isinstance(result, dict):
            outputs = result.get("outputs")
        if not node_results and existing is not None:
            if isinstance(outputs, dict) and existing["node_label"] in outputs:
                return existing
            return None

    matches: list[tuple[dict[str, str], dict[str, Any]]] = []
    for item in node_results or []:
        if isinstance(item, dict):
            node_type = item.get("node_type")
            item_status = item.get("status")
            node_id = item.get("node_id")
            node_label = item.get("node_label")
            output = item.get("output")
        else:
            node_type = getattr(item, "node_type", None)
            item_status = getattr(item, "status", None)
            node_id = getattr(item, "node_id", None)
            node_label = getattr(item, "node_label", None)
            output = getattr(item, "output", None)
        if (
            node_type == "htmlOutputMapper"
            and item_status == "success"
            and node_id
            and isinstance(output, dict)
            and "html" in output
        ):
            label = node_label if isinstance(node_label, str) else str(node_id)
            matches.append(({"node_id": str(node_id), "node_label": label}, output))

    if len(matches) != 1:
        return None

    identity_info, node_output = matches[0]
    if isinstance(outputs, dict) and outputs.get(identity_info["node_label"]) != node_output:
        return None
    return identity_info


def summarize(result: Any, execution_id: uuid.UUID) -> dict[str, Any]:
    """The part of an ExecutionResult that can cross an instance boundary.

    Node results and sub-workflow executions stay in the history row; the
    waiting caller gets what it needs to reply and nothing it cannot decode.
    """
    return {
        "execution_id": str(execution_id),
        "workflow_id": str(getattr(result, "workflow_id", "") or ""),
        "status": result.status,
        "outputs": result.outputs,
        "execution_time_ms": result.execution_time_ms,
        "history_written": True,
        # The configured error workflow runs on the dispatching instance, which
        # never sees node_results, so the failing node travels with the summary.
        "failed_node": failed_node_summary(getattr(result, "node_results", None)),
        # Preserve Throw Error's HTTP status code across cluster boundaries.
        "http_status_code": throw_error_http_status_code(result),
        # Preserve sole htmlOutputMapper identity so /execute can unwrap outputs into HTML.
        "html_terminal": html_terminal_summary(result),
        # Named so the caller's log can say where to look for the run.
        "instance": identity.instance_name(),
    }


async def persist_run_history(
    *,
    execution_id: uuid.UUID,
    workflow_id: uuid.UUID,
    owner_id: uuid.UUID,
    workflow_name: str,
    inputs: dict,
    trigger_source: str | None,
    result: Any,
    redact: Callable[[Any], Any] | None = None,
    started_by_user_id: uuid.UUID | None = None,
) -> None:
    """Write the run, its analytics bucket, and any sub-workflow runs.

    The run's own row is written last-writer-wins: the queue may already have
    given up on this execution and recorded it as failed, and the instance that
    actually ran it holds the real answer.

    `redact` is the run's redactor for secrets it carried; every column and every
    sub-workflow row goes through it.
    """

    def clean(value: Any) -> Any:
        return redact(value) if redact is not None else value

    async with async_session_maker() as db:
        values = {
            "id": execution_id,
            "workflow_id": workflow_id,
            "inputs": clean(inputs),
            "outputs": clean(result.outputs),
            "node_results": clean(result.node_results),
            "status": result.status,
            "execution_time_ms": result.execution_time_ms,
            "trigger_source": trigger_source,
            "started_at": execution_started_at(
                execution_id, result.node_results, result.execution_time_ms
            ),
            # A late real result replaces the queue's empty failure row: count its nodes.
            "node_analytics_pending": True,
            "executed_by_user_id": started_by_user_id,
            **attribution_fields(),
        }
        values = await seal_insert_values(db, values)
        await db.execute(
            pg_insert(ExecutionHistory)
            .values(**values)
            .on_conflict_do_update(
                index_elements=["id"],
                set_={k: v for k, v in values.items() if k != "id"},
            )
        )
        await upsert_workflow_analytics_snapshot(
            db,
            workflow_id=workflow_id,
            owner_id=owner_id,
            workflow_name_snapshot=workflow_name,
            status=result.status,
            execution_time_ms=result.execution_time_ms,
        )
        for sub_exec in result.sub_workflow_executions:
            sub_id = uuid.UUID(sub_exec.workflow_id)
            db.add(
                ExecutionHistory(
                    workflow_id=sub_id,
                    inputs=clean(sub_exec.inputs),
                    outputs=clean(sub_exec.outputs),
                    node_results=clean(sub_exec.node_results),
                    status=sub_exec.status,
                    execution_time_ms=sub_exec.execution_time_ms,
                    trigger_source=sub_exec.trigger_source,
                    **attribution_fields(),
                )
            )
            sub_exec.history_written = True
            await upsert_workflow_analytics_snapshot(
                db,
                workflow_id=sub_id,
                owner_id=None,
                workflow_name_snapshot=sub_exec.workflow_name or "Sub-workflow",
                status=sub_exec.status,
                execution_time_ms=sub_exec.execution_time_ms,
            )
        await db.commit()


async def persist_pending_run_history(
    *,
    execution_id: uuid.UUID,
    workflow_id: uuid.UUID,
    owner_id: uuid.UUID,
    workflow_name: str,
    inputs: dict,
    trigger_source: str | None,
    credentials_owner_id: uuid.UUID | None,
    result: Any,
    redact: Callable[[Any], Any] | None = None,
    started_by_user_id: uuid.UUID | None = None,
) -> None:
    """Mint a paused run's review request where the run actually paused.

    A pause is not a finished run: without the request row there is no public
    token, no link, no notification branch and no way to resume, and the run
    sits at pending forever. `redact` reaches the history row, the review request's
    snapshot and the resume snapshot, as on a trigger's own pause.
    """
    from app.services.hitl_service import build_default_public_base_url
    from app.services.pending_execution import persist_pending_execution

    async with async_session_maker() as db:
        workflow = await db.get(Workflow, workflow_id)
        if workflow is None:
            return
        history_entry, _ = await persist_pending_execution(
            db=db,
            workflow=workflow,
            enriched_inputs=inputs,
            execution_result=result,
            trigger_source=trigger_source,
            credentials_owner_id=credentials_owner_id or owner_id,
            trace_user_id=owner_id,
            public_base_url=build_default_public_base_url(),
            history_entry_id=execution_id,
            redact=redact,
        )
        for name, value in attribution_fields().items():
            setattr(history_entry, name, value)
        history_entry.executed_by_user_id = started_by_user_id
        await upsert_workflow_analytics_snapshot(
            db,
            workflow_id=workflow_id,
            owner_id=owner_id,
            workflow_name_snapshot=workflow_name,
            status=result.status,
            execution_time_ms=result.execution_time_ms,
            started_at=getattr(history_entry, "started_at", None),
        )
        await db.commit()


@dataclass
class OffloadedRun:
    """An offloaded run's result, shaped like ExecutionResult where it matters.

    Trigger call sites read `.status`, `.outputs` and `.execution_time_ms` and
    then write history. `history_written` tells them the executing instance
    already did, so the same call site serves both paths with one guard.

    `reported` separates the two ways this object carries status "error": a run
    that executed somewhere and failed (reported, history written there), and a
    run the queue retired before any instance produced a result (not reported,
    nothing written anywhere). Only the caller can tell them apart, and it can
    only tell them apart if we say so.
    """

    status: str
    outputs: dict
    workflow_id: str = ""
    execution_time_ms: float = 0.0
    error: str | None = None
    node_results: list = field(default_factory=list)
    sub_workflow_executions: list = field(default_factory=list)
    history_written: bool = True
    reported: bool = True
    instance: str = ""
    # The failing node, for the error workflow the dispatching instance runs.
    failed_node: dict | None = None
    # The executing instance already joined any allow-downstream work locally.
    allow_downstream_pending: bool = False
    http_status_code: int | None = None
    html_terminal: dict[str, str] | None = None

    def join_allow_downstream(self) -> None:
        return None


def from_summary(summary: dict[str, Any]) -> OffloadedRun:
    history_written = summary.get("history_written")
    if history_written is None:
        history_written = True
    else:
        history_written = bool(history_written)
    return OffloadedRun(
        status=str(summary.get("status") or "error"),
        outputs=summary.get("outputs") or {},
        workflow_id=str(summary.get("workflow_id") or ""),
        execution_time_ms=float(summary.get("execution_time_ms") or 0.0),
        error=summary.get("error"),
        history_written=history_written,
        instance=str(summary.get("instance") or ""),
        failed_node=summary.get("failed_node"),
        http_status_code=_coerce_status_code(summary.get("http_status_code")),
        html_terminal=_normalize_html_terminal(summary.get("html_terminal")),
    )


def offloaded_error(message: str, *, reported: bool = False) -> OffloadedRun:
    """A failure the caller must surface, carrying its reason in the outputs.

    `reported=True` means an instance may still be executing this run - a wait
    that timed out - so its history row is not ours to write.
    """
    return OffloadedRun(
        status="error",
        outputs={"error": message},
        error=message,
        reported=reported,
    )


async def record_failed_dispatch(
    *,
    execution_id: uuid.UUID,
    workflow_id: uuid.UUID,
    inputs: dict,
    trigger_source: str | None,
    message: str,
) -> bool:
    """Write the run that no instance ever reported, and say whether we did.

    The queue retired it - never claimed inside the grace window, claimed by an
    instance that stopped, or a claim that raised - so no ExecutionHistory row
    exists anywhere and the run is simply missing from the user's history. The
    insert is conditional because a run that reports late still owns this id.
    """
    async with async_session_maker() as db:
        workflow = await db.get(Workflow, workflow_id)
        if workflow is None:
            return False
        values = await seal_insert_values(
            db,
            {
                "id": execution_id,
                "workflow_id": workflow_id,
                "inputs": inputs,
                "outputs": {"error": message},
                "node_results": [],
                "status": "error",
                "execution_time_ms": 0.0,
                "trigger_source": trigger_source,
                "started_at": execution_started_at(execution_id, [], 0.0),
                # The dispatcher recorded this, no one executed it.
                **attribution_fields(),
            },
        )
        inserted = (
            await db.execute(
                pg_insert(ExecutionHistory)
                .values(**values)
                .on_conflict_do_nothing(index_elements=["id"])
                .returning(ExecutionHistory.id)
            )
        ).scalar_one_or_none()
        if inserted is None:
            await db.rollback()
            return False
        await upsert_workflow_analytics_snapshot(
            db,
            workflow_id=workflow_id,
            owner_id=workflow.owner_id,
            workflow_name_snapshot=workflow.name,
            status="error",
            execution_time_ms=0.0,
        )
        await db.commit()
        return True
