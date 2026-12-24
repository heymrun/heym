from __future__ import annotations

import copy
import time
from importlib import import_module
from typing import Any

from app.services.approval_step import NODE_TYPE as APPROVAL_STEP
from app.services.approval_step import choose_branch, is_approved
from app.services.node_execution.base import NodeExecutionContext

EPHEMERAL_PIN_ERROR_MARKER = "__ephemeral_pin_error__"


def resolve_pinned_output(
    node_data: dict,
    node_id: str,
    ephemeral_pinned_outputs: dict[str, Any],
) -> tuple[Any, bool]:
    """Return the pin for a node and whether it is an ephemeral (request-scoped) pin.

    A pin saved on the node wins over an ephemeral pin sent with the run request.
    """
    pinned_output = node_data.get("pinnedData")
    if pinned_output is None and node_id in ephemeral_pinned_outputs:
        return ephemeral_pinned_outputs[node_id], True
    return pinned_output, False


def replay_pinned_output(ctx: NodeExecutionContext) -> object | None:
    """Replay a pinned output instead of running the node, in test mode only.

    Returns a ``NodeResult`` when the node has a pin to replay, or ``None`` when the
    node must run for real (not a test run, or no pin).
    """
    executor = ctx.executor
    pinned_output, is_ephemeral_pin = resolve_pinned_output(
        ctx.node_data, ctx.node_id, executor.ephemeral_pinned_outputs
    )
    if not executor.test_mode or pinned_output is None:
        return None
    node_result_cls = import_module("app.services.workflow_executor").NodeResult
    if (
        is_ephemeral_pin
        and isinstance(pinned_output, dict)
        and pinned_output.get(EPHEMERAL_PIN_ERROR_MARKER) is True
    ):
        return _replay_recorded_error(ctx, pinned_output, node_result_cls)
    output = (
        copy.deepcopy(pinned_output)
        if isinstance(pinned_output, dict)
        else {"value": pinned_output}
    )
    if ctx.allow_branch_skip and ctx.node_type == "condition":
        _skip_condition_branch(ctx, output)
    if ctx.allow_branch_skip and ctx.node_type == "switch":
        _skip_switch_branches(ctx, output)
    metadata: dict = {}
    if ctx.allow_branch_skip and ctx.node_type == APPROVAL_STEP:
        # Data somebody pinned by hand has no decision and flows on like any other pinned output.
        approved = not output.get("decision") or is_approved(output)
        with executor.lock:
            metadata = choose_branch(executor, ctx.node_id, approved=approved)
    return node_result_cls(
        node_id=ctx.node_id,
        node_label=ctx.node_label,
        node_type=ctx.node_type,
        status="success",
        output=output,
        execution_time_ms=(time.time() - ctx.start_time) * 1000,
        metadata=metadata,
    )


def _replay_recorded_error(
    ctx: NodeExecutionContext,
    pinned_output: dict,
    node_result_cls: Any,
) -> object:
    """Replay a failed node from history: the recorded error, or its error branch."""
    raw_recorded_output = pinned_output.get("output")
    recorded_output = (
        copy.deepcopy(raw_recorded_output)
        if isinstance(raw_recorded_output, dict)
        else {"error": str(pinned_output.get("error") or "Node failed")}
    )
    error_message = str(pinned_output.get("error") or recorded_output.get("error") or "Node failed")
    execution_time_ms = (time.time() - ctx.start_time) * 1000
    if ctx.node_data.get("onErrorEnabled", False):
        recorded_output["_errorBranch"] = True
        return node_result_cls(
            node_id=ctx.node_id,
            node_label=ctx.node_label,
            node_type=ctx.node_type,
            status="success",
            output=recorded_output,
            execution_time_ms=execution_time_ms,
        )
    return node_result_cls(
        node_id=ctx.node_id,
        node_label=ctx.node_label,
        node_type=ctx.node_type,
        status="error",
        output=recorded_output,
        execution_time_ms=execution_time_ms,
        error=error_message,
    )


def _skip_condition_branch(ctx: NodeExecutionContext, output: dict) -> None:
    """Skip the branch a pinned condition did not take."""
    executor = ctx.executor
    node_id = ctx.node_id
    branch = output.get("branch")
    true_targets = executor.get_downstream_nodes(node_id, "true")
    false_targets = executor.get_downstream_nodes(node_id, "false")
    if branch == "true":
        output["_skip_loop_source_handles"] = ["false"]
        loop_back_targets = executor._loop_back_targets_for_source_handle(node_id, "true")
        with executor.lock:
            executor.skip_branch_targets_preserving_shared_downstream(
                node_id,
                active_targets=true_targets,
                inactive_targets=false_targets,
                active_exclude_node_ids=loop_back_targets,
                inactive_stop_node_ids=loop_back_targets,
            )
    elif branch == "false":
        output["_skip_loop_source_handles"] = ["true"]
        loop_back_targets = executor._loop_back_targets_for_source_handle(node_id, "false")
        with executor.lock:
            executor.skip_branch_targets_preserving_shared_downstream(
                node_id,
                active_targets=false_targets,
                inactive_targets=true_targets,
                active_exclude_node_ids=loop_back_targets,
                inactive_stop_node_ids=loop_back_targets,
            )


def _skip_switch_branches(ctx: NodeExecutionContext, output: dict) -> None:
    """Skip every case a pinned switch did not take."""
    executor = ctx.executor
    node_id = ctx.node_id
    branch = output.get("branch")
    cases = ctx.node_data.get("cases", [])
    if isinstance(cases, list):
        handles = [f"case-{index}" for index in range(len(cases))]
    else:
        handles = []
    handles.append("default")
    if not branch:
        return
    active_targets = executor.get_downstream_nodes(node_id, branch)
    inactive_targets: list[str] = []
    skipped_handles: list[str] = []
    for handle_id in handles:
        if handle_id != branch:
            skipped_handles.append(handle_id)
            inactive_targets.extend(executor.get_downstream_nodes(node_id, handle_id))
    output["_skip_loop_source_handles"] = skipped_handles
    loop_back_targets = executor._loop_back_targets_for_source_handle(node_id, branch)
    with executor.lock:
        executor.skip_branch_targets_preserving_shared_downstream(
            node_id,
            active_targets=active_targets,
            inactive_targets=inactive_targets,
            active_exclude_node_ids=loop_back_targets,
            inactive_stop_node_ids=loop_back_targets,
        )
