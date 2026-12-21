"""Change blocks: partial edits of a workflow graph.

A model that changes one field of a large workflow should not write the whole graph again.
It sends change blocks instead, and this module applies them to the current nodes and edges.
Chat build mode (`patch_workflow`) uses it directly; the canvas assistant's replies go through
`frontend/src/lib/workflowPatch.ts`, which follows the same rules. Both run the cases in
`backend/tests/fixtures/workflow_patch_cases.json`, so change the two together.

Changes apply in order and all or nothing: the first one that does not fit raises
`WorkflowPatchError`, which names the change and what to do about it.
"""

import copy
import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

from app.services.generated_node_match import node_label

_NEW_NODE_GAP = 300
_MAX_LISTED_LABELS = 60

_CHANGE_BLOCK_OPS = """Each change block is one JSON object with an `op`:
- {"op": "update_node", "id": "<node id>", "set": {"<field>": <value>}, "unset": ["<field>"]}: \
set or remove fields of the node's `data`. A field is a key of `data`, or a path into it such \
as `tools.0.code`. Fields you do not name stay as they are.
- {"op": "replace_text", "id": "<node id>", "field": "<field>", "old_text": "...", \
"new_text": "..."}: replace one passage of a long text field, such as a system prompt or code. \
Copy `old_text` exactly from the current value and make it long enough to occur once, or add \
"replace_all": true.
- {"op": "add_node", "node": {<a complete node>}}: add a node with an unused id.
- {"op": "remove_node", "id": "<node id>"}: remove a node and its edges.
- {"op": "add_edge", "edge": {"source": "<node id>", "target": "<node id>", "sourceHandle": "..."}}: \
connect two nodes. Leave the handles out where the DSL does not need them.
- {"op": "remove_edge", "id": "<edge id>"}, or `source` and `target` instead of `id`."""
_RENAME_OP = """
- {"op": "update_workflow", "name": "...", "description": "..."}: rename or describe the workflow."""
_CHANGE_BLOCK_NOTES = """
`id` may also be the node's exact label. Changes apply in order. When you change a label, also \
update the expressions that use it."""
CHANGE_BLOCK_RULES = _CHANGE_BLOCK_OPS + _RENAME_OP + _CHANGE_BLOCK_NOTES

# The canvas applies nodes and edges only; the user names the workflow in the editor.
_CANVAS_PATCH_PROMPT = """

## Changing the Workflow on the Canvas

The canvas already holds the workflow under Current Workflow Context. Do not write it again. \
Send only what changes, as change blocks in a fenced block tagged `heym-patch`:

```heym-patch
{"changes": [{"op": "update_node", "id": "node_2", "set": {"temperature": 0.2}}]}
```

One answer may hold several `heym-patch` blocks. The editor applies them in order, all or none. \
These rules override every instruction above to return the complete workflow, in YOLO mode too: \
where an instruction asks for a workflow JSON block, `heym-patch` blocks take its place.

{RULES}

Return the complete workflow in one ```json block only when the user wants a different workflow \
in its place or when most of its nodes change. Never send both kinds in one answer. Outside the \
blocks, say in one or two sentences what changed. When the user only asks something, such as what \
the workflow does, answer in words and send neither.
"""


def canvas_patch_prompt(current_workflow: dict[str, Any] | None) -> str:
    """How the canvas assistant edits the workflow it was given; empty for an empty canvas."""
    if not current_workflow or not current_workflow.get("nodes"):
        return ""
    rules = _CHANGE_BLOCK_OPS + _CHANGE_BLOCK_NOTES
    return _CANVAS_PATCH_PROMPT.replace("{RULES}", rules)


class WorkflowPatchError(ValueError):
    """A change that does not fit the workflow; nothing was applied."""


@dataclass
class WorkflowPatchResult:
    """The workflow after the changes, and what they touched."""

    name: str
    description: str
    nodes: list[dict[str, Any]]
    edges: list[dict[str, Any]]
    # Added and edited nodes. Removed ones are gone from `nodes`.
    changed_node_ids: set[str] = field(default_factory=set)
    # Nodes or edges came or went, so the layout may need another look.
    structure_changed: bool = False
    summary: list[str] = field(default_factory=list)


