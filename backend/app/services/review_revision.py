"""A second version of what an AI step wrote, after a reviewer behind it asked for changes.

An approval step has nothing of its own to revise. The run goes back to the AI step before it,
which writes again with the reviewer's note. Everything behind the AI step then runs again too, so
the new version comes to the approval step the way the first one did and no step keeps the old one.
"""

from __future__ import annotations

import json
import re
from collections import deque
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from app.services.agent_review_resume import CHANGES_REQUESTED, revision_task
from app.services.agent_tool_policy import TOOL_INPUT_HANDLE

NOBODY_REVISES = "none"
_ERROR_HANDLE = "error"
# What the executor adds to a JSON answer that the model did not write.
_NOT_WRITTEN = ("model", "fallbackUsed")


@dataclass(frozen=True)
class Revision:
    """What an AI step is asked to write again."""

    draft: str
    note: str
    earlier: tuple[str, ...] = ()

    def task(self, task: str) -> str:
        """The step's own task with its last version and what the reviewers asked for."""
        return revision_task(task=task, draft=self.draft, note=self.note, earlier=self.earlier)


def _forward_edges(executor: Any) -> list[dict]:
    """The edges a run follows ahead: no tools, no error flow, no way back into a loop."""
    error_flow = executor.get_error_flow_nodes()
    return [
        edge
        for edge in executor.get_active_edges()
        if edge["source"] not in error_flow
        and edge["target"] not in error_flow
        and edge.get("targetHandle") != TOOL_INPUT_HANDLE
        and not executor._is_loop_back_edge(edge)
    ]


def _steps_before(node_id: str, edges: list[dict]) -> list[str]:
    """Every step that leads to this one, the nearest first."""
    found: dict[str, None] = {}
    queue = deque([node_id])
    while queue:
        current = queue.popleft()
        for edge in edges:
            source = edge["source"]
            if edge["target"] == current and source not in found and source != node_id:
                found[source] = None
                queue.append(source)
    return list(found)


def _loops_around(executor: Any, node_id: str) -> set[str]:
    edges = executor.get_active_edges()
    return {
        loop_id
        for loop_id, node in executor.nodes.items()
        if node.get("type") == "loop" and node_id in executor.get_loop_body_node_ids(loop_id, edges)
    }


def _wrote_something(executor: Any, node_id: str) -> bool:
    node = executor.nodes.get(node_id, {})
    data = node.get("data") or {}
    writes = node.get("type") == "agent" or (
        node.get("type") == "llm"
        and data.get("outputType") != "image"
        and not data.get("batchModeEnabled")
    )
    output = executor.node_outputs.get(node_id)
    return (
        writes
        and node_id not in executor.skipped_nodes
        and isinstance(output, dict)
        and not output.get("_errorBranch")
    )


def _mentions(text: str, label: str) -> bool:
    return re.search(rf"\${re.escape(label)}(?!\w)", text) is not None


def reviser_of(
    executor: Any, node_id: str, *, wanted: str, templates: Iterable[object]
) -> str | None:
    """The AI step that writes again when somebody asks this step for changes, or None.

    ``wanted`` is the label the flow's author picked, or ``none``. Without a pick it is the step
    whose result the question uses, else the nearest one. A step outside a loop cannot revise for
    a question inside it: the loop would start over, with the items that are already decided.
    """
    if wanted == NOBODY_REVISES:
        return None
    loops = _loops_around(executor, node_id)
    writers = [
        step_id
        for step_id in _steps_before(node_id, _forward_edges(executor))
        if _wrote_something(executor, step_id) and _loops_around(executor, step_id) == loops
    ]
    if wanted:
        return next((s for s in writers if executor.get_node_label(s) == wanted), None)
    text = "\n".join(str(template) for template in templates if template)
    used = (s for s in writers if _mentions(text, executor.get_node_label(s)))
    return next(used, None) or next(iter(writers), None)


def _last_version(executor: Any, step_id: str) -> str:
    output = executor.node_outputs.get(step_id) or {}
    if not (executor.nodes[step_id].get("data") or {}).get("jsonOutputEnabled"):
        return str(output.get("text") or "")
    written = {
        key: value
        for key, value in output.items()
        if not key.startswith("_") and key not in _NOT_WRITTEN
    }
    return json.dumps(written, ensure_ascii=False, default=str)


def revision_for(executor: Any, step_id: str, answer: dict) -> Revision:
    """What the AI step is told, from the answer that sent its text back."""
    notes = [
        str(entry.get("changeNote") or "").strip()
        for entry in answer.get("hitlHistory") or []
        if isinstance(entry, dict) and entry.get("decision") == CHANGES_REQUESTED
    ]
    return Revision(
        draft=_last_version(executor, step_id),
        note=str(answer.get("changeNote") or "").strip(),
        earlier=tuple(note for note in notes[:-1] if note),
    )


def _is_not_taken(executor: Any, edge: dict, skipped_handles: Sequence[str]) -> bool:
    """Whether the step this edge leaves decided against it."""
    source, handle = edge["source"], edge.get("sourceHandle")
    output = executor.node_outputs.get(source) or {}
    if output.get("_errorBranch"):
        return handle != _ERROR_HANDLE
    if handle == _ERROR_HANDLE:
        return True
    if executor.nodes[source].get("type") == "loop":
        return handle != output.get("branch")
    return executor._source_handle_is_skipped(edge, set(skipped_handles))


def _left_out(
    executor: Any, deciders: set[str], edges: list[dict], results: Iterable[Any]
) -> set[str]:
    """The skipped steps that a decision of one of ``deciders`` left out."""
    skipped_handles = {
        result.node_id: (result.metadata or {}).get("skip_loop_source_handles") or []
        for result in results
        if result.status == "success"
    }
    queue = deque(
        edge["target"]
        for edge in edges
        if edge["source"] in deciders
        and _is_not_taken(executor, edge, skipped_handles.get(edge["source"], []))
    )
    left_out: set[str] = set()
    while queue:
        node_id = queue.popleft()
        if node_id in left_out or node_id not in executor.skipped_nodes:
            continue
        left_out.add(node_id)
        queue.extend(edge["target"] for edge in edges if edge["source"] == node_id)
    return left_out


def _forget_output(executor: Any, node_id: str) -> None:
    """A step the next pass leaves out must not go on with what it said in this one."""
    label = executor.get_node_label(node_id)
    executor.node_outputs.pop(node_id, None)
    executor.node_execution_contexts.pop(node_id, None)
    executor.label_to_output.pop(label, None)
    executor._wrapped_label_output_cache.pop(label, None)


def run_again(
    executor: Any,
    step_id: str,
    *,
    results: Iterable[Any],
    completed: set[str],
    pending_count: dict[str, int],
) -> set[str]:
    """Make a step and everything behind it ready for another pass, and return those steps.

    A branch that a decision inside the pass left out opens again, because it may be taken this
    time. One that a step outside left out stays closed. Inputs from outside are there already.
    """
    edges = _forward_edges(executor)
    again = executor.get_branch_node_ids(step_id, edges).intersection(pending_count)
    decided = completed - executor.skipped_nodes
    results = list(results)
    may_open = _left_out(executor, decided & again, edges, results) - _left_out(
        executor, decided - again, edges, results
    )
    arrived = completed - again
    with executor.lock:
        executor.skipped_nodes -= (may_open & again) - executor.inactive_nodes
        for node_id in again:
            completed.discard(node_id)
            executor.loop_states.pop(node_id, None)
            pending_count[node_id] = sum(
                1 for edge in edges if edge["target"] == node_id and edge["source"] not in arrived
            )
            _forget_output(executor, node_id)
    return again
