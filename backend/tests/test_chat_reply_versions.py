"""Regenerate: reply versions, and actions an earlier version took are never run again."""

import json
import uuid
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
from threading import Event
from types import SimpleNamespace
from typing import Any
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException

from app.api import ai_assistant, chats
from app.api.chat_files import INSPECT_FILE_TOOL, LIST_FILES_TOOL
from app.db.models import CredentialType, DashboardMessageVersion
from app.models.chat_schemas import ReplyRegenerate, ReplyVersionSelect
from app.services.chat_browser.offer import OFFER_BROWSER_TASK_TOOL
from app.services.chat_eval_mode import EVAL_TOOL_NAMES
from app.services.chat_reply_versions import (
    NO_REQUEST,
    NOT_LATEST_REPLY,
    NOT_RUN_AGAIN,
    READ_ONLY_CHAT_TOOLS,
    REPLY_NOT_FOUND,
    EarlierReply,
    action_label,
    add_version,
    hidden_markers,
    is_action_tool,
    keep_shown_version,
    regenerable_reply,
    show_version,
    taken_actions,
    with_markers,
)
from app.services.chat_run_once import OFFER_TO_SEND_TOOL
from app.services.llm_trace import LLMTraceContext

NOW = datetime(2026, 12, 8, 10, 0, tzinfo=timezone.utc)
MARKER = "<!-- heym-workflow-id:wf-1 heym-workflow-name:Weekly report -->"
RAN = {
    "id": "c1",
    "name": "execute_workflow",
    "label": 'Running workflow "Weekly report"...',
    "status": "success",
    "response_summary": "Sent 12 emails",
}
LISTED = {
    "id": "c0",
    "name": "list_workflows",
    "label": "Listing workflows...",
    "status": "success",
}


def _message(role: str, content: str = "", **extra: Any) -> SimpleNamespace:
    return SimpleNamespace(id=uuid.uuid4(), role=role, content=content, **extra)


def _reply(content: str = "Sent the report.", tool_calls: list | None = None) -> SimpleNamespace:
    return _message(
        "assistant",
        content,
        tool_calls=tool_calls,
        created_at=NOW,
        version=None,
        version_count=None,
    )


def _version(
    position: int,
    content: str,
    tool_calls: list | None = None,
    reply_started_at: datetime | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        position=position,
        content=content,
        tool_calls=tool_calls,
        created_at=NOW,
        reply_started_at=reply_started_at,
    )


class ToolClassificationTests(TestCase):
    def test_every_read_only_name_is_a_real_chat_tool(self) -> None:
        known = {tool["function"]["name"] for tool in ai_assistant.DASHBOARD_CHAT_TOOLS}
        known |= {LIST_FILES_TOOL, INSPECT_FILE_TOOL} | set(EVAL_TOOL_NAMES)
        known |= {OFFER_BROWSER_TASK_TOOL, OFFER_TO_SEND_TOOL}

        self.assertEqual(READ_ONLY_CHAT_TOOLS - known, set())

    def test_tools_that_change_something_are_actions(self) -> None:
        for name in (
            "execute_workflow",
            "create_workflow",
            "edit_workflow",
            "save_workflow",
            "run_workflow_test",
            "finish",
            "apply_skill",
            "create_board_task",
            "insert_data_table_rows",
            "set_user_memory",
            "resolve_hitl_review",
            "run_python",
            "run_eval_suite",
            "work_create_flow",
            "a_tool_added_next_year",
        ):
            self.assertTrue(is_action_tool(name), name)

    def test_reading_tools_are_not_actions(self) -> None:
        for name in ("list_workflows", "get_recent_executions", "inspect_file", "get_eval_run"):
            self.assertFalse(is_action_tool(name), name)
        self.assertFalse(is_action_tool("_context_compression"))


