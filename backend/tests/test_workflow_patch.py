"""Change blocks: the shared cases of the backend and the canvas, and how a call is read."""

import copy
import json
import unittest
from pathlib import Path
from typing import Any

from app.services.workflow_patch import (
    WorkflowPatchError,
    WorkflowPatchResult,
    apply_workflow_patch,
    parse_changes,
)

FIXTURE = json.loads(
    (Path(__file__).parent / "fixtures" / "workflow_patch_cases.json").read_text(encoding="utf-8")
)


def _apply(changes: list[dict[str, Any]], workflow: dict[str, Any]) -> WorkflowPatchResult:
    return apply_workflow_patch(
        name=workflow["name"],
        description=workflow["description"],
        nodes=workflow["nodes"],
        edges=workflow["edges"],
        changes=changes,
    )


class SharedCaseTests(unittest.TestCase):
    def test_every_case_applies_as_the_canvas_does(self) -> None:
        for case in FIXTURE["cases"]:
            with self.subTest(case["name"]):
                result = _apply(case["changes"], FIXTURE["workflow"])

                self.assertEqual(result.changed_node_ids, set(case["changed"]))
                self.assertEqual(result.structure_changed, case["structure_changed"])
                self.assertEqual(len(result.summary), len(case["changes"]))
                graph = {
                    "name": result.name,
                    "description": result.description,
                    "nodes": result.nodes,
                    "edges": result.edges,
                }
                for *path, expected in case["expect"]:
                    value: Any = graph
                    for step in path:
                        value = value[step]
                    self.assertEqual(value, expected)

    def test_every_refusal_names_the_change_and_leaves_the_graph_alone(self) -> None:
        for case in FIXTURE["refusals"]:
            with self.subTest(case["name"]):
                workflow = copy.deepcopy(FIXTURE["workflow"])

                with self.assertRaises(WorkflowPatchError) as caught:
                    _apply(case["changes"], workflow)

                self.assertIn(case["message"], str(caught.exception))
                self.assertEqual(workflow, FIXTURE["workflow"])


class ParseChangesTests(unittest.TestCase):
    def test_a_list_one_block_and_json_text_all_work(self) -> None:
        block = {"op": "remove_node", "id": "done"}

        for raw in ([block], block, {"changes": [block]}, json.dumps([block])):
            self.assertEqual(parse_changes(raw), [block])

    def test_anything_else_is_refused(self) -> None:
        for raw in (None, [], "nope", ["op"], 3):
            with self.assertRaises(WorkflowPatchError):
                parse_changes(raw)
