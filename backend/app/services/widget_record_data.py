"""Per-record state of a dashboard widget, kept on its workflow's Chart Output node.

A text widget's checklist ticked on a detail page (a dashboard opened with ``?record=``)
belongs to that record, so it is stored under the node's ``recordData``:
``{"<record>": {"text": "<markdown>"}}``. The node holding it is the first Chart Output
node, the one the dashboards' markdown-task endpoints edit.

Only those two endpoints write ``recordData``. Every other save (canvas, AI fine-tune,
revert, Edit History) keeps the stored value through ``keep_stored_record_data``, and the
workflow snapshots sent to a model leave it out through ``without_record_data``.
"""

import copy
from typing import Any

RECORD_DATA_KEY = "recordData"
_CHART_OUTPUT_TYPE = "chartOutput"


def _is_chart_output(node: Any) -> bool:
    return isinstance(node, dict) and node.get("type") == _CHART_OUTPUT_TYPE


def _holder_index(nodes: list[Any]) -> int | None:
    """Index of the Chart Output node that holds ``recordData``, or None without one."""
    for index, node in enumerate(nodes):
        if _is_chart_output(node):
            return index
    return None


def _without_key(node: dict[str, Any]) -> dict[str, Any]:
    data = node.get("data")
    if not isinstance(data, dict) or RECORD_DATA_KEY not in data:
        return node
    return {**node, "data": {key: value for key, value in data.items() if key != RECORD_DATA_KEY}}


def record_text(node_data: Any, record: str | None) -> str | None:
    """The markdown a Chart Output node stores for ``record``, or None without an entry."""
    if record is None or not isinstance(node_data, dict):
        return None
    stored = node_data.get(RECORD_DATA_KEY)
    entry = stored.get(record) if isinstance(stored, dict) else None
    text = entry.get("text") if isinstance(entry, dict) else None
    return text if isinstance(text, str) else None


def stored_record_text(nodes: list[Any] | None, record: str) -> str | None:
    """The markdown the widget workflow ``nodes`` store for ``record``, or None."""
    node_list = list(nodes or [])
    index = _holder_index(node_list)
    return None if index is None else record_text(node_list[index].get("data"), record)


def with_record_text(nodes: list[Any] | None, record: str, text: str) -> list[Any]:
    """``nodes`` with ``text`` stored for ``record``; nothing else on the node changes."""
    result = list(nodes or [])
    index = _holder_index(result)
    if index is None:
        return result
    node = result[index]
    data = dict(node.get("data") or {})
    stored = data.get(RECORD_DATA_KEY)
    record_data = dict(stored) if isinstance(stored, dict) else {}
    entry = record_data.get(record)
    record_data[record] = {**(entry if isinstance(entry, dict) else {}), "text": text}
    data[RECORD_DATA_KEY] = record_data
    result[index] = {**node, "data": data}
    return result


def keep_stored_record_data(
    nodes: list[Any] | None, stored_nodes: list[Any] | None
) -> list[Any] | None:
    """``nodes`` as a save stores them: with the stored ``recordData``, never their own.

    A canvas opened before a tick, a model's graph or an old version would otherwise drop
    or roll back what viewers ticked on detail pages.
    """
    if nodes is None:
        return None
    stored_list = list(stored_nodes or [])
    holder = _holder_index(stored_list)
    stored_data = stored_list[holder].get("data") if holder is not None else None
    has_stored = isinstance(stored_data, dict) and RECORD_DATA_KEY in stored_data

    result = [_without_key(node) if _is_chart_output(node) else node for node in nodes]
    index = _holder_index(result)
    if has_stored and index is not None:
        node = result[index]
        data = dict(node.get("data") or {})
        data[RECORD_DATA_KEY] = copy.deepcopy(stored_data[RECORD_DATA_KEY])
        result[index] = {**node, "data": data}
    return result


def without_record_data(nodes: Any) -> Any:
    """``nodes`` without per-record state, for a workflow snapshot sent to a model."""
    if not isinstance(nodes, list):
        return nodes
    return [_without_key(node) if _is_chart_output(node) else node for node in nodes]


def workflow_without_record_data(workflow: Any) -> Any:
    """A workflow dict whose ``nodes`` carry no per-record state."""
    if not isinstance(workflow, dict) or not isinstance(workflow.get("nodes"), list):
        return workflow
    return {**workflow, "nodes": without_record_data(workflow["nodes"])}