def parse_changes(raw: object) -> list[dict[str, Any]]:
    """The change blocks of a tool call: a list, one block, or either as a JSON string."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise WorkflowPatchError(f"changes is not valid JSON ({exc.msg}).") from exc
    if isinstance(raw, dict):
        raw = raw["changes"] if isinstance(raw.get("changes"), list) else [raw]
    if not isinstance(raw, list) or not raw:
        raise WorkflowPatchError("Pass changes as a list with at least one change block.")
    if not all(isinstance(item, dict) for item in raw):
        raise WorkflowPatchError("Every change block must be a JSON object with an op.")
    return raw


def apply_workflow_patch(
    *,
    name: str,
    description: str,
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    changes: list[dict[str, Any]],
) -> WorkflowPatchResult:
    """Apply change blocks to a copy of the workflow.

    Raises:
        WorkflowPatchError: a change does not fit; the given graph is untouched either way.
    """
    result = WorkflowPatchResult(
        name=name,
        description=description,
        nodes=copy.deepcopy(nodes),
        edges=copy.deepcopy(edges),
    )
    for number, change in enumerate(changes, start=1):
        op = str(change.get("op") or "")
        handler = _HANDLERS.get(op)
        if handler is None:
            raise WorkflowPatchError(
                f"Change {number}: unknown op {op!r}. Use one of {', '.join(_HANDLERS)}."
            )
        try:
            result.summary.append(handler(result, change))
        except WorkflowPatchError as exc:
            raise WorkflowPatchError(f"Change {number} ({op}): {exc}") from exc
    result.changed_node_ids &= {str(node.get("id")) for node in result.nodes}
    return result


def _find_node(result: WorkflowPatchResult, ref: object) -> dict[str, Any]:
    """The node with this id or, failing that, this exact label."""
    wanted = str(ref or "").strip()
    if not wanted:
        raise WorkflowPatchError("name the node with `id`.")
    for node in result.nodes:
        if str(node.get("id")) == wanted:
            return node
    labelled = [node for node in result.nodes if node_label(node) == wanted]
    if len(labelled) == 1:
        return labelled[0]
    if labelled:
        ids = ", ".join(str(node.get("id")) for node in labelled)
        raise WorkflowPatchError(f"several nodes are labelled {wanted!r}. Use an id: {ids}.")
    known = [f"{node_label(node) or node.get('type')} ({node.get('id')})" for node in result.nodes]
    listed = ", ".join(known[:_MAX_LISTED_LABELS])
    raise WorkflowPatchError(f"there is no node {wanted!r}. The workflow has: {listed}.")


def _node_data(node: dict[str, Any]) -> dict[str, Any]:
    data = node.get("data")
    if not isinstance(data, dict):
        data = {}
        node["data"] = data
    return data


def _steps(data: dict[str, Any], path: str) -> list[str]:
    """The keys to follow: a key of `data` as it is, or a dotted path into it."""
    if not path:
        raise WorkflowPatchError("name the field.")
    path = path.removeprefix("data.") if "data" not in data else path
    return [path] if path in data else path.split(".")


def _index(container: list[Any], step: str, path: str, *, append: bool = False) -> int:
    last = len(container) if append else len(container) - 1
    if not step.isdecimal() or int(step) > last:
        raise WorkflowPatchError(f"{path!r}: {step!r} is not a position in a list of {last + 1}.")
    return int(step)


def _container(data: dict[str, Any], steps: list[str], path: str, *, create: bool) -> Any:
    """What holds the last step of the path."""
    current: Any = data
    for step, following in zip(steps, steps[1:], strict=False):
        if isinstance(current, list):
            current = current[_index(current, step, path)]
        elif isinstance(current, dict):
            if step not in current:
                # A missing list is set whole; only objects are made on the way.
                if not create or following.isdecimal():
                    raise WorkflowPatchError(f"the node has no field {path!r}.")
                current[step] = {}
            current = current[step]
        else:
            raise WorkflowPatchError(f"{path!r} does not lead into an object or a list.")
    if not isinstance(current, dict | list):
        raise WorkflowPatchError(f"{path!r} does not lead into an object or a list.")
    return current


def _set_field(data: dict[str, Any], path: str, value: Any) -> None:
    steps = _steps(data, path)
    container = _container(data, steps, path, create=True)
    if isinstance(container, list):
        position = _index(container, steps[-1], path, append=True)
        container[position : position + 1] = [value]
    else:
        container[steps[-1]] = value


def _unset_field(data: dict[str, Any], path: str) -> None:
    steps = _steps(data, path)
    container = _container(data, steps, path, create=False)
    if isinstance(container, list):
        del container[_index(container, steps[-1], path)]
    else:
        container.pop(steps[-1], None)


def _named(node: dict[str, Any]) -> str:
    return node_label(node) or str(node.get("id"))


def _update_node(result: WorkflowPatchResult, change: dict[str, Any]) -> str:
    node = _find_node(result, change.get("id"))
    fields = change.get("set") if isinstance(change.get("set"), dict) else {}
    removed = change.get("unset") if isinstance(change.get("unset"), list) else []
    if not fields and not removed:
        raise WorkflowPatchError("pass the new values in `set`, or fields to remove in `unset`.")
    data = _node_data(node)
    before = _named(node)
    for path, value in fields.items():
        _set_field(data, str(path), copy.deepcopy(value))
    for path in removed:
        _unset_field(data, str(path))
    result.changed_node_ids.add(str(node.get("id")))
    return f"Updated {before}: {', '.join([*map(str, fields), *map(str, removed)])}"


def _replace_text(result: WorkflowPatchResult, change: dict[str, Any]) -> str:
    node = _find_node(result, change.get("id"))
    path = str(change.get("field") or "")
    old, new = change.get("old_text"), change.get("new_text")
    if not isinstance(old, str) or not old or not isinstance(new, str):
        raise WorkflowPatchError("pass old_text and new_text as text; old_text is not empty.")
    data = _node_data(node)
    steps = _steps(data, path)
    container = _container(data, steps, path, create=False)
    if isinstance(container, list):
        key: Any = _index(container, steps[-1], path)
        current = container[key]
    else:
        key = steps[-1]
        current = container.get(key)
    if not isinstance(current, str):
        raise WorkflowPatchError(f"{path!r} is not a text field of {_named(node)}.")
    count = current.count(old)
    if count == 0:
        raise WorkflowPatchError(
            f"old_text does not occur in {path!r} of {_named(node)}. Read the node again and copy "
            "the passage exactly."
        )
    if count > 1 and change.get("replace_all") is not True:
        raise WorkflowPatchError(
            f"old_text occurs {count} times in {path!r} of {_named(node)}. Copy a longer passage "
            "or pass replace_all."
        )
    container[key] = current.replace(old, new)
    result.changed_node_ids.add(str(node.get("id")))
    return f"Updated {_named(node)}: {path}"


def _add_node(result: WorkflowPatchResult, change: dict[str, Any]) -> str:
    raw = change.get("node")
    if not isinstance(raw, dict) or not raw.get("id") or not raw.get("type"):
        raise WorkflowPatchError("pass the complete node in `node`, with its id and type.")
    node = copy.deepcopy(raw)
    node["id"] = str(node["id"])
    if any(str(other.get("id")) == node["id"] for other in result.nodes):
        raise WorkflowPatchError(f"the id {node['id']!r} is taken. Use update_node or another id.")
    _node_data(node)
    if not isinstance(node.get("position"), dict):
        node["position"] = _free_position(result.nodes)
    result.nodes.append(node)
    result.changed_node_ids.add(node["id"])
    result.structure_changed = True
    return f"Added {_named(node)}"


def _free_position(nodes: list[dict[str, Any]]) -> dict[str, float]:
    """Right of the rightmost node, level with it."""
    placed = [node["position"] for node in nodes if isinstance(node.get("position"), dict)]
    if not placed:
        return {"x": 0, "y": 0}
    rightmost = max(placed, key=lambda position: position.get("x") or 0)
    return {"x": (rightmost.get("x") or 0) + _NEW_NODE_GAP, "y": rightmost.get("y") or 0}


def _remove_node(result: WorkflowPatchResult, change: dict[str, Any]) -> str:
    node = _find_node(result, change.get("id"))
    node_id = str(node.get("id"))
    result.nodes = [other for other in result.nodes if other is not node]
    result.edges = [
        edge
        for edge in result.edges
        if node_id not in (str(edge.get("source")), str(edge.get("target")))
    ]
    result.structure_changed = True
    return f"Removed {_named(node)}"


def _handles(edge: dict[str, Any]) -> tuple[str, str]:
    return str(edge.get("sourceHandle") or ""), str(edge.get("targetHandle") or "")


def _add_edge(result: WorkflowPatchResult, change: dict[str, Any]) -> str:
    raw = change.get("edge")
    if not isinstance(raw, dict):
        raise WorkflowPatchError("pass the connection in `edge`, with its source and target.")
    source = _find_node(result, raw.get("source"))
    target = _find_node(result, raw.get("target"))
    edge = {**copy.deepcopy(raw), "source": str(source["id"]), "target": str(target["id"])}
    text = f"Connected {_named(source)} to {_named(target)}"
    for other in result.edges:
        same_ends = (str(other.get("source")), str(other.get("target"))) == (
            edge["source"],
            edge["target"],
        )
        if same_ends and _handles(other) == _handles(edge):
            return text
    taken = {str(other.get("id")) for other in result.edges}
    edge_id = str(edge.get("id") or f"edge_{edge['source']}_{edge['target']}")
    base, number = edge_id, 2
    while edge_id in taken:
        edge_id, number = f"{base}_{number}", number + 1
    edge["id"] = edge_id
    result.edges.append(edge)
    result.structure_changed = True
    return text


def _remove_edge(result: WorkflowPatchResult, change: dict[str, Any]) -> str:
    edge_id = str(change.get("id") or "")
    if edge_id:
        gone = [edge for edge in result.edges if str(edge.get("id")) == edge_id]
    else:
        source = str(_find_node(result, change.get("source")).get("id"))
        target = str(_find_node(result, change.get("target")).get("id"))
        handle = change.get("sourceHandle")
        gone = [
            edge
            for edge in result.edges
            if (str(edge.get("source")), str(edge.get("target"))) == (source, target)
            and (handle is None or edge.get("sourceHandle") == handle)
        ]
    if not gone:
        raise WorkflowPatchError("there is no such edge.")
    result.edges = [edge for edge in result.edges if not any(edge is item for item in gone)]
    result.structure_changed = True
    return "Removed a connection"


def _update_workflow(result: WorkflowPatchResult, change: dict[str, Any]) -> str:
    name, description = change.get("name"), change.get("description")
    if not isinstance(name, str) and not isinstance(description, str):
        raise WorkflowPatchError("pass a name or a description.")
    if isinstance(name, str) and name.strip():
        result.name = name.strip()[:255]
    if isinstance(description, str):
        result.description = description.strip()[:1000]
    return "Updated the workflow's name or description"


_HANDLERS: dict[str, Callable[[WorkflowPatchResult, dict[str, Any]], str]] = {
    "update_node": _update_node,
    "replace_text": _replace_text,
    "add_node": _add_node,
    "remove_node": _remove_node,
    "add_edge": _add_edge,
    "remove_edge": _remove_edge,
    "update_workflow": _update_workflow,
}


def changes_in(objects: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Every change block in a reply's JSON objects, in the order written."""
    return [
        change
        for item in objects
        if isinstance(item.get("changes"), list)
        for change in item["changes"]
        if isinstance(change, dict)
    ]


def written_nodes(
    nodes: list[dict[str, Any]], patched: WorkflowPatchResult | None
) -> list[dict[str, Any]]:
    """The nodes a model wrote: all of a whole workflow, the changed ones of a patch."""
    if patched is None:
        return nodes
    return [node for node in nodes if str(node.get("id")) in patched.changed_node_ids]


def with_checked_nodes(
    nodes: list[dict[str, Any]], checked: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """`nodes` with the checked versions in their places; the others stay as they are."""
    by_id = {str(node.get("id")): node for node in checked}
    return [by_id.get(str(node.get("id")), node) for node in nodes]
