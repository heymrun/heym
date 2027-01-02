"""The Edit History chat tool is offered, read-only, and cannot write a comment."""

import json
import unittest
import uuid
from unittest.mock import AsyncMock, MagicMock

from app.api import ai_assistant
from app.services import mcp_chat_service
from app.services.chat_reply_versions import is_action_tool
from app.services.workflow_edit_history_tool import (
    TOOL_DEFINITION,
    TOOL_NAME,
    get_workflow_edit_history,
)


class WorkflowEditHistoryToolTests(unittest.IsolatedAsyncioTestCase):
    def test_the_chat_offers_it_and_explains_it(self) -> None:
        names = [tool["function"]["name"] for tool in ai_assistant.DASHBOARD_CHAT_TOOLS]
        self.assertIn(TOOL_NAME, names)
        self.assertIn(TOOL_NAME, ai_assistant.DASHBOARD_CHAT_SYSTEM_PROMPT)
        self.assertIn("edit history", mcp_chat_service.MCP_CHAT_TOOL_DESCRIPTION)

    def test_it_only_reads(self) -> None:
        self.assertFalse(is_action_tool(TOOL_NAME))
        self.assertEqual(
            set(TOOL_DEFINITION["function"]["parameters"]["properties"]),
            {"workflow_id", "limit", "offset"},
        )

    def test_no_chat_tool_takes_a_version_comment(self) -> None:
        for tool in ai_assistant.DASHBOARD_CHAT_TOOLS:
            properties = tool["function"]["parameters"].get("properties", {})
            self.assertNotIn("edit_comment", properties)
            self.assertNotIn("version_comment", properties)

    async def test_an_invalid_id_is_an_error(self) -> None:
        db = MagicMock()
        db.execute = AsyncMock()
        for args in ({}, {"workflow_id": "nope"}):
            self.assertEqual(
                await get_workflow_edit_history(db, uuid.uuid4(), args),
                {"error": "Invalid workflow_id"},
            )
        db.execute.assert_not_awaited()

    def test_the_step_is_summarized(self) -> None:
        summarize = ai_assistant._summarize_tool_result
        self.assertEqual(
            summarize(TOOL_NAME, json.dumps({"total_edits": 12, "returned": 5})),
            "12 edit(s), 5 listed",
        )
        self.assertIn("Error", summarize(TOOL_NAME, json.dumps({"error": "no access"})))


if __name__ == "__main__":
    unittest.main()