class TakenActionsTests(TestCase):
    def test_labels_lose_their_ellipsis_and_repeat_once(self) -> None:
        self.assertEqual(action_label(RAN), 'Running workflow "Weekly report"')
        self.assertEqual(action_label({"name": "finish", "label": ""}), "finish")
        self.assertEqual(
            taken_actions([[LISTED, RAN], [RAN, {"name": "set_user_memory", "label": "Saving…"}]]),
            ['Running workflow "Weekly report"', "Saving"],
        )

    def test_reads_refused_calls_and_compression_are_not_actions(self) -> None:
        refused = {"name": "execute_workflow", "label": "Not run again: execute_workflow"}
        refused["response_summary"] = NOT_RUN_AGAIN
        compressed = {"name": "_context_compression", "label": "Context compressed"}

        self.assertEqual(taken_actions([[LISTED, refused, compressed], None, ["junk"]]), [])


class MarkerTests(TestCase):
    def test_markers_are_found_once_and_carried_into_a_new_version(self) -> None:
        suite = "<!-- heym-eval-suite-id:s-1 heym-eval-suite-name:Tone -->"
        found = hidden_markers([f"Saved.\n{MARKER}", f"Again {MARKER}\n{suite}", "plain"])

        self.assertEqual(found, [MARKER, suite])
        self.assertEqual(with_markers("New answer", found), f"New answer\n{MARKER}\n{suite}")
        self.assertEqual(with_markers(f"Kept {MARKER}", [MARKER]), f"Kept {MARKER}")


class EarlierReplyTests(TestCase):
    def test_every_version_counts_toward_the_actions(self) -> None:
        reply = _reply("Second try.", [LISTED])
        versions = [_version(1, f"Sent.\n{MARKER}", [RAN]), _version(2, "Second try.", [LISTED])]

        earlier = EarlierReply.of(reply, versions)

        self.assertEqual(earlier.actions, ('Running workflow "Weekly report"',))
        self.assertEqual(earlier.markers, (MARKER,))
        self.assertEqual(earlier.answer, "Second try.")
        self.assertTrue(earlier.locks_actions)

    def test_a_reply_that_only_read_keeps_every_tool(self) -> None:
        earlier = EarlierReply.of(_reply("Here are your workflows.", [LISTED]), [])
        tools = [
            {"function": {"name": "execute_workflow"}},
            {"function": {"name": "list_workflows"}},
        ]

        self.assertFalse(earlier.locks_actions)
        self.assertTrue(earlier.allows("execute_workflow"))
        self.assertEqual(earlier.filter_tools(tools), tools)
        self.assertNotIn("switched off", earlier.prompt_block())

    def test_a_reply_that_acted_offers_read_only_tools(self) -> None:
        earlier = EarlierReply.of(_reply("Sent.", [RAN]), [])
        tools = [
            {"function": {"name": "execute_workflow"}},
            {"function": {"name": "list_workflows"}},
            {"function": {"name": "work_create_flow"}},
        ]

        self.assertEqual(earlier.filter_tools(tools), [{"function": {"name": "list_workflows"}}])
        self.assertFalse(earlier.allows("execute_workflow"))
        refusal = json.loads(earlier.refusal("execute_workflow"))
        self.assertEqual(refusal["status"], "not_run")
        self.assertIn("execute_workflow was not run", refusal["error"])

    def test_a_reply_with_a_picture_may_draw_a_new_one(self) -> None:
        drawn = {"name": "generate_image", "label": "Drawing a picture..."}
        earlier = EarlierReply.of(_reply("![cat](/api/files/x/download)", [drawn]), [])
        self.assertFalse(earlier.locks_actions)

        acted = EarlierReply.of(_reply("Sent.", [RAN, drawn]), [])
        self.assertTrue(acted.allows("generate_image"))
        self.assertFalse(acted.allows("execute_workflow"))

    def test_the_prompt_names_the_earlier_answer_and_what_already_happened(self) -> None:
        block = EarlierReply.of(_reply(f"Sent the report.\n{MARKER}", [RAN]), []).prompt_block()

        self.assertIn("## Regenerating your previous answer", block)
        self.assertIn("<earlier_answer>\nSent the report.\n</earlier_answer>", block)
        self.assertNotIn("heym-workflow-id", block)
        self.assertIn('- Running workflow "Weekly report"', block)
        self.assertIn("must not happen again", block)
        self.assertIn("switched off", block)

    def test_a_long_earlier_answer_is_cut(self) -> None:
        earlier = EarlierReply.of(_reply("word " * 2000), [])

        self.assertLessEqual(len(earlier.answer), 4001)
        self.assertTrue(earlier.answer.endswith("…"))


