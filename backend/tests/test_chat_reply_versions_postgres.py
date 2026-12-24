"""Regenerate against real PostgreSQL: the endpoint, the turn that saves a version, switching.

The reply's row keeps its id and shows one version while dashboard_message_versions keeps them
all; edits that rewind the chat delete the versions with the reply.
"""

import json
import unittest
import uuid
from collections.abc import AsyncGenerator
from datetime import datetime, timedelta, timezone
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException
from sqlalchemy import delete, func, select

from app.api import chats
from app.db.models import (
    Credential,
    CredentialType,
    DashboardConversation,
    DashboardMessage,
    DashboardMessageVersion,
    User,
)
from app.db.session import async_session_maker, engine
from app.models.chat_schemas import ReplyRegenerate, ReplyVersionSelect
from app.services.encryption import encrypt_config

MARKER = "<!-- heym-workflow-id:wf-1 heym-workflow-name:Weekly report -->"
RAN = {
    "id": "c1",
    "name": "execute_workflow",
    "label": 'Running workflow "Weekly report"...',
    "args": {},
    "status": "success",
    "response_summary": "Sent 12 emails",
}


def _close(coro: object) -> MagicMock:
    if hasattr(coro, "close"):
        coro.close()
    return MagicMock()


class ReplyVersionsPostgresTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        await engine.dispose()
        self.user_id = uuid.uuid4()
        self.user = User(
            id=self.user_id,
            email=f"reply_versions_{self.user_id.hex[:8]}@example.com",
            hashed_password="x",
            name="Reply Versions",
        )
        self.conv_id = uuid.uuid4()
        self.question_id = uuid.uuid4()
        self.reply_id = uuid.uuid4()
        start = datetime.now(timezone.utc) - timedelta(minutes=10)
        self.first_saved = start + timedelta(seconds=5)
        self.credential_id = uuid.uuid4()
        async with async_session_maker() as session:
            session.add(self.user)
            await session.flush()
            session.add(
                Credential(
                    id=self.credential_id,
                    owner_id=self.user_id,
                    name="OpenAI",
                    type=CredentialType.openai,
                    encrypted_config=encrypt_config({"api_key": "sk-test"}),
                )
            )
            session.add(
                DashboardConversation(id=self.conv_id, user_id=self.user_id, title="Weekly report")
            )
            await session.flush()
            session.add_all(
                [
                    DashboardMessage(
                        id=self.question_id,
                        conversation_id=self.conv_id,
                        role="user",
                        content="Send the weekly report",
                        created_at=start,
                    ),
                    DashboardMessage(
                        id=self.reply_id,
                        conversation_id=self.conv_id,
                        role="assistant",
                        content=f"Sent the report to 12 people.\n{MARKER}",
                        created_at=self.first_saved,
                        tool_calls=[RAN],
                    ),
                ]
            )
            await session.commit()

    async def asyncTearDown(self) -> None:
        async with async_session_maker() as session:
            await session.execute(
                delete(DashboardConversation).where(DashboardConversation.user_id == self.user_id)
            )
            await session.execute(delete(Credential).where(Credential.owner_id == self.user_id))
            await session.execute(delete(User).where(User.id == self.user_id))
            await session.commit()
        await engine.dispose()

    async def _regenerate(self) -> None:
        body = ReplyRegenerate(credential_id=str(self.credential_id), model="gpt-4o")
        async with async_session_maker() as db:
            # Only the endpoint's own task is stubbed: the session needs asyncio to close.
            with (
                patch.object(chats, "build_public_base_url", return_value="http://heym.test"),
                patch.object(chats.registry, "create_task", AsyncMock()),
                patch.object(chats.asyncio, "create_task", side_effect=_close),
            ):
                await chats.regenerate_reply(
                    MagicMock(), self.conv_id, self.reply_id, body, self.user, db
                )
            await db.commit()

    async def _run_turn(self, answer: str) -> tuple[dict[str, Any], list[dict], AsyncMock]:
        seen: dict[str, Any] = {}

        async def fake_stream(
            _client: Any, _model: str, system_prompt: str, history: list[dict], *_: Any, **kw: Any
        ) -> AsyncGenerator[str, None]:
            seen.update(system_prompt=system_prompt, history=history, guard=kw["repeat_guard"])
            yield f"data: {json.dumps({'type': 'content', 'text': answer})}\n\n"
            yield f"data: {json.dumps({'type': 'done'})}\n\n"

        publish = AsyncMock()
        parts = chats.SystemPromptParts("SYSTEM", "SYSTEM", "", "")
        files = MagicMock()
        files.instructions.return_value = ""
        files.workspace_block.return_value = ""
        files.restored_block.return_value = ""
        with (
            patch.object(chats, "_assemble_system_prompt_parts", AsyncMock(return_value=parts)),
            patch.object(chats, "ChatFileTools", MagicMock(return_value=files)),
            patch.object(chats, "ChatWorkTools", MagicMock(load=AsyncMock(return_value=None))),
            patch.object(
                chats,
                "resolve_model_binding",
                side_effect=lambda *a, **kw: (MagicMock(), "OpenAI", "gpt-4o", kw["trace_context"]),
            ),
            patch.object(chats, "stream_dashboard_chat", fake_stream),
            patch.object(chats.registry, "publish", publish),
            patch.object(chats, "_wait_for_title", AsyncMock()),
        ):
            result = await chats._run_chat_turn(
                str(self.conv_id),
                self.user_id,
                chats.ChatTurn(
                    content="Send the weekly report",
                    credential_id=self.credential_id,
                    model="gpt-4o",
                    attachments=[],
                    regenerate_of=self.reply_id,
                ),
                "http://heym.test",
            )
        self.assertEqual(result.assistant_message_id, self.reply_id)
        # The worker ends the run after its last turn.
        with patch.object(chats, "_worker_has_ownership", return_value=True):
            await chats._finish_worker_state(str(self.conv_id))
        done = next(
            call.args[1]
            for call in publish.await_args_list
            if isinstance(call.args[1], dict) and call.args[1].get("type") == "assistant_done"
        )
        return done, seen["history"], seen

    async def _versions(self) -> list[DashboardMessageVersion]:
        async with async_session_maker() as db:
            result = await db.execute(
                select(DashboardMessageVersion)
                .where(DashboardMessageVersion.message_id == self.reply_id)
                .order_by(DashboardMessageVersion.position)
            )
            return list(result.scalars().all())

    async def _reply(self) -> DashboardMessage:
        async with async_session_maker() as db:
            row = await db.get(DashboardMessage, self.reply_id)
            assert row is not None
            return row

    async def test_regenerating_keeps_both_answers_and_never_repeats_the_run(self) -> None:
        await self._regenerate()
        kept = await self._versions()
        self.assertEqual([(v.position, v.tool_calls) for v in kept], [(1, [RAN])])
        async with async_session_maker() as db:
            conversation = await db.get(DashboardConversation, self.conv_id)
            assert conversation is not None
            self.assertTrue(conversation.is_running)

        done, history, seen = await self._run_turn("The report already went out on Monday.")

        # The model answers the question again, without the reply it replaces.
        self.assertEqual(history, [{"role": "user", "content": "Send the weekly report"}])
        self.assertIn("## Regenerating your previous answer", seen["system_prompt"])
        self.assertTrue(seen["guard"].locks_actions)
        self.assertEqual(
            (done["message_id"], done["version"], done["version_count"]),
            (str(self.reply_id), 2, 2),
        )
        self.assertEqual(done["taken_actions"], ['Running workflow "Weekly report"'])
        reply = await self._reply()
        # The saved workflow's marker stays, so a later turn can still find the workflow.
        self.assertEqual(reply.content, f"The report already went out on Monday.\n{MARKER}")
        self.assertEqual((reply.version, reply.version_count, reply.tool_calls), (2, 2, None))
        self.assertGreater(reply.created_at, self.first_saved)
        self.assertEqual([v.position for v in await self._versions()], [1, 2])

        async with async_session_maker() as db:
            shown = await chats.select_reply_version(
                self.conv_id, self.reply_id, ReplyVersionSelect(version=1), self.user, db
            )
        self.assertEqual((shown.version, shown.version_count), (1, 2))
        reply = await self._reply()
        self.assertEqual(reply.content, f"Sent the report to 12 people.\n{MARKER}")
        self.assertEqual(reply.tool_calls, [RAN])
        self.assertEqual(reply.created_at, self.first_saved)

        async with async_session_maker() as db:
            detail = await chats.get_conversation(self.conv_id, self.user, db)
        latest = detail.messages[-1]
        self.assertEqual((latest.version, latest.version_count), (1, 2))
        self.assertEqual(latest.taken_actions, ['Running workflow "Weekly report"'])
        self.assertIsNone(detail.messages[0].taken_actions)

    async def test_versions_lock_once_the_chat_moves_on_and_go_with_the_reply(self) -> None:
        await self._regenerate()
        await self._run_turn("Second answer.")
        async with async_session_maker() as db:
            db.add(
                DashboardMessage(
                    conversation_id=self.conv_id,
                    role="user",
                    content="Thanks, now the monthly one",
                    created_at=datetime.now(timezone.utc) + timedelta(seconds=1),
                )
            )
            await db.commit()

        with self.assertRaises(HTTPException) as caught:
            async with async_session_maker() as db:
                await chats.select_reply_version(
                    self.conv_id, self.reply_id, ReplyVersionSelect(version=1), self.user, db
                )
        self.assertEqual(caught.exception.status_code, 409)

        # An edit that rewinds the chat deletes the reply; its versions go with it.
        async with async_session_maker() as db:
            await db.execute(delete(DashboardMessage).where(DashboardMessage.id == self.reply_id))
            await db.commit()
            left = await db.scalar(
                select(func.count())
                .select_from(DashboardMessageVersion)
                .where(DashboardMessageVersion.message_id == self.reply_id)
            )
        self.assertEqual(left, 0)

    async def test_a_reply_that_comes_back_empty_keeps_the_answer_it_had(self) -> None:
        await self._regenerate()

        done, _, _ = await self._run_turn("")

        self.assertNotIn("version", done)
        reply = await self._reply()
        self.assertEqual(reply.content, f"Sent the report to 12 people.\n{MARKER}")
        self.assertEqual((reply.version, reply.version_count), (1, 1))

    async def _suggest(self, generate: AsyncMock, chat_only: bool = False) -> str | None:
        with patch.object(chats, "generate_next_prompt", generate):
            return await chats._write_next_prompt(
                str(self.conv_id),
                self.reply_id,
                self.user_id,
                self.credential_id,
                "gpt-4o",
                chat_only,
            )

    async def test_the_suggestion_is_asked_once_and_a_new_version_asks_again(self) -> None:
        generate = AsyncMock(return_value="Show who opened the report")

        first = await self._suggest(generate)
        again = await self._suggest(generate)

        self.assertEqual((first, again), ("Show who opened the report",) * 2)
        generate.assert_awaited_once()
        self.assertEqual(generate.await_args.kwargs["session_id"], str(self.conv_id))
        self.assertEqual((await self._reply()).next_prompt, "Show who opened the report")

        await self._regenerate()
        await self._run_turn("Second answer.")
        self.assertIsNone((await self._reply()).next_prompt)

    async def test_no_follow_up_is_kept_and_a_failure_is_asked_again(self) -> None:
        self.assertIsNone(await self._suggest(AsyncMock(return_value=None)))
        self.assertIsNone((await self._reply()).next_prompt)

        self.assertIsNone(await self._suggest(AsyncMock(return_value="")))
        self.assertEqual((await self._reply()).next_prompt, "")

    async def test_a_finished_run_asks_only_in_chat_conversations(self) -> None:
        async with async_session_maker() as db:
            conversation = await db.get(DashboardConversation, self.conv_id)
            assert conversation is not None
            conversation.source = "mcp"
            await db.commit()
        generate = AsyncMock(return_value="Anything")

        self.assertIsNone(await self._suggest(generate, chat_only=True))
        generate.assert_not_awaited()

    async def test_an_answer_that_changed_while_asking_keeps_no_suggestion(self) -> None:
        async def switch_then_answer(*_args: Any, **_kwargs: Any) -> str:
            async with async_session_maker() as db:
                row = await db.get(DashboardMessage, self.reply_id)
                assert row is not None
                row.content = "Another version"
                await db.commit()
            return "For the old answer"

        self.assertEqual(
            await self._suggest(AsyncMock(side_effect=switch_then_answer)), "For the old answer"
        )
        self.assertIsNone((await self._reply()).next_prompt)
