"""Heym tells Work which chat conversation a tool call comes from."""

import unittest
import uuid
from unittest.mock import MagicMock, patch

import httpx

from app.services import work_assistant


class ConversationHeaderTests(unittest.IsolatedAsyncioTestCase):
    async def _call(self, conversation_id: uuid.UUID | None) -> httpx.Request:
        seen: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return httpx.Response(200, json={"ok": True})

        link = MagicMock(work_url="https://work.test", key_hash="h")
        tool = MagicMock(long_running=False)
        tool.name = "send_space_message"
        with (
            patch.object(work_assistant, "_TRANSPORT", httpx.MockTransport(handler)),
            patch.object(work_assistant, "mint_assistant_token", return_value="tok"),
        ):
            await work_assistant.call_tool(
                link, MagicMock(), tool, {}, conversation_id=conversation_id
            )
        return seen[0]

    async def test_header_names_the_conversation(self) -> None:
        conversation_id = uuid.uuid4()
        request = await self._call(conversation_id)
        self.assertEqual(request.headers["X-Heym-Conversation-Id"], str(conversation_id))

    async def test_no_conversation_no_header(self) -> None:
        request = await self._call(None)
        self.assertNotIn("X-Heym-Conversation-Id", request.headers)
