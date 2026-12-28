"""A chat turn whose process went away goes on in another one, against real PostgreSQL."""

import asyncio
import json
import unittest
import uuid
from collections.abc import AsyncGenerator, Callable
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from sqlalchemy import delete, func, select, text, update

from app.api import ai_assistant, chats
from app.db.models import (
    Credential,
    CredentialType,
    DashboardChatQueueItem,
    DashboardChatTurn,
    DashboardChatTurnStep,
    DashboardConversation,
    DashboardMessage,
    DashboardMessageVersion,
    User,
)
from app.db.session import async_session_maker, engine
from app.models.chat_schemas import MessageCreate, ReplyRegenerate
from app.services import chat_task_registry as registry
from app.services import chat_turns
from app.services.chat_round_stream import RoundAnswer
from app.services.chat_steps import RESTART_STEP
from app.services.chat_turn_recovery import _SETTLE, ChatTurnRecoveryService
from app.services.chat_turns import ACTION_INTERRUPTED, NOT_STARTED, READ_INTERRUPTED

QUESTION = "Which teams am I in?"
Script = Callable[[list[dict[str, Any]]], Any]


def call(call_id: str, tool: str, **arguments: Any) -> SimpleNamespace:
    function = SimpleNamespace(name=tool, arguments=json.dumps(arguments))
    return SimpleNamespace(id=call_id, type="function", function=function)


class Model:
    """Answers each round with the next entry: text, a list of tool calls, or None to hang."""

    def __init__(self, *rounds: Any) -> None:
        self.rounds = list(rounds)
        self.asked: list[list[dict[str, Any]]] = []
        self.hanging = asyncio.Event()

    async def round(
        self, _client: object, _cancel: object, **kwargs: Any
    ) -> AsyncGenerator[RoundAnswer, None]:
        self.asked.append([dict(message) for message in kwargs["messages"]])
        answer = self.rounds.pop(0)
        if answer is None:
            self.hanging.set()
            await asyncio.Event().wait()
        message = SimpleNamespace(
            content=answer if isinstance(answer, str) else None,
            tool_calls=None if isinstance(answer, str) else answer,
        )
        usage = SimpleNamespace(prompt_tokens=10, completion_tokens=5, total_tokens=15)
        yield RoundAnswer(SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=usage))


class ChatTurnRecoveryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        await engine.dispose()
        try:
            async with engine.connect() as connection:
                await connection.execute(text("SELECT 1"))
        except Exception:
            self.skipTest("PostgreSQL database is not reachable")
        self.service = ChatTurnRecoveryService()
        self.conv_id = uuid.uuid4()
        self.user = User(
            id=uuid.uuid4(), email=f"r-{uuid.uuid4()}@example.com", hashed_password="x", name="R"
        )
        self.credential_id = uuid.uuid4()
        async with async_session_maker() as db:
            db.add(self.user)
            await db.flush()
            db.add(
                Credential(
                    id=self.credential_id,
                    owner_id=self.user.id,
                    name="Model",
                    type=CredentialType.openai,
                    encrypted_config="x",
                )
            )
            db.add(DashboardConversation(id=self.conv_id, user_id=self.user.id, title="Restart"))
            await db.commit()
        self.teams = AsyncMock(return_value='{"teams": [{"name": "Platform"}]}')
        files = MagicMock()
        files.workspace_block.return_value = files.restored_block.return_value = ""
        files.handles.return_value = False
        files.schemas.return_value = []
        parts = chats.SystemPromptParts("system", "system", "", "", "")
        for patcher in (
            patch.object(chats, "_suggest_after_worker"),
            patch.object(chats, "decrypt_config", return_value={}),
            patch.object(
                chats,
                "resolve_model_binding",
                side_effect=lambda *_a, **k: (MagicMock(), "OpenAI", "gpt-4o", k["trace_context"]),
            ),
            patch.object(chats, "ChatFileTools", return_value=files),
            patch.object(chats, "_assemble_system_prompt_parts", AsyncMock(return_value=parts)),
            patch.object(chats, "_start_intent_title"),
            patch.object(ai_assistant, "get_teams_tool", self.teams),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    async def asyncTearDown(self) -> None:
        task = chats._chat_tasks.pop(str(self.conv_id), None)
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        async with async_session_maker() as db:
            await db.execute(
                delete(DashboardConversation).where(DashboardConversation.id == self.conv_id)
            )
            await db.execute(delete(Credential).where(Credential.id == self.credential_id))
            await db.execute(delete(User).where(User.id == self.user.id))
            await db.commit()
        await engine.dispose()

    def _speak(self, *rounds: Any) -> Model:
        model = Model(*rounds)
        patcher = patch.object(ai_assistant, "stream_round", model.round)
        patcher.start()
        self.addCleanup(patcher.stop)
        return model

    async def _send(self, content: str = QUESTION) -> None:
        body = MessageCreate(content=content, credential_id=str(self.credential_id), model="gpt-4o")
        request = MagicMock()
        request.base_url = "http://localhost:10105"
        async with async_session_maker() as db:
            await chats.send_message(request, self.conv_id, body, self.user, db)

    async def _regenerate(self, message_id: uuid.UUID) -> None:
        body = ReplyRegenerate(credential_id=str(self.credential_id), model="gpt-4o")
        request = MagicMock()
        request.base_url = "http://localhost:10105"
        async with async_session_maker() as db:
            await chats.regenerate_reply(request, self.conv_id, message_id, body, self.user, db)

    async def _crash(self, **values: Any) -> None:
        """What a killed process leaves behind: its task is gone and its row is silent."""
        await chats.hand_over([str(self.conv_id)], 5)
        values.setdefault("heartbeat_at", datetime.now(timezone.utc) - timedelta(minutes=1))
        async with async_session_maker() as db:
            await db.execute(
                update(DashboardChatTurn)
                .where(DashboardChatTurn.conversation_id == self.conv_id)
                .values(worker_id="gone", **values)
            )
            await db.commit()

    async def _recover(self) -> None:
        with patch("app.services.chat_turn_recovery.CLAIMS_PER_PASS", 50):
            await self.service.continue_left_turns()
        await self._settle()

    async def _settle(self) -> None:
        task = chats._chat_tasks.get(str(self.conv_id))
        if task is not None:
            await asyncio.wait_for(asyncio.shield(task), 10)

    async def _settle_mine(self) -> None:
        """What the start of Heym settles, without the conversations of suites beside this one."""
        mine = _SETTLE.text.replace("WHERE c.is_running", "WHERE c.id = :mine AND c.is_running")
        self.assertIn(":mine", mine)
        async with async_session_maker() as db:
            await db.execute(text(mine), {"mine": self.conv_id})
            await db.commit()

    async def _replies(self) -> list[DashboardMessage]:
        async with async_session_maker() as db:
            return [m for m in await chats._ordered_messages(db, self.conv_id) if m.role != "user"]

    async def _events(self) -> list[dict[str, Any]]:
        stored = await registry.stored_events(str(self.conv_id))
        return [json.loads(event[6:]) for event in stored if event.startswith("data: ")]

    async def _stream_rows(self) -> list[tuple[dict[str, Any] | None, bool]]:
        async with async_session_maker() as db:
            rows = await db.execute(
                text(
                    "SELECT payload, is_done FROM chat_stream_events "
                    "WHERE conversation_id = :id ORDER BY sequence"
                ),
                {"id": self.conv_id},
            )
            return [
                (json.loads(payload[6:]) if payload.startswith("data: ") else None, bool(is_done))
                for payload, is_done in rows
            ]

    async def _assert_unfinished_events(
        self,
        reply: DashboardMessage | None,
        *,
        note: bool,
        regenerated: bool = False,
        taken_actions: list[str] | None = None,
    ) -> dict[str, Any]:
        rows = await self._stream_rows()
        self.assertTrue(rows)
        self.assertEqual(rows[-1], (None, True))
        self.assertEqual(sum(1 for _, is_done in rows if is_done), 1)
        events = [payload for payload, is_done in rows if not is_done and payload is not None]
        if note:
            assert reply is not None
            self.assertGreaterEqual(len(events), 2)
            self.assertEqual(
                events[-2],
                {
                    "type": "content",
                    "text": chat_turns.GIVEN_UP_NOTE,
                    "message_id": str(reply.id),
                },
            )
        else:
            self.assertFalse(any(event.get("type") == "content" for event in events))
        done = events[-1]
        self.assertEqual(done["type"], "assistant_done")
        self.assertIs(done["cancelled"], True)
        if reply is None:
            self.assertNotIn("created_at", done)
            self.assertNotIn("taken_actions", done)
            self.assertNotIn("version", done)
            return done
        self.assertEqual(done["message_id"], str(reply.id))
        self.assertEqual(done["created_at"], reply.created_at.isoformat())
        self.assertEqual(done["taken_actions"], [] if taken_actions is None else taken_actions)
        if regenerated:
            assert reply.reply_started_at is not None
            self.assertEqual(done["version"], reply.version)
            self.assertEqual(done["version_count"], reply.version_count)
            self.assertEqual(done["reply_started_at"], reply.reply_started_at.isoformat())
        else:
            self.assertNotIn("version", done)
            self.assertNotIn("version_count", done)
            self.assertNotIn("reply_started_at", done)
        return done

    async def _done_events(self) -> int:
        async with async_session_maker() as db:
            return await db.scalar(
                text(
                    "SELECT count(*) FROM chat_stream_events "
                    "WHERE conversation_id = :id AND is_done"
                ),
                {"id": self.conv_id},
            )

    async def _turn(self) -> DashboardChatTurn | None:
        async with async_session_maker() as db:
            return await db.get(DashboardChatTurn, self.conv_id)

    async def _assert_nothing_kept(self) -> None:
        async with async_session_maker() as db:
            self.assertIsNone(await db.get(DashboardChatTurn, self.conv_id))
            steps = select(func.count()).where(
                DashboardChatTurnStep.conversation_id == self.conv_id
            )
            self.assertEqual(await db.scalar(steps), 0)
            conversation = await db.get(DashboardConversation, self.conv_id)
            self.assertFalse(conversation.is_running)

    async def test_a_turn_without_a_restart_leaves_nothing_behind(self) -> None:
        self._speak([call("c1", "get_teams")], "You are in Platform.")
        await self._send()
        await self._settle()

        (reply,) = await self._replies()
        self.assertEqual(reply.content, "You are in Platform.")
        self.assertEqual([step["name"] for step in reply.tool_calls], ["get_teams"])
        await self._assert_nothing_kept()

    async def test_the_model_goes_on_with_what_its_tools_returned(self) -> None:
        model = self._speak([call("c1", "get_teams")], None, "You are in Platform.")
        await self._send()
        await asyncio.wait_for(model.hanging.wait(), 10)
        await self._crash()
        self.assertEqual(await self._replies(), [])

        await self._recover()

        self.teams.assert_awaited_once()
        self.assertEqual(len(model.asked), 3)
        # The interrupted round is asked again with the same calls and results.
        self.assertEqual(model.asked[2][2:], model.asked[1][2:])
        (reply,) = await self._replies()
        self.assertEqual(reply.content, "You are in Platform.")
        self.assertEqual(
            [(step["name"], step["status"]) for step in reply.tool_calls],
            [("get_teams", "success"), (RESTART_STEP, "success")],
        )
        recovered = [event for event in await self._events() if event["type"] == "recovered"]
        self.assertEqual(recovered, [{"type": "recovered", "message_id": str(reply.id)}])
        self.assertEqual(await self._done_events(), 1)
        await self._assert_nothing_kept()

    async def test_a_second_restart_draws_one_line_and_loses_nothing(self) -> None:
        model = self._speak([call("c1", "get_teams")], None, None, "You are in Platform.")
        await self._send()
        await asyncio.wait_for(model.hanging.wait(), 10)
        await self._crash()
        model.hanging.clear()
        with patch("app.services.chat_turn_recovery.CLAIMS_PER_PASS", 50):
            await self.service.continue_left_turns()
        await asyncio.wait_for(model.hanging.wait(), 10)
        await self._crash()

        await self._recover()

        (reply,) = await self._replies()
        self.assertEqual([step["name"] for step in reply.tool_calls], ["get_teams", RESTART_STEP])
        self.teams.assert_awaited_once()

    async def test_a_tool_without_a_result_is_not_run_again(self) -> None:
        reached = asyncio.Event()

        async def hang(*_args: Any, **_kwargs: Any) -> str:
            reached.set()
            await asyncio.Event().wait()
            return ""

        model = self._speak(
            [
                call("c1", "create_data_table", name="Leads", columns=[]),
                call("c2", "get_teams"),
            ],
            "Done.",
        )
        with patch.object(ai_assistant, "create_data_table_for_chat", side_effect=hang) as create:
            await self._send("Make a table")
            await asyncio.wait_for(reached.wait(), 10)
            await self._crash()
            await self._recover()
            create.assert_awaited_once()

        self.teams.assert_not_awaited()
        answers = {m["tool_call_id"]: m["content"] for m in model.asked[1] if m["role"] == "tool"}
        self.assertEqual(answers, {"c1": ACTION_INTERRUPTED, "c2": NOT_STARTED})
        (reply,) = await self._replies()
        self.assertEqual(
            [(step["name"], step["status"]) for step in reply.tool_calls],
            [("create_data_table", "cancelled"), (RESTART_STEP, "success")],
        )

    async def test_a_reading_tool_without_a_result_may_be_called_again(self) -> None:
        reached = asyncio.Event()

        async def hang(*_args: Any, **_kwargs: Any) -> str:
            reached.set()
            await asyncio.Event().wait()
            return ""

        self.teams.side_effect = hang
        model = self._speak([call("c1", "get_teams")], "Ok.")
        await self._send()
        await asyncio.wait_for(reached.wait(), 10)
        await self._crash()
        await self._recover()

        self.assertEqual(model.asked[1][-1]["content"], READ_INTERRUPTED)

    async def test_the_queue_goes_on_after_the_continued_turn(self) -> None:
        model = self._speak(None, "First.", "Second.")
        await self._send("One")
        await asyncio.wait_for(model.hanging.wait(), 10)
        await self._send("Two")
        await self._crash()
        await self._recover()

        self.assertEqual([reply.content for reply in await self._replies()], ["First.", "Second."])
        await self._assert_nothing_kept()

    async def test_only_the_queue_is_left_after_the_reply_was_saved(self) -> None:
        self._speak("Second.")
        now = datetime.now(timezone.utc)
        async with async_session_maker() as db:
            conversation = await db.get(DashboardConversation, self.conv_id)
            conversation.is_running = True
            db.add(
                DashboardChatQueueItem(
                    conversation_id=self.conv_id,
                    content="Two",
                    credential_id=self.credential_id,
                    model="gpt-4o",
                    author_user_id=self.user.id,
                    created_at=now,
                    updated_at=now,
                )
            )
            await chats._begin_queue(db, self.conv_id, self.user.id, "http://localhost")
            await db.commit()
        await self._crash()
        await self._recover()

        (reply,) = await self._replies()
        self.assertEqual(reply.content, "Second.")
        self.assertIsNone(reply.tool_calls)
        await self._assert_nothing_kept()

    async def test_a_regenerated_reply_becomes_a_version_after_the_restart(self) -> None:
        model = self._speak("First answer.", None, "Better answer.")
        await self._send()
        await self._settle()
        (reply,) = await self._replies()
        body = ReplyRegenerate(credential_id=str(self.credential_id), model="gpt-4o")
        request = MagicMock()
        request.base_url = "http://localhost:10105"
        async with async_session_maker() as db:
            await chats.regenerate_reply(request, self.conv_id, reply.id, body, self.user, db)
        await asyncio.wait_for(model.hanging.wait(), 10)
        await self._crash()
        await self._recover()

        (again,) = await self._replies()
        self.assertEqual((again.id, again.content), (reply.id, "Better answer."))
        self.assertNotIn("First answer.", json.dumps(model.asked[-1][1:]))
        async with async_session_maker() as db:
            versions = select(func.count()).where(DashboardMessageVersion.message_id == reply.id)
            self.assertEqual(await db.scalar(versions), 2)

    async def test_stop_still_saves_the_reply_and_ends_the_turn(self) -> None:
        model = self._speak([call("c1", "get_teams")], None)
        await self._send()
        await asyncio.wait_for(model.hanging.wait(), 10)
        async with async_session_maker() as db:
            await chats.cancel_conversation_stream(self.conv_id, self.user, db)
        await self._settle()

        (reply,) = await self._replies()
        self.assertEqual([step["name"] for step in reply.tool_calls], ["get_teams"])
        await self._assert_nothing_kept()
        await self._recover()
        self.assertEqual(len(await self._replies()), 1)

    async def test_stop_before_anybody_took_over_ends_the_reply(self) -> None:
        model = self._speak([call("c1", "get_teams")], None, "Regenerated.")
        await self._send()
        await asyncio.wait_for(model.hanging.wait(), 10)
        await self._crash()
        async with async_session_maker() as db:
            await chats.cancel_conversation_stream(self.conv_id, self.user, db)

        (reply,) = await self._replies()
        self.assertEqual([step["name"] for step in reply.tool_calls], ["get_teams"])
        self.assertEqual(await self._done_events(), 1)
        await self._assert_nothing_kept()
        done = await self._assert_unfinished_events(reply, note=False)
        self.assertEqual(
            self._stream_events_tail(await self._events(), 2)[0], {"type": "queue_cleared"}
        )
        await self._regenerate(uuid.UUID(done["message_id"]))
        await self._settle()
        (again,) = await self._replies()
        self.assertEqual((again.id, again.content, again.version), (reply.id, "Regenerated.", 2))

    async def test_a_stop_right_after_the_process_went_keeps_the_reply(self) -> None:
        model = self._speak([call("c1", "get_teams")], None, "Regenerated.")
        await self._send()
        await asyncio.wait_for(model.hanging.wait(), 10)
        await self._crash(heartbeat_at=datetime.now(timezone.utc))
        async with async_session_maker() as db:
            await chats.cancel_conversation_stream(self.conv_id, self.user, db)
        await self._crash()
        await self._recover()

        (reply,) = await self._replies()
        self.assertEqual([step["name"] for step in reply.tool_calls], ["get_teams"])
        self.assertEqual(len(model.asked), 2)
        self.assertEqual(await self._done_events(), 1)
        await self._assert_nothing_kept()
        done = await self._assert_unfinished_events(reply, note=False)
        self.assertEqual(
            self._stream_events_tail(await self._events(), 2)[0], {"type": "queue_cleared"}
        )
        await self._regenerate(uuid.UUID(done["message_id"]))
        await self._settle()
        (again,) = await self._replies()
        self.assertEqual((again.id, again.content, again.version), (reply.id, "Regenerated.", 2))

    @staticmethod
    def _stream_events_tail(events: list[dict[str, Any]], count: int) -> list[dict[str, Any]]:
        return events[-count:]

    async def test_a_live_turn_is_not_taken(self) -> None:
        model = self._speak(None, "Late.")
        await self._send()
        await asyncio.wait_for(model.hanging.wait(), 10)
        await self._crash(heartbeat_at=datetime.now(timezone.utc))
        await self.service.continue_left_turns()

        self.assertEqual((await self._turn()).worker_id, "gone")
        self.assertEqual(len(model.asked), 1)

    async def test_a_slow_process_that_lost_its_turn_saves_nothing(self) -> None:
        model = self._speak(None)
        await self._send()
        await asyncio.wait_for(model.hanging.wait(), 10)
        task = chats._chat_tasks[str(self.conv_id)]
        async with async_session_maker() as db:
            await db.execute(
                update(DashboardChatTurn)
                .where(DashboardChatTurn.conversation_id == self.conv_id)
                .values(worker_id="other")
            )
            await db.commit()
        before = await self._events()
        await self.service.keep_turns()

        self.assertTrue(task.done())
        self.assertEqual(await self._replies(), [])
        self.assertEqual(await self._events(), before)
        self.assertEqual(await self._done_events(), 0)
        self.assertEqual((await self._turn()).worker_id, "other")
        async with async_session_maker() as db:
            conversation = await db.get(DashboardConversation, self.conv_id)
            self.assertTrue(conversation.is_running)

    async def test_a_lost_turn_neither_runs_a_tool_nor_saves_its_reply(self) -> None:
        async def take_over() -> None:
            async with async_session_maker() as db:
                await db.execute(
                    update(DashboardChatTurn)
                    .where(DashboardChatTurn.conversation_id == self.conv_id)
                    .values(worker_id="other")
                )
                await db.commit()

        for answer in ([call("c1", "get_teams")], "Too late."):
            with self.subTest(answer=answer):
                model = self._speak(answer)
                original = model.round

                async def lose_then_answer(*args: Any, **kwargs: Any) -> Any:
                    await take_over()
                    async for event in original(*args, **kwargs):
                        yield event

                with patch.object(ai_assistant, "stream_round", lose_then_answer):
                    await self._send()
                    await self._settle()
                self.teams.assert_not_awaited()
                self.assertEqual(await self._replies(), [])
                self.assertEqual((await self._turn()).worker_id, "other")
                async with async_session_maker() as db:
                    await db.execute(
                        update(DashboardConversation)
                        .where(DashboardConversation.id == self.conv_id)
                        .values(is_running=False)
                    )
                    await db.commit()

    async def test_a_shutdown_leaves_the_turn_for_the_next_process(self) -> None:
        model = self._speak([call("c1", "get_teams")], None, "You are in Platform.")
        await self._send()
        await asyncio.wait_for(model.hanging.wait(), 10)
        await self.service.stop()

        self.assertEqual(await self._replies(), [])
        self.assertEqual(await self._done_events(), 0)
        turn = await self._turn()
        quiet = (datetime.now(timezone.utc) - turn.heartbeat_at).total_seconds()
        self.assertGreater(quiet, 5)
        self.assertLess(quiet, chat_turns.STALE_AFTER_SECONDS)
        await self._crash()
        await self._recover()
        (reply,) = await self._replies()
        self.assertEqual(reply.content, "You are in Platform.")

    async def test_a_turn_that_keeps_failing_ends_with_a_note(self) -> None:
        model = self._speak([call("c1", "get_teams")], None, "Regenerated.")
        await self._send()
        await asyncio.wait_for(model.hanging.wait(), 10)
        await self._crash(recoveries=chat_turns.MAX_RECOVERIES)
        await self._recover()

        (reply,) = await self._replies()
        self.assertIn("could not continue it", reply.content)
        self.assertEqual([step["name"] for step in reply.tool_calls], ["get_teams"])
        self.assertEqual(await self._done_events(), 1)
        self.assertEqual(len(model.asked), 2)
        await self._assert_nothing_kept()
        done = await self._assert_unfinished_events(reply, note=True)
        self.assertEqual(
            self._stream_events_tail(await self._events(), 3)[0], {"type": "queue_cleared"}
        )
        await self._regenerate(uuid.UUID(done["message_id"]))
        await self._settle()
        (again,) = await self._replies()
        self.assertEqual((again.id, again.content, again.version), (reply.id, "Regenerated.", 2))

    async def test_giving_up_with_a_running_tool_cancels_it_and_emits_note(self) -> None:
        reached = asyncio.Event()

        async def hang(*_args: Any, **_kwargs: Any) -> str:
            reached.set()
            await asyncio.Event().wait()
            return ""

        self.teams.side_effect = hang
        self._speak([call("c1", "get_teams")])
        await self._send()
        await asyncio.wait_for(reached.wait(), 10)
        await self._crash(recoveries=chat_turns.MAX_RECOVERIES)
        await self._recover()

        (reply,) = await self._replies()
        self.assertIn("could not continue it", reply.content)
        self.assertEqual(
            [(step["name"], step["status"], step["response_summary"]) for step in reply.tool_calls],
            [("get_teams", "cancelled", "Cancelled")],
        )
        await self._assert_nothing_kept()
        await self._assert_unfinished_events(reply, note=True)

    async def test_abandoned_stop_without_reply_emits_empty_assistant_done(self) -> None:
        model = self._speak(None)
        await self._send()
        await asyncio.wait_for(model.hanging.wait(), 10)
        await self._crash()
        async with async_session_maker() as db:
            await chats.cancel_conversation_stream(self.conv_id, self.user, db)

        self.assertEqual(await self._replies(), [])
        await self._assert_nothing_kept()
        done = await self._assert_unfinished_events(None, note=False)
        self.assertTrue(uuid.UUID(done["message_id"]))
        self.assertEqual(
            self._stream_events_tail(await self._events(), 2)[0], {"type": "queue_cleared"}
        )

    async def _start_regenerated_action_reply(self, *rounds: Any) -> tuple[Model, DashboardMessage]:
        model = self._speak([call("a1", "create_data_table", name="Leads", columns=[])], *rounds)
        with patch.object(
            ai_assistant,
            "create_data_table_for_chat",
            AsyncMock(return_value={"id": "dt-1", "name": "Leads"}),
        ):
            await self._send("Make a table")
            await self._settle()
        (reply,) = await self._replies()
        await self._regenerate(reply.id)
        return model, reply

    async def test_giving_up_on_a_regenerated_reply_emits_note_and_version_fields(self) -> None:
        model, reply = await self._start_regenerated_action_reply(
            "First answer.", None, "Regenerated again."
        )
        await asyncio.wait_for(model.hanging.wait(), 10)
        await self._crash(recoveries=chat_turns.MAX_RECOVERIES)
        await self._recover()

        (again,) = await self._replies()
        self.assertEqual((again.id, again.version, again.version_count), (reply.id, 2, 2))
        self.assertIn("could not continue it", again.content)
        await self._assert_nothing_kept()
        done = await self._assert_unfinished_events(
            again, note=True, regenerated=True, taken_actions=["Creating data table"]
        )
        await self._regenerate(uuid.UUID(done["message_id"]))
        await self._settle()
        (third,) = await self._replies()
        self.assertEqual(
            (third.id, third.content, third.version), (reply.id, "Regenerated again.", 3)
        )

    async def test_stopped_turn_on_a_regenerated_reply_emits_version_fields(self) -> None:
        model, reply = await self._start_regenerated_action_reply(
            "First answer.", [call("c1", "get_teams")], None, "Regenerated again."
        )
        await asyncio.wait_for(model.hanging.wait(), 10)
        await self._crash(heartbeat_at=datetime.now(timezone.utc))
        async with async_session_maker() as db:
            await chats.cancel_conversation_stream(self.conv_id, self.user, db)
        await self._crash()
        await self._recover()

        (again,) = await self._replies()
        self.assertEqual((again.id, again.version, again.version_count), (reply.id, 2, 2))
        self.assertEqual([step["name"] for step in again.tool_calls], ["get_teams"])
        await self._assert_nothing_kept()
        done = await self._assert_unfinished_events(
            again, note=False, regenerated=True, taken_actions=["Creating data table"]
        )
        await self._regenerate(uuid.UUID(done["message_id"]))
        await self._settle()
        (third,) = await self._replies()
        self.assertEqual(
            (third.id, third.content, third.version), (reply.id, "Regenerated again.", 3)
        )

    async def test_abandoned_stop_on_a_regenerated_reply_cancels_tool_and_emits_version_fields(
        self,
    ) -> None:
        reached = asyncio.Event()

        async def hang(*_args: Any, **_kwargs: Any) -> str:
            reached.set()
            await asyncio.Event().wait()
            return ""

        self.teams.side_effect = hang
        _, reply = await self._start_regenerated_action_reply(
            "First answer.", [call("c1", "get_teams")], "Regenerated again."
        )
        await asyncio.wait_for(reached.wait(), 10)
        await self._crash()
        async with async_session_maker() as db:
            await chats.cancel_conversation_stream(self.conv_id, self.user, db)

        (again,) = await self._replies()
        self.assertEqual((again.id, again.version, again.version_count), (reply.id, 2, 2))
        self.assertEqual(
            [(step["name"], step["status"], step["response_summary"]) for step in again.tool_calls],
            [("get_teams", "cancelled", "Cancelled")],
        )
        await self._assert_nothing_kept()
        done = await self._assert_unfinished_events(
            again, note=False, regenerated=True, taken_actions=["Creating data table"]
        )
        self.assertEqual(
            self._stream_events_tail(await self._events(), 2)[0], {"type": "queue_cleared"}
        )
        self.teams.side_effect = None
        await self._regenerate(uuid.UUID(done["message_id"]))
        await self._settle()
        (third,) = await self._replies()
        self.assertEqual(
            (third.id, third.content, third.version), (reply.id, "Regenerated again.", 3)
        )

    async def test_unreadable_steps_end_the_turn_with_a_note(self) -> None:
        model = self._speak([call("c1", "get_teams")], None)
        await self._send()
        await asyncio.wait_for(model.hanging.wait(), 10)
        await self._crash()
        async with async_session_maker() as db:
            await db.execute(
                update(DashboardChatTurnStep)
                .where(DashboardChatTurnStep.conversation_id == self.conv_id)
                .values(sealed="damaged")
            )
            await db.commit()
        with self.assertLogs("app.api.chats", "WARNING"):
            await self._recover()

        (reply,) = await self._replies()
        self.assertIn("could not continue it", reply.content)

    async def test_what_a_tool_returned_is_not_readable_in_the_table(self) -> None:
        model = self._speak([call("c1", "get_teams")], None)
        await self._send()
        await asyncio.wait_for(model.hanging.wait(), 10)
        async with async_session_maker() as db:
            turn = await db.get(DashboardChatTurn, self.conv_id)
            sealed = await db.scalars(
                select(DashboardChatTurnStep.sealed)
                .where(DashboardChatTurnStep.conversation_id == self.conv_id)
                .order_by(DashboardChatTurnStep.id)
            )
            stored = sealed.all()
            progress = await chat_turns.read_progress(db, self.conv_id, turn.turn_id)
        self.assertEqual(len(stored), 2)
        self.assertNotIn("Platform", "".join(stored))
        # The chat itself is not stored a second time.
        self.assertNotIn(QUESTION, json.dumps(progress.messages) + json.dumps(turn.settings))
        self.assertIn("Platform", progress.messages[1]["content"])

    async def test_a_conversation_running_without_a_turn_is_settled_at_start(self) -> None:
        async with async_session_maker() as db:
            conversation = await db.get(DashboardConversation, self.conv_id)
            conversation.is_running = True
            await db.commit()
        await self._settle_mine()

        await self._assert_nothing_kept()
        self.assertEqual(await self._done_events(), 1)

    async def test_a_running_turn_is_kept_at_start(self) -> None:
        model = self._speak(None)
        await self._send()
        await asyncio.wait_for(model.hanging.wait(), 10)
        await self._settle_mine()

        async with async_session_maker() as db:
            conversation = await db.get(DashboardConversation, self.conv_id)
            self.assertTrue(conversation.is_running)
        self.assertEqual(await self._done_events(), 0)


if __name__ == "__main__":
    unittest.main()