class RegenerableReplyTests(TestCase):
    def test_the_latest_reply_answers_the_user_message_before_it(self) -> None:
        question = _message("user", "Send the report")
        reply = _message("assistant", "Sent.")
        first = _message("user", "Hi")

        found = regenerable_reply(
            [first, _message("assistant", "Hello"), question, reply], reply.id
        )

        self.assertEqual(found, (reply, question))

    def test_only_the_latest_reply_with_a_question_before_it(self) -> None:
        question = _message("user", "Hi")
        old = _message("assistant", "Hello")
        later = _message("user", "More")
        lone = _message("assistant", "Welcome")

        self.assertEqual(regenerable_reply([question, old, later], old.id), NOT_LATEST_REPLY)
        self.assertEqual(regenerable_reply([question, old], question.id), REPLY_NOT_FOUND)
        self.assertEqual(regenerable_reply([question, old], uuid.uuid4()), REPLY_NOT_FOUND)
        self.assertEqual(regenerable_reply([lone], lone.id), NO_REQUEST)


class VersionStoreTests(TestCase):
    def test_the_shown_answer_becomes_version_one_once(self) -> None:
        db = MagicMock()
        reply = _reply("First.", [RAN])

        keep_shown_version(db, reply)
        keep_shown_version(db, reply)

        stored = db.add.call_args.args[0]
        self.assertEqual(db.add.call_count, 1)
        self.assertIsInstance(stored, DashboardMessageVersion)
        self.assertEqual((stored.position, stored.content, stored.tool_calls), (1, "First.", [RAN]))
        self.assertEqual(stored.created_at, NOW)
        self.assertEqual((reply.version, reply.version_count), (1, 1))

    def test_a_new_answer_is_the_newest_version_and_shown(self) -> None:
        db = MagicMock()
        reply = _reply("First.", [RAN])
        keep_shown_version(db, reply)
        later = NOW + timedelta(minutes=1)

        position = add_version(db, reply, "Second.", None, later)

        self.assertEqual(position, 2)
        self.assertEqual(db.add.call_args.args[0].position, 2)
        self.assertEqual(
            (reply.content, reply.tool_calls, reply.created_at, reply.version, reply.version_count),
            ("Second.", None, later, 2, 2),
        )

    def test_a_regenerated_version_keeps_when_the_regenerate_started(self) -> None:
        db = MagicMock()
        reply = _reply("First.")
        reply.reply_started_at = None
        keep_shown_version(db, reply)
        started = NOW + timedelta(minutes=5)
        later = started + timedelta(seconds=40)

        add_version(db, reply, "Second.", None, later, started)

        first, second = (call.args[0] for call in db.add.call_args_list)
        self.assertIsNone(first.reply_started_at)
        self.assertEqual(second.reply_started_at, started)
        self.assertEqual(reply.reply_started_at, started)
        self.assertEqual(reply.created_at - reply.reply_started_at, timedelta(seconds=40))

    def test_switching_versions_switches_when_each_started(self) -> None:
        started = NOW + timedelta(minutes=5)
        reply = _reply("Second.")
        reply.reply_started_at = started
        reply.version, reply.version_count = 2, 2

        show_version(reply, _version(1, "First."))
        self.assertIsNone(reply.reply_started_at)

        show_version(reply, _version(2, "Second.", reply_started_at=started))
        self.assertEqual(reply.reply_started_at, started)

    def test_showing_a_version_keeps_the_count(self) -> None:
        reply = _reply("Second.")
        reply.version, reply.version_count = 2, 2

        show_version(reply, _version(1, "First.", [RAN]))

        self.assertEqual((reply.content, reply.tool_calls), ("First.", [RAN]))
        self.assertEqual((reply.version, reply.version_count), (1, 2))


