"""Which workflows, and which steps of them, a HITL dashboard widget shows reviews from.

The choice lives on the widget workflow's HITL ``chartOutput`` node as ``hitlWorkflowId`` and
``hitlNodeId``, so Settings, AI fine-tune and the canvas all edit one place. A widget with more
than one source keeps them all in ``hitlSources`` and the first one also in the two fields, which
is what a reader that knows only those shows. No field grants anything: every read re-checks that
the viewer may see the chosen reviews (``hitl_service.reachable_review_workflows``). This module
has no database or settings imports, so dashboards can read the filter cheaply.
"""

from __future__ import annotations

import copy
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

# The Slack node's operations that pause the run as a review. Kept here rather than imported
# from slack_operations, which pulls in the node runtime; a test keeps the two equal.
WAITING_SLACK_OPERATIONS = frozenset({"requestApproval", "sendButtons", "sendForm"})

WORKFLOW_FIELD = "hitlWorkflowId"
NODE_FIELD = "hitlNodeId"
SOURCES_FIELD = "hitlSources"
LAYOUT_FIELD = "hitlLayout"
MAX_WIDGET_SOURCES = 50

# How a widget draws its requests; the first is what a widget without a choice shows.
WIDGET_LAYOUTS = ("cards", "list", "details")

# Shown to the dashboard's owner instead of the widget's reviews when they can no longer open
# its workflow; anyone else who cannot open it does not see the widget. The workflow is never
# named: a deleted workflow and someone else's look the same.
HITL_FILTER_ACCESS_ERROR = (
    "You no longer have access to the workflow this widget shows. "
    "Pick another one in widget Settings."
)


@dataclass(frozen=True)
class HitlWidgetFilter:
    """Reviews from one workflow; from one of its steps when ``node_id`` is set."""

    workflow_id: uuid.UUID
    node_id: str | None = None


@dataclass(frozen=True)
class ReviewStep:
    """A step that can leave a review waiting: an agent, a Slack question or an approval step."""

    node_id: str
    label: str
    kind: str


@dataclass(frozen=True)
class ReviewSource:
    """A workflow a HITL widget can show reviews from, with its waiting steps."""

    workflow_id: uuid.UUID
    workflow_name: str
    steps: tuple[ReviewStep, ...]


def _node_data(node: object) -> dict:
    if not isinstance(node, dict):
        return {}
    data = node.get("data")
    return data if isinstance(data, dict) else {}


def review_step_kind(node: object) -> str | None:
    """``"agent"``, ``"slack"`` or ``"approval"`` when the node can leave a review waiting."""
    if not isinstance(node, dict):
        return None
    data = _node_data(node)
    node_type = node.get("type")
    if node_type == "agent" and data.get("hitlEnabled"):
        return "agent"
    if node_type == "slack" and data.get("slackOperation") in WAITING_SLACK_OPERATIONS:
        return "slack"
    return "approval" if node_type == "approval" else None


def review_steps(nodes: object) -> list[ReviewStep]:
    """Every step in ``nodes`` that can leave a review waiting, in graph order."""
    if not isinstance(nodes, list):
        return []
    steps: list[ReviewStep] = []
    for node in nodes:
        kind = review_step_kind(node)
        node_id = str(node.get("id") or "").strip() if kind else ""
        if kind and node_id:
            label = str(_node_data(node).get("label") or "").strip() or node_id
            steps.append(ReviewStep(node_id=node_id, label=label, kind=kind))
    return steps


def _hitl_chart(nodes: object) -> dict | None:
    if not isinstance(nodes, list):
        return None
    for node in nodes:
        if isinstance(node, dict) and node.get("type") == "chartOutput":
            if _node_data(node).get("chartType") == "hitl":
                return node
    return None


def _source(raw_workflow: object, raw_node: object) -> HitlWidgetFilter | None:
    try:
        workflow_id = uuid.UUID(str(raw_workflow or "").strip())
    except ValueError:
        return None
    return HitlWidgetFilter(workflow_id=workflow_id, node_id=str(raw_node or "").strip() or None)


def filters_from_chart_data(data: dict) -> tuple[HitlWidgetFilter, ...]:
    """The sources set on one HITL chart node's data; none means every review.

    The list counts only while its first source is the one in the two fields. Otherwise an editor
    that knows only the fields has changed them since, and what it chose is what is shown.
    """
    one = _source(data.get(WORKFLOW_FIELD), data.get(NODE_FIELD))
    raw = data.get(SOURCES_FIELD)
    several = [
        value
        for item in (raw[:MAX_WIDGET_SOURCES] if isinstance(raw, list) else [])
        if isinstance(item, dict)
        and (value := _source(item.get("workflowId"), item.get("nodeId"))) is not None
    ]
    if several and one in (None, several[0]):
        return tuple(dict.fromkeys(several))
    return (one,) if one is not None else ()


