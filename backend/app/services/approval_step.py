"""The approval step's own rules: what it gives the flow, and which way the flow goes with it.

Approve goes on through `output`. Reject, and "I don't know" for a choice or a form, leaves
through `rejected`, and nothing behind `output` runs. The branch on `hitl` tells people about the
question while it waits.
"""

from __future__ import annotations

import copy
from typing import TYPE_CHECKING, Any

from app.services.agent_review_resume import CHANGES_REQUESTED
from app.services.agent_tool_policy import TOOL_INPUT_HANDLE
from app.services.review_notify import NOTIFY_HANDLE
from app.services.review_question import KIND_CHOICE, KIND_FORM
from app.services.review_revision import revision_for, run_again

if TYPE_CHECKING:
    from app.db.models import HITLRequest

NODE_TYPE = "approval"
APPROVED_HANDLE = "output"
REJECTED_HANDLE = "rejected"
# Marks the stored output of an approval step's question.
RECORD = "_approval"

DEFAULT_REMIND_HOURS = 48
DEFAULT_CLOSE_HOURS = 168
MAX_CLOSE_HOURS = 90 * 24

IN_SUB_WORKFLOW = (
    "An approval step cannot wait for a person in a workflow that another workflow or an agent "
    "runs. Ask in the workflow that starts it."
)
IN_NOTIFY_BRANCH = "An approval step cannot ask in the branch that tells people about a question."
IN_STATUS_BRANCH = "An approval step cannot ask in the branch that follows the progress of a batch."
IN_ERROR_FLOW = "An approval step cannot ask in the error flow."
AFTER_THE_RESPONSE = (
    "An approval step cannot ask after an Output that already sent the response. Put it before "
    "the Output, or turn off Allow Downstream there."
)

_APPROVED = frozenset({"accepted", "edited"})
_APPROVALS = {"accepted": "approved", "edited": "approved", CHANGES_REQUESTED: "changes_requested"}


def is_approval_step(output: object) -> bool:
    """Whether a request's stored output belongs to an approval step."""
    return isinstance(output, dict) and isinstance(output.get(RECORD), dict)


def is_approved(output: dict) -> bool:
    """Whether the flow goes on through `output` with this answer."""
    return output.get("decision") in _APPROVED


def answered_output(output: dict, hitl_request: HITLRequest) -> dict:
    """What an answered step gives the flow: the answer, who gave it and where."""
    answer = hitl_request.answer or {}
    internals = output.pop("_slack", None)
    output.pop(RECORD, None)
    in_slack = internals.get("answer") if isinstance(internals, dict) else None
    output["answeredIn"] = "slack" if in_slack else "heym"
    output["answeredBy"] = (in_slack or {}).get("user") or {
        "id": "",
        "name": hitl_request.decided_by_name or "",
    }
    output["files"] = output.pop("_generated_files", [])
    if hitl_request.kind == KIND_CHOICE:
        output["choice"] = copy.deepcopy(answer.get("choice"))
    elif hitl_request.kind == KIND_FORM:
        output["values"] = copy.deepcopy(answer.get("values") or {})
    else:
        output["approval"] = _APPROVALS.get(output["decision"], "rejected")
        output["comment"] = output.get("changeNote") or output.get("refusalReason") or ""
    return output


def _is_step(executor: Any, node_id: str) -> bool:
    return executor.nodes.get(node_id, {}).get("type") == NODE_TYPE


def choose_branch(executor: Any, node_id: str, *, approved: bool) -> dict:
    """Leave out what follows only from the other answer; returns what the result has to carry."""
    taken, other = (
        (APPROVED_HANDLE, REJECTED_HANDLE) if approved else (REJECTED_HANDLE, APPROVED_HANDLE)
    )
    loop_back = executor._loop_back_targets_for_source_handle(node_id, taken)
    executor.skip_branch_targets_preserving_shared_downstream(
        node_id,
        active_targets=executor.get_downstream_nodes(node_id, taken),
        inactive_targets=executor.get_downstream_nodes(node_id, other),
        active_exclude_node_ids=loop_back,
        inactive_stop_node_ids=loop_back,
        # A step that waits for the approval and for something else still waits for the approval.
        keep_fed_joins=approved,
    )
    # The notify branch ran when the step asked.
    return {"skip_source_handles": [NOTIFY_HANDLE], "skip_loop_source_handles": [other]}


def go_on(executor: Any, answered: Any) -> None:
    """Close the ways out of a step that waited and that its answer does not take."""
    node_id = answered.node_id
    with executor.lock:
        if _is_step(executor, node_id):
            approved = is_approved(answered.output)
            answered.metadata.update(choose_branch(executor, node_id, approved=approved))
        executor._handle_success_branch_routing(node_id, answered)


def _reviser(paused: Any) -> str:
    """The AI step the question named when it was asked."""
    asked = ((paused.metadata or {}).get("hitl") or {}) if paused is not None else {}
    output = asked.get("original_agent_output")
    return str(output[RECORD].get("revises") or "") if is_approval_step(output) else ""


def write_again(
    executor: Any,
    paused: Any,
    answered: Any,
    *,
    results: list[Any],
    completed: set[str],
    pending_count: dict[str, int],
) -> str | None:
    """Send the run back to the AI step whose text the reviewer wants changed.

    ``paused`` is the result the step waited with, ``answered`` the one it was answered with.
    Returns the AI step, or None when the answer lets the flow go on from here.
    """
    node_id = answered.node_id
    if not _is_step(executor, node_id):
        return None
    if answered.output.get("decision") != CHANGES_REQUESTED:
        executor.review_rounds.pop(node_id, None)
        return None
    step_id = _reviser(paused)
    if step_id not in executor.nodes:
        raise ValueError("There is no AI step that can revise what this step asked about.")
    executor.revisions[step_id] = revision_for(executor, step_id, answered.output)
    executor.review_rounds[node_id] = copy.deepcopy(answered.output.get("hitlHistory") or [])
    again = run_again(
        executor, step_id, results=results, completed=completed, pending_count=pending_count
    )
    executor.held_back.drop(again)
    return step_id


def skip_answers(executor: Any, node_id: str) -> None:
    """Leave out what hangs only on an answer, when the flow passes a step that is off.

    It goes on through `output`: nobody was asked, so nobody rejected anything, and there is
    nothing to tell people about.
    """
    if not _is_step(executor, node_id):
        return
    edges = [
        edge
        for edge in executor.get_active_edges()
        if edge.get("targetHandle") != TOOL_INPUT_HANDLE
    ]
    executor.skipped_nodes |= executor.get_exclusive_branch_node_ids(
        root_node_id=node_id,
        start_node_ids=[
            target
            for handle in (REJECTED_HANDLE, NOTIFY_HANDLE)
            for target in executor.get_downstream_nodes(node_id, handle)
        ],
        edges=edges,
        preserve_node_ids=executor.get_reachable_node_ids(
            executor.get_downstream_nodes(node_id, APPROVED_HANDLE)
        ),
    )