class StoreReplyStartTimeTests(IsolatedAsyncioTestCase):
    """The saved reply reports when its regenerate started; a first answer does not."""

    async def test_a_regenerated_reply_keeps_and_reports_its_start(self) -> None:
        reply = _reply("First.")
        reply.reply_started_at = None
        reply.next_prompt = None
        db = MagicMock()
        db.get = AsyncMock(return_value=reply)
        turn = chats.ChatTurn("Q", uuid.uuid4(), "gpt-4o", [], False, regenerate_of=uuid.uuid4())
        started = NOW + timedelta(minutes=3)
        saved = started + timedelta(seconds=25)

        fields = await chats._store_reply(
            db, turn, turn.regenerate_of, uuid.uuid4(), "Second.", None, saved, None, started
        )

        self.assertEqual(fields["reply_started_at"], started.isoformat())
        self.assertEqual(reply.reply_started_at, started)
        self.assertEqual(reply.created_at, saved)

    async def test_a_first_answer_reports_no_start(self) -> None:
        db = MagicMock()
        turn = chats.ChatTurn("Q", uuid.uuid4(), "gpt-4o", [], False)

        fields = await chats._store_reply(
            db, turn, uuid.uuid4(), uuid.uuid4(), "Hi.", None, NOW, None, NOW
        )

        self.assertNotIn("reply_started_at", fields)
        self.assertIsNone(getattr(db.add.call_args.args[0], "reply_started_at", None))


def _conversation(is_running: bool = False) -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid.uuid4(),
        is_running=is_running,
        has_unread=True,
        queue_paused_by_message_id=uuid.uuid4(),
        last_credential_id=None,
        last_model=None,
    )


def _credential() -> SimpleNamespace:
    return SimpleNamespace(id=uuid.uuid4(), type=CredentialType.openai)


def _close(coro: object) -> MagicMock:
    if hasattr(coro, "close"):
        coro.close()
    return MagicMock()


