"""Every change to an agent's memory leaves a trail line naming who made it; content stays out."""

import unittest
import uuid
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException

from app.api.agent_memory import (
    ai_insert_memory,
    clear_memory_graph,
    delete_memory_edge,
    delete_memory_node,
)
from app.models.agent_memory_schemas import MemoryAiInsertRequest
from tests.route_requests import json_request

API = "app.api.agent_memory"


def _found(row: object) -> MagicMock:
    result = MagicMock()
    result.scalar_one_or_none.return_value = row
    return result


class MemoryAuditTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.workflow_id = uuid.uuid4()
        self.user = MagicMock()
        self.user.id = uuid.uuid4()
        self.audit = MagicMock()
        self.write_guard = AsyncMock(return_value=None)
        for patcher in (
            patch(f"{API}.audit", self.audit),
            patch(f"{API}.get_workflow_for_user", AsyncMock(return_value=MagicMock())),
            patch(f"{API}.require_workflow_write", self.write_guard),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def _line(self) -> dict[str, Any]:
        self.audit.assert_called_once()
        line = self.audit.call_args.kwargs
        self.assertIs(line["actor"], self.user)
        self.assertEqual((line["target_type"], line["target_id"]), ("workflow", self.workflow_id))
        return line

    async def test_clearing_names_the_agent_and_what_went(self) -> None:
        db = AsyncMock()
        db.execute = AsyncMock(side_effect=[MagicMock(rowcount=3), MagicMock(rowcount=2)])
        await clear_memory_graph(self.workflow_id, "agent-1", db, self.user)
        line = self._line()
        self.assertEqual(line["action"], "agent_memory.clear")
        self.assertEqual(
            (line["canvas_node_id"], line["deleted_nodes"], line["deleted_edges"]),
            ("agent-1", 2, 3),
        )

    async def test_deleting_an_entity_or_a_relationship_is_on_the_trail(self) -> None:
        node = MagicMock(id=uuid.uuid4(), canvas_node_id="agent-1")
        db = AsyncMock()
        db.execute = AsyncMock(side_effect=[_found(node), MagicMock()])
        await delete_memory_node(self.workflow_id, node.id, db, self.user)
        self.assertEqual(self._line()["action"], "agent_memory.node_delete")
        self.audit.reset_mock()
        edge = MagicMock(id=uuid.uuid4(), canvas_node_id="agent-1")
        db.execute = AsyncMock(side_effect=[_found(edge), MagicMock()])
        await delete_memory_edge(self.workflow_id, edge.id, db, self.user)
        line = self._line()
        self.assertEqual(
            (line["action"], line["memory_edge_id"]), ("agent_memory.edge_delete", edge.id)
        )

    async def test_an_ai_insert_records_counts_and_never_the_text(self) -> None:
        body = MemoryAiInsertRequest(
            text="Ada works for Acme.", credential_id=uuid.uuid4(), model="gpt-test"
        )
        result = MagicMock(entities_applied=2, relationships_applied=1)
        with patch(f"{API}.insert_memory_text", AsyncMock(return_value=result)):
            await ai_insert_memory(
                self.workflow_id, "agent-1", body, json_request(), AsyncMock(), self.user
            )
        line = self._line()
        self.assertEqual(
            (line["action"], line["entities_applied"], line["relationships_applied"]),
            ("agent_memory.ai_insert", 2, 1),
        )
        self.assertNotIn("Ada works for Acme.", repr(line))

    async def test_a_refused_change_writes_no_line(self) -> None:
        self.write_guard.side_effect = HTTPException(status_code=403, detail="read-only")
        with self.assertRaises(HTTPException):
            await clear_memory_graph(self.workflow_id, "agent-1", AsyncMock(), self.user)
        self.audit.assert_not_called()
