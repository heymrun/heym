"""A workflow over the size of one tool result comes back as an outline, then node by node."""

import json
import unittest
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from app.api import ai_assistant
from app.services.workflow_read import read_workflow

LIMIT = 10_000


def _node(node_id: str, chars: int) -> dict:
    return {
        "id": node_id,
        "type": "agent",
        "position": {"x": 0, "y": 0},
        "data": {"label": f"{node_id} label", "systemInstruction": "x" * chars},
    }


def _workflow(*sizes: int) -> dict:
    nodes = [_node(f"n{index}", size) for index, size in enumerate(sizes)]
    edges = [
        {"id": f"e{index}", "source": f"n{index}", "target": f"n{index + 1}"}
        for index in range(len(nodes) - 1)
    ]
    return {"name": "Large", "description": "d", "nodes": nodes, "edges": edges}


class ReadWorkflowTests(unittest.TestCase):
    def test_a_workflow_that_fits_comes_back_whole(self) -> None:
        workflow = _workflow(10, 10)

        self.assertEqual(read_workflow(workflow, [], LIMIT), workflow)

    def test_a_large_workflow_comes_back_as_an_outline(self) -> None:
        outline = read_workflow(_workflow(6000, 6000), [], LIMIT)

        self.assertTrue(outline["too_large"])
        self.assertIn("node_ids", outline["note"])
        self.assertEqual([node["id"] for node in outline["nodes"]], ["n0", "n1"])
        self.assertGreater(outline["nodes"][0]["chars"], 6000)
        self.assertNotIn("data", outline["nodes"][0])
        self.assertEqual(outline["edges"], [{"id": "e0", "source": "n0", "target": "n1"}])

    def test_named_nodes_come_back_in_full_by_id_or_label(self) -> None:
        workflow = _workflow(6000, 6000, 20)

        read = read_workflow(workflow, ["n1", "n2 label", "ghost"], LIMIT)

        self.assertEqual(read["nodes"], [workflow["nodes"][1], workflow["nodes"][2]])
        self.assertEqual(read["not_found"], ["ghost"])

    def test_too_many_named_nodes_come_back_as_their_outline(self) -> None:
        read = read_workflow(_workflow(6000, 6000, 20), ["n0", "n1"], LIMIT)

        self.assertTrue(read["too_large"])
        self.assertEqual([node["id"] for node in read["nodes"]], ["n0", "n1"])

    def test_one_node_over_the_limit_is_cut_and_says_so(self) -> None:
        read = read_workflow(_workflow(30_000), ["n0"], LIMIT)

        self.assertLessEqual(len(json.dumps(read)), LIMIT)
        self.assertIn("cut", read["note"])
        self.assertIn("[truncated]", read["nodes"][0]["data"]["systemInstruction"])


class DefinitionToolTests(unittest.IsolatedAsyncioTestCase):
    async def test_the_answer_for_a_large_workflow_survives_the_result_cap(self) -> None:
        large = _workflow(60_000, 60_000)
        workflow = SimpleNamespace(**large)
        with patch.object(ai_assistant, "get_workflow_for_user", AsyncMock(return_value=workflow)):
            whole = await ai_assistant.get_workflow_definition_tool(
                AsyncMock(), uuid.uuid4(), str(uuid.uuid4()), full_details=True
            )
            one = await ai_assistant.get_workflow_definition_tool(
                AsyncMock(), uuid.uuid4(), str(uuid.uuid4()), node_ids=["n1"]
            )

        for_model = json.loads(
            ai_assistant._sanitize_tool_result_for_llm(whole, "get_workflow_definition")
        )
        self.assertEqual([node["id"] for node in for_model["nodes"]], ["n0", "n1"])
        self.assertIn(
            "outline", ai_assistant._summarize_tool_result("get_workflow_definition", whole)
        )
        node = json.loads(
            ai_assistant._sanitize_tool_result_for_llm(one, "get_workflow_definition")
        )["nodes"][0]
        self.assertEqual(len(node["data"]["systemInstruction"]), 60_000)