class RegenerateEndpointTests(IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.user = SimpleNamespace(id=uuid.uuid4())
        self.question = _message("user", "Send the report")
        self.reply = _reply("Sent.", [RAN])
        self.db = AsyncMock()
        self.db.add = MagicMock()
        self.body = ReplyRegenerate(credential_id=str(uuid.uuid4()), model="gpt-5")

    async def _call(
        self, conversation: SimpleNamespace, messages: list[Any], message_id: uuid.UUID
    ) -> tuple[Any, MagicMock, MagicMock]:
        process = MagicMock(return_value="coroutine")
        with (
            patch.object(chats, "_get_conversation_or_404", AsyncMock(return_value=conversation)),
            patch.object(chats, "_ordered_messages", AsyncMock(return_value=messages)),
            patch.object(chats, "_chat_credential", AsyncMock(return_value=_credential())),
            patch.object(chats, "_resolve_build_request", AsyncMock(return_value=None)),
            patch.object(chats, "_drive_attachment_data", AsyncMock(return_value={"file_id": "d"})),
            patch.object(chats, "_process_chat", process),
            patch.object(chats, "build_public_base_url", return_value="http://heym.test"),
            patch.object(chats.registry, "create_task", AsyncMock()) as create_task,
            patch.object(chats.asyncio, "create_task", side_effect=_close) as spawn,
        ):
            result = await chats.regenerate_reply(
                MagicMock(), conversation.id, message_id, self.body, self.user, self.db
            )
        create_task.assert_awaited_once_with(str(conversation.id))
        spawn.assert_called_once()
        return result, process, create_task

    async def test_a_running_reply_cannot_be_regenerated(self) -> None:
        with (
            patch.object(
                chats, "_get_conversation_or_404", AsyncMock(return_value=_conversation(True))
            ),
            self.assertRaises(HTTPException) as caught,
        ):
            await chats.regenerate_reply(
                MagicMock(), uuid.uuid4(), self.reply.id, self.body, self.user, self.db
            )

        self.assertEqual(caught.exception.status_code, 409)
        self.db.commit.assert_not_awaited()

    async def test_an_earlier_or_unknown_reply_is_refused(self) -> None:
        later = _message("user", "And now?")
        cases = (
            ([self.question, self.reply, later], self.reply.id, 409),
            ([self.question, self.reply], uuid.uuid4(), 404),
        )
        for messages, message_id, code in cases:
            with (
                patch.object(
                    chats, "_get_conversation_or_404", AsyncMock(return_value=_conversation())
                ),
                patch.object(chats, "_ordered_messages", AsyncMock(return_value=messages)),
                self.assertRaises(HTTPException) as caught,
            ):
                await chats.regenerate_reply(
                    MagicMock(), uuid.uuid4(), message_id, self.body, self.user, self.db
                )
            self.assertEqual(caught.exception.status_code, code)
        self.db.commit.assert_not_awaited()

    async def test_the_latest_reply_runs_again_as_its_own_version(self) -> None:
        conversation = _conversation()
        file_id = uuid.uuid4()
        self.question.content = (
            f"Summarize this\n\n[ATTACHED DRIVE FILE: notes.pdf · id {file_id}]\nnotes"
        )

        result, process, _ = await self._call(
            conversation, [self.question, self.reply], self.reply.id
        )

        self.assertEqual((result.message_id, result.status), (self.reply.id, "started"))
        kwargs = process.call_args.kwargs
        self.assertEqual(kwargs["regenerate_of"], self.reply.id)
        self.assertEqual(kwargs["content"], "Summarize this")
        self.assertEqual(kwargs["attachments"], [{"file_id": "d"}])
        self.assertEqual(kwargs["user_id"], self.user.id)
        self.assertEqual(kwargs["browser_approval"], self.body.browser_approval)
        self.assertEqual(kwargs["browser_input"], self.body.browser_input)
        self.assertEqual(kwargs["browser_offer"], self.body.browser_offer)
        # The shown answer is kept as version 1 before the new one runs.
        self.assertEqual(self.db.add.call_args.args[0].position, 1)
        self.assertEqual((self.reply.version, self.reply.version_count), (1, 1))
        self.assertTrue(conversation.is_running)
        self.assertFalse(conversation.has_unread)
        self.assertIsNone(conversation.queue_paused_by_message_id)
        self.assertEqual(conversation.last_model, "gpt-5")
        self.db.commit.assert_awaited_once()


class SelectVersionEndpointTests(IsolatedAsyncioTestCase):
    async def _select(
        self, messages: list[Any], message_id: uuid.UUID, version: int, versions: list[Any]
    ) -> Any:
        db = AsyncMock()
        with (
            patch.object(
                chats, "_get_conversation_or_404", AsyncMock(return_value=_conversation())
            ),
            patch.object(chats, "_ordered_messages", AsyncMock(return_value=messages)),
            patch.object(chats, "reply_versions", AsyncMock(return_value=versions)),
        ):
            result = await chats.select_reply_version(
                uuid.uuid4(),
                message_id,
                ReplyVersionSelect(version=version),
                SimpleNamespace(id=uuid.uuid4()),
                db,
            )
        db.commit.assert_awaited_once()
        return result

    async def test_the_latest_reply_shows_the_chosen_version(self) -> None:
        question = _message("user", "Send the report")
        reply = _message(
            "assistant",
            "Second.",
            tool_calls=None,
            created_at=NOW,
            version=2,
            version_count=2,
            author_user_id=None,
        )
        versions = [_version(1, "Sent.", [RAN]), _version(2, "Second.")]

        result = await self._select([question, reply], reply.id, 1, versions)

        self.assertEqual((result.content, result.version, result.version_count), ("Sent.", 1, 2))
        self.assertEqual(result.taken_actions, ['Running workflow "Weekly report"'])

    async def test_an_earlier_reply_or_a_missing_version_is_refused(self) -> None:
        question = _message("user", "Hi")
        reply = _reply("Hello")
        later = _message("user", "More")
        cases = (
            ([question, reply, later], reply.id, 1, 409),
            ([question, reply], reply.id, 3, 404),
            ([question, reply], question.id, 1, 404),
        )
        for messages, message_id, version, code in cases:
            with self.assertRaises(HTTPException) as caught:
                await self._select(messages, message_id, version, [_version(1, "Hello")])
            self.assertEqual(caught.exception.status_code, code)

    async def test_a_running_conversation_keeps_its_version(self) -> None:
        with (
            patch.object(
                chats, "_get_conversation_or_404", AsyncMock(return_value=_conversation(True))
            ),
            self.assertRaises(HTTPException) as caught,
        ):
            await chats.select_reply_version(
                uuid.uuid4(), uuid.uuid4(), ReplyVersionSelect(version=1), MagicMock(), AsyncMock()
            )
        self.assertEqual(caught.exception.status_code, 409)


def _usage() -> MagicMock:
    return MagicMock(prompt_tokens=10, completion_tokens=2, total_tokens=12)


def _tool_call(name: str, arguments: dict[str, Any]) -> MagicMock:
    call = MagicMock()
    call.id = "call-1"
    call.function.name = name
    call.function.arguments = json.dumps(arguments)
    message = MagicMock(content=None, tool_calls=[call])
    return MagicMock(choices=[MagicMock(message=message)], usage=_usage())


def _text(text: str) -> MagicMock:
    message = MagicMock(content=text, tool_calls=None)
    return MagicMock(choices=[MagicMock(message=message)], usage=_usage())


class RegeneratedStreamTests(IsolatedAsyncioTestCase):
    """The stream offers a regenerated reply read-only tools and refuses any action."""

    def setUp(self) -> None:
        self.user = SimpleNamespace(id=uuid.uuid4(), email="owner@example.com", user_rules=None)
        self.db = MagicMock()
        self.db.commit = AsyncMock()
        self.db.execute = AsyncMock(return_value=MagicMock(scalar=MagicMock(return_value=0)))
        self.runner = AsyncMock(return_value=json.dumps({"status": "success", "outputs": {}}))
        self.stack = ExitStack()
        self.stack.enter_context(patch.object(ai_assistant, "record_llm_trace"))
        self.stack.enter_context(patch.object(ai_assistant, "record_run_history"))
        self.stack.enter_context(
            patch.object(ai_assistant, "run_execute_workflow_tool", self.runner)
        )
        self.stack.enter_context(
            patch.object(ai_assistant, "get_workflow_for_user", AsyncMock(return_value=None))
        )

    def tearDown(self) -> None:
        self.stack.close()

    async def _stream(
        self, responses: list[Any], guard: EarlierReply
    ) -> tuple[list[dict[str, Any]], MagicMock]:
        client = MagicMock()
        client.chat.completions.create.side_effect = responses
        events: list[dict[str, Any]] = []
        async for chunk in ai_assistant.stream_dashboard_chat(
            client,
            "gpt-5",
            "system",
            [{"role": "user", "content": "Send the weekly report"}],
            self.db,
            self.user,
            "OpenAI",
            "http://localhost",
            LLMTraceContext(
                user_id=self.user.id,
                credential_id=uuid.uuid4(),
                node_label="Dashboard Chat",
                source="dashboard_chat",
                session_id="conv-1",
            ),
            Event(),
            repeat_guard=guard,
        ):
            if chunk.startswith("data: "):
                events.append(json.loads(chunk[6:].strip()))
        return events, client

    @staticmethod
    def _offered(client: MagicMock) -> set[str]:
        tools = client.chat.completions.create.call_args_list[0].kwargs["tools"]
        return {tool["function"]["name"] for tool in tools}

    async def test_an_action_an_earlier_version_took_is_not_run_again(self) -> None:
        guard = EarlierReply.of(_reply("Sent.", [RAN]), [])
        call = _tool_call("execute_workflow", {"workflow_id": str(uuid.uuid4()), "inputs": {}})

        events, client = await self._stream([call, _text("The report already went out.")], guard)

        self.runner.assert_not_awaited()
        offered = self._offered(client)
        self.assertNotIn("execute_workflow", offered)
        self.assertNotIn("set_user_memory", offered)
        self.assertIn("list_workflows", offered)
        start = next(e for e in events if e["type"] == "tool_start")
        end = next(e for e in events if e["type"] == "tool_end")
        self.assertEqual(start["label"], "Not run again: execute_workflow")
        self.assertEqual((end["status"], end["response_summary"]), ("cancelled", NOT_RUN_AGAIN))
        tool_result = client.chat.completions.create.call_args_list[1].kwargs["messages"][-1]
        self.assertEqual(tool_result["role"], "tool")
        self.assertIn("was not run", tool_result["content"])
        text = "".join(e.get("text", "") for e in events if e["type"] == "content")
        self.assertEqual(text, "The report already went out.")

    async def test_a_reply_that_only_read_may_act(self) -> None:
        guard = EarlierReply.of(_reply("Here they are.", [LISTED]), [])

        _, client = await self._stream([_text("Done.")], guard)

        self.assertIn("execute_workflow", self._offered(client))