def has_hitl_chart(nodes: object) -> bool:
    """True when the graph ends in the pending-review inbox chart."""
    return _hitl_chart(nodes) is not None


def hitl_widget_filters(nodes: object) -> tuple[HitlWidgetFilter, ...]:
    """The sources of a widget workflow's HITL chart; none when it shows every review."""
    chart = _hitl_chart(nodes)
    return filters_from_chart_data(_node_data(chart)) if chart is not None else ()


def hitl_widget_layout(nodes: object) -> str:
    """How a HITL widget draws its requests."""
    layout = _node_data(_hitl_chart(nodes)).get(LAYOUT_FIELD)
    return layout if layout in WIDGET_LAYOUTS else WIDGET_LAYOUTS[0]


def filter_payload(value: HitlWidgetFilter) -> dict[str, str | None]:
    """A source as a HITL chart payload carries it."""
    return {"workflow_id": str(value.workflow_id), "node_id": value.node_id}


def filters_in_payload(payload: dict, filters: Sequence[HitlWidgetFilter]) -> dict:
    """A HITL chart payload that shows ``filters``.

    ``filters`` is only there for several; ``filter`` is the one, or the first of them.
    """
    shown = {key: value for key, value in payload.items() if key not in ("filter", "filters")}
    if filters:
        shown["filter"] = filter_payload(filters[0])
    if len(filters) > 1:
        shown["filters"] = [filter_payload(value) for value in filters]
    return shown


def filters_from_payload(payload: object) -> tuple[HitlWidgetFilter, ...]:
    """The sources a HITL chart payload carries; none for any other payload."""
    if not isinstance(payload, dict) or payload.get("type") != "hitl":
        return ()
    raw = payload.get("filters") or [payload.get("filter")]
    found = (
        _source(item.get("workflow_id"), item.get("node_id"))
        for item in raw
        if isinstance(item, dict)
    )
    return tuple(value for value in found if value is not None)


def _with_chart_data(nodes: list, changes: dict[str, object]) -> list:
    """A copy of ``nodes`` with ``changes`` on its HITL chart; None takes a field away."""
    updated = copy.deepcopy(nodes)
    chart = _hitl_chart(updated)
    if chart is not None:
        data = {**_node_data(chart), **changes}
        chart["data"] = {
            key: value for key, value in data.items() if key not in changes or value is not None
        }
    return updated


def with_hitl_widget_filters(nodes: list, filters: Iterable[HitlWidgetFilter]) -> list:
    """A copy of ``nodes`` whose HITL chart shows ``filters``; none shows every review."""
    chosen = tuple(dict.fromkeys(filters))
    first = chosen[0] if chosen else None
    return _with_chart_data(
        nodes,
        {
            WORKFLOW_FIELD: str(first.workflow_id) if first else None,
            NODE_FIELD: first.node_id if first else None,
            SOURCES_FIELD: [
                {"workflowId": str(value.workflow_id), "nodeId": value.node_id} for value in chosen
            ]
            if len(chosen) > 1
            else None,
        },
    )


def with_hitl_widget_layout(nodes: list, layout: str) -> list:
    """A copy of ``nodes`` whose HITL chart is drawn as ``layout``."""
    return _with_chart_data(nodes, {LAYOUT_FIELD: layout})


def added_filters(old_nodes: object, new_nodes: object) -> list[HitlWidgetFilter]:
    """The sources a save adds to the widget."""
    known = hitl_widget_filters(old_nodes)
    return [value for value in hitl_widget_filters(new_nodes) if value not in known]


def pending_for_widgets(
    own: dict[tuple[uuid.UUID, str], int],
    chosen: dict[tuple[uuid.UUID, str], int],
    widgets: Sequence[tuple[HitlWidgetFilter, ...]],
) -> int:
    """Pending reviews a page's HITL widgets show together, each review counted once.

    ``own`` counts the viewer's own queue, which a widget without sources shows; ``chosen``
    counts the chosen workflows the viewer can open, by ``(workflow_id, node_id)``. A source the
    viewer cannot open matches nothing in ``chosen``.
    """
    shown: set[tuple[uuid.UUID, str]] = set(own) if not all(widgets) else set()
    for value in (value for filters in widgets for value in filters):
        shown |= {
            key for key in chosen if key[0] == value.workflow_id and value.node_id in (None, key[1])
        }
    counts = {**own, **chosen}
    return sum(counts[key] for key in shown)
