"""Stop clears a solo queue, and keeps and pauses a team's: it holds other people's messages."""

import unittest
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

from app.api import chats


class StopQueueTests(unittest.IsolatedAsyncioTestCase):
    async def _cancel(self, team_id: uuid.UUID | None) -> tuple[MagicMock, AsyncMock, AsyncMock]:
        conversation = MagicMock(
            id=uuid.uuid4(), team_id=team_id, is_running=True, queue_paused_by_message_id=None
        )
        latest = uuid.uuid4()
        db = AsyncMock()
        db.execute.return_value = MagicMock(scalar_one_or_none=MagicMock(return_value=latest))
        clear = AsyncMock()
        publish = AsyncMock()
        with (
            patch.object(chats, "_get_conversation_or_404", AsyncMock(return_value=conversation)),
            patch.object(chats, "_clear_queue_items", clear),
            patch.object(chats.registry, "publish", publish),
            patch.object(chats, "request_chat_cancel", MagicMock(return_value=True)),
        ):
            await chats.cancel_conversation_stream(conversation.id, MagicMock(), db)
        conversation.latest = latest
        return conversation, clear, publish

    async def test_solo_stop_clears_the_queue(self) -> None:
        conversation, clear, publish = await self._cancel(None)
        clear.assert_awaited_once()
        self.assertFalse(conversation.is_running)
        self.assertEqual(publish.await_args.args[1], {"type": "queue_cleared"})

    async def test_team_stop_keeps_and_pauses_the_queue(self) -> None:
        conversation, clear, publish = await self._cancel(uuid.uuid4())
        clear.assert_not_awaited()
        self.assertEqual(conversation.queue_paused_by_message_id, conversation.latest)
        self.assertFalse(conversation.is_running)
        self.assertEqual(publish.await_args.args[1], {"type": "queue_paused"})
