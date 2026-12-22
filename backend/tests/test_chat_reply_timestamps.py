"""A saved chat reply carries the time it was saved, not the time its turn started.

`DashboardMessage.created_at` defaults to PostgreSQL's `now()`, which is the start of the
transaction. The turn's session opens when the turn starts, so without an explicit value a reply
would read as sent together with its question. The chat bubbles show this time and the reply
duration, so both save paths set it, and `assistant_done` reports it to the live view.
"""

import asyncio
import uuid
from collections.abc import AsyncGenerator
from datetime import datetime, timezone
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, patch

from app.api import chats
from app.api.chat_work import ChatWorkTools


class ChatReplyTimestampTests(IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        work_patcher = patch.object(ChatWorkTools, "load", AsyncMock(return_value=None))
        work_patcher.start()
        self.addCleanup(work_patcher.stop)

    async def test_finished_reply_is_stamped_when_it_is_saved(self) -> None:
        async def finished_stream(*_args: object, **_kwargs: object) -> AsyncGenerator[str]:
            yield 'data: {"type":"content","text":"Full reply"}\n\n'

        saved, events, started, ended = await self._run_turn(finished_stream)

        self._assert_stamped(saved, started, ended)
        done = [event for event in events if event.get("type") == "assistant_done"]
        self.assertEqual(len(done), 1)
        self.assertEqual(done[0]["created_at"], saved.created_at.isoformat())

    async def test_cancelled_reply_is_stamped_when_it_is_saved(self) -> None:
        async def cancelled_stream(*_args: object, **_kwargs: object) -> AsyncGenerator[str]:
            yield 'data: {"type":"content","text":"Partial reply"}\n\n'
            raise asyncio.CancelledError

        saved, events, started, ended = await self._run_turn(cancelled_stream, cancelled=True)

        self._assert_stamped(saved, started, ended)
        self.assertTrue(events[-1]["cancelled"])
        self.assertEqual(events[-1]["created_at"], saved.created_at.isoformat())

    async def test_turn_without_a_reply_reports_no_time(self) -> None:
        async def empty_stream(*_args: object, **_kwargs: object) -> AsyncGenerator[str]:
            if False:
                yield ""

        saved, events, _started, _ended = await self._run_turn(empty_stream)

        self.assertIsNone(saved)
        done = [event for event in events if event.get("type") == "assistant_done"]
        self.assertNotIn("created_at", done[0])

    def _assert_stamped(self, saved: object, started: datetime, ended: datetime) -> None:
        created_at = getattr(saved, "created_at", None)
        self.assertIsInstance(created_at, datetime)
        assert isinstance(created_at, datetime)
        self.assertIsNotNone(created_at.tzinfo)
        self.assertLessEqual(started, created_at)
        self.assertLessEqual(created_at, ended)

    async def _run_turn(
        self, stream: object, *, cancelled: bool = False
    ) -> tuple[object | None, list[dict], datetime, datetime]:
        conv_id = str(uuid.uuid4())
        user_id = uuid.uuid4()
        conversation = MagicMock(is_running=True, team_id=None)
        credential = MagicMock(id=uuid.uuid4())
        db = AsyncMock()
        db.add = MagicMock()
        user_result = MagicMock()
        user_result.scalar_one_or_none.return_value = MagicMock(id=user_id)
        history_result = MagicMock()
        history_result.scalars.return_value.all.return_value = []
        conv_result = MagicMock()
        conv_result.scalar_one_or_none.return_value = conversation
        db.execute.side_effect = [user_result, history_result, conv_result]
        context = MagicMock()
        context.__aenter__ = AsyncMock(return_value=db)
        context.__aexit__ = AsyncMock(return_value=False)
        turn = chats.ChatTurn("Summarize Q3", credential.id, "gpt-4o", [], False)

        started = datetime.now(timezone.utc)
        try:
            with (
                patch.object(chats, "async_session_maker", return_value=context),
                patch.object(
                    chats, "get_accessible_credential", AsyncMock(return_value=credential)
                ),
                patch.object(chats, "decrypt_config", return_value={}),
                patch.object(chats, "ChatFileTools") as files,
                patch.object(
                    chats,
                    "_assemble_system_prompt_parts",
                    AsyncMock(return_value=chats.SystemPromptParts("system", "system", "", "", "")),
                ),
                patch.object(
                    chats, "resolve_model_binding", return_value=(None, "openai", "gpt-4o", None)
                ),
                patch.object(chats, "stream_dashboard_chat", stream),
                patch.object(chats, "browser_agents_block", AsyncMock(return_value="")),
                patch.object(chats, "record_llm_trace"),
                patch.object(chats, "record_run_history"),
                patch.object(chats, "_clear_queue_items", AsyncMock()),
                patch.object(chats.registry, "publish", AsyncMock()) as publish,
            ):
                files.return_value.workspace_block.return_value = ""
                if cancelled:
                    with self.assertRaises(asyncio.CancelledError):
                        await chats._run_chat_turn(conv_id, user_id, turn, "http://localhost")
                else:
                    await chats._run_chat_turn(conv_id, user_id, turn, "http://localhost")
        finally:
            chats._chat_tasks.pop(conv_id, None)
            chats._cancel_events.pop(conv_id, None)
        ended = datetime.now(timezone.utc)

        saved = db.add.call_args.args[0] if db.add.call_args else None
        events = [
            call.args[1] for call in publish.await_args_list if isinstance(call.args[1], dict)
        ]
        return saved, events, started, ended
