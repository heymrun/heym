"""Reading a workflow within the size limit of one tool result.

A workflow over the limit used to come back as a one-line summary, so a model asked to edit it
never saw it. It now comes back as an outline with the size of each node, and the model reads
the nodes it needs by id or label.
"""

import json
from typing import Any

from app.services.generated_node_match import node_label
from app.services.text_truncation import TRUNCATED_MARKER, keep_head_and_tail

# The rest of the result: name, description, edges and the notes below.
_ENVELOPE_CHARS = 2_000
_MIN_FIELD_CHARS = 2_000

TOO_LARGE = (
    "The workflow is too large to return at once, so this is its outline with each node's size "
    "in characters. Call get_workflow_definition again with node_ids for the nodes you need, "
    "at most {limit} characters together. To change them, patch_workflow needs only the changes."
)
LONG_FIELDS_CUT = (
    "This node is larger than one result. Its long fields are cut where "
    f"{TRUNCATED_MARKER.strip()} stands; the stored values are complete. Never copy the marker "
    "into a change."
)


def _size(value: Any) -> int:
    return len(json.dumps(value, default=str))


def outline_node(node: dict[str, Any]) -> dict[str, Any]:
    """A node without its data: what it is and how large it is."""
    return {
        "id": node.get("id"),
        "type": node.get("type"),
        "label": node_label(node),
        "chars": _size(node),
    }


def _cut_strings(value: Any, max_chars: int) -> Any:
    if isinstance(value, str):
        return keep_head_and_tail(value, max_chars, TRUNCATED_MARKER)
    if isinstance(value, list):
        return [_cut_strings(item, max_chars) for item in value]
    if isinstance(value, dict):
        return {key: _cut_strings(item, max_chars) for key, item in value.items()}
    return value


def _fit_node(node: dict[str, Any], limit: int) -> dict[str, Any]:
    """The node with its long text fields cut until it fits."""
    max_chars = limit
    cut = node
    while _size(cut) > limit and max_chars > _MIN_FIELD_CHARS:
        max_chars //= 2
        cut = _cut_strings(node, max_chars)
    return cut


def read_workflow(content: dict[str, Any], node_refs: list[str], max_chars: int) -> dict[str, Any]:
    """The whole workflow, or the named nodes, or an outline when that is over `max_chars`."""
    nodes = [node for node in content.get("nodes") or [] if isinstance(node, dict)]
    if not node_refs:
        if _size(content) <= max_chars:
            return content
        return _outline(content, nodes, max_chars)

    wanted = set(node_refs)
    picked = [node for node in nodes if str(node.get("id")) in wanted or node_label(node) in wanted]
    known = {str(node.get("id")) for node in picked} | {node_label(node) for node in picked}
    missing = [ref for ref in node_refs if ref not in known]
    limit = max_chars - _ENVELOPE_CHARS
    result: dict[str, Any] = {"name": content.get("name"), "nodes": picked}
    if missing:
        result["not_found"] = missing
    if _size(picked) <= limit:
        return result
    if len(picked) == 1:
        return {**result, "nodes": [_fit_node(picked[0], limit)], "note": LONG_FIELDS_CUT}
    return _outline(content, picked, max_chars)


def _outline(
    content: dict[str, Any], nodes: list[dict[str, Any]], max_chars: int
) -> dict[str, Any]:
    shown = {str(node.get("id")) for node in nodes}
    return {
        "name": content.get("name"),
        "description": content.get("description") or "",
        "too_large": True,
        "note": TOO_LARGE.format(limit=max_chars - _ENVELOPE_CHARS),
        "nodes": [outline_node(node) for node in nodes],
        "edges": [
            {
                key: edge[key]
                for key in ("id", "source", "target", "sourceHandle", "targetHandle")
                if edge.get(key)
            }
            for edge in content.get("edges") or []
            if isinstance(edge, dict)
            and (str(edge.get("source")) in shown or str(edge.get("target")) in shown)
        ],
    }
