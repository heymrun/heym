import asyncio
import contextlib
import json
import unittest
import uuid
from collections.abc import AsyncGenerator
from datetime import datetime, timezone
from types import TracebackType
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException
from pydantic import ValidationError

from app.api.chats import (
    clear_conversations,
    create_conversation,
    delete_conversation,
    delete_queued_message,
    get_conversation,
    list_conversations,
    stream_conversation,
    update_conversation,
    update_queued_message,
)
from app.db.models import (
    CredentialType,
    DashboardChatQueueItem,
    DashboardConversation,
    DashboardMessage,
)
from app.models.chat_schemas import ConversationCreate, ConversationUpdate, QueuedMessageUpdate


def _make_user(user_id: uuid.UUID | None = None) -> MagicMock:
    user = MagicMock()
    user.id = user_id or uuid.uuid4()
    return user


def _make_conversation(
    user_id: uuid.UUID,
    title: str = "Test Chat",
    is_pinned: bool = False,
) -> DashboardConversation:
    conv = DashboardConversation()
    conv.id = uuid.uuid4()
    conv.user_id = user_id
    conv.title = title
    conv.is_pinned = is_pinned
    conv.is_running = False
    conv.has_unread = False
    conv.last_credential_id = None
    conv.last_model = None
    conv.queue_paused_by_message_id = None
    conv.created_at = datetime.now(timezone.utc)
    conv.updated_at = datetime.now(timezone.utc)
    conv.messages = []
    conv.queue_items = []
    return conv


def _make_queue_item(conversation_id: uuid.UUID) -> DashboardChatQueueItem:
    now = datetime.now(timezone.utc)
    item = DashboardChatQueueItem()
    item.id = uuid.uuid4()
    item.conversation_id = conversation_id
    item.content = "queued"
    item.credential_id = uuid.uuid4()
    item.model = "gpt-4o"
    item.attachment = None
    item.created_at = now
    item.updated_at = now
    return item


def _make_db(scalars_result: list | None = None, scalar_one: object = None) -> AsyncMock:
    mock_db = AsyncMock()
    mock_result = MagicMock()
    if scalars_result is not None:
        mock_result.scalars.return_value.all.return_value = scalars_result
    mock_result.scalar_one_or_none.return_value = scalar_one
    mock_db.execute.return_value = mock_result
    return mock_db


def _close_created_task(coro: object) -> MagicMock:
    if hasattr(coro, "close"):
        coro.close()
    return MagicMock()


class _QueueContext:
    def __init__(self, queue: asyncio.Queue[object | None] | None) -> None:
        self.queue = queue

    async def __aenter__(self) -> asyncio.Queue[object | None] | None:
        return self.queue

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        return None


class TestListConversations(unittest.IsolatedAsyncioTestCase):
    async def test_returns_empty_list_when_no_conversations(self) -> None:
        user = _make_user()
        mock_db = _make_db(scalars_result=[])

        result = await list_conversations(current_user=user, db=mock_db)

        self.assertEqual(result.conversations, [])

    async def test_returns_conversations_for_user(self) -> None:
        user = _make_user()
        conv = _make_conversation(user.id, title="My Chat")
        mock_db = _make_db(scalars_result=[conv])

        result = await list_conversations(current_user=user, db=mock_db)

        self.assertEqual(len(result.conversations), 1)
        self.assertEqual(result.conversations[0].title, "My Chat")

    async def test_pinned_conversations_appear_first(self) -> None:
        user = _make_user()
        pinned = _make_conversation(user.id, title="Pinned", is_pinned=True)
        unpinned = _make_conversation(user.id, title="Unpinned", is_pinned=False)
        mock_db = _make_db(scalars_result=[pinned, unpinned])

        result = await list_conversations(current_user=user, db=mock_db)

        self.assertTrue(result.conversations[0].is_pinned)
        self.assertFalse(result.conversations[1].is_pinned)


class TestCreateConversation(unittest.IsolatedAsyncioTestCase):
    async def test_creates_with_given_title(self) -> None:
        user = _make_user()
        mock_db = AsyncMock()

        added: list[DashboardConversation] = []
        mock_db.add = MagicMock(side_effect=lambda obj: added.append(obj))

        async def fake_refresh(obj: DashboardConversation) -> None:
            obj.id = uuid.uuid4()
            obj.is_pinned = False
            obj.is_running = False
            obj.has_unread = False
            obj.created_at = datetime.now(timezone.utc)
            obj.updated_at = datetime.now(timezone.utc)

        mock_db.refresh.side_effect = fake_refresh

        result = await create_conversation(
            body=ConversationCreate(title="Hello"),
            current_user=user,
            db=mock_db,
        )

        self.assertEqual(result.title, "Hello")
        mock_db.add.assert_called_once()
        mock_db.commit.assert_awaited_once()

    async def test_defaults_title_to_new_chat(self) -> None:
        user = _make_user()
        mock_db = AsyncMock()

        added: list[DashboardConversation] = []
        mock_db.add = MagicMock(side_effect=lambda obj: added.append(obj))

        async def fake_refresh(obj: DashboardConversation) -> None:
            obj.id = uuid.uuid4()
            obj.is_pinned = False
            obj.is_running = False
            obj.has_unread = False
            obj.created_at = datetime.now(timezone.utc)
            obj.updated_at = datetime.now(timezone.utc)

        mock_db.refresh.side_effect = fake_refresh

        await create_conversation(
            body=ConversationCreate(),
            current_user=user,
            db=mock_db,
        )

        self.assertEqual(added[0].title, "New Chat")


class TestGetConversation(unittest.IsolatedAsyncioTestCase):
    async def test_returns_conversation_with_messages(self) -> None:
        user = _make_user()
        conv = _make_conversation(user.id)
        credential_id = uuid.uuid4()
        conv.last_credential_id = credential_id
        conv.last_model = "gpt-4o"
        msg = DashboardMessage()
        msg.id = uuid.uuid4()
        msg.conversation_id = conv.id
        msg.role = "user"
        msg.content = "Hello"
        msg.created_at = datetime.now(timezone.utc)
        conv.messages = [msg]
        queued = _make_queue_item(conv.id)
        queued.content = "Queued follow-up"
        conv.queue_items = [queued]

        mock_db = _make_db(scalar_one=conv)

        result = await get_conversation(
            conversation_id=conv.id,
            current_user=user,
            db=mock_db,
        )

        self.assertEqual(result.id, conv.id)
        self.assertEqual(result.last_credential_id, credential_id)
        self.assertEqual(result.last_model, "gpt-4o")
        self.assertEqual(len(result.messages), 1)
        self.assertEqual(result.messages[0].content, "Hello")
        self.assertEqual(len(result.queued_messages), 1)
        self.assertEqual(result.queued_messages[0].content, "Queued follow-up")

    async def test_raises_404_for_wrong_user(self) -> None:
        user = _make_user()
        mock_db = _make_db(scalar_one=None)

        with self.assertRaises(HTTPException) as ctx:
            await get_conversation(
                conversation_id=uuid.uuid4(),
                current_user=user,
                db=mock_db,
            )

        self.assertEqual(ctx.exception.status_code, 404)


class TestUpdateConversation(unittest.IsolatedAsyncioTestCase):
    async def test_renames_conversation(self) -> None:
        user = _make_user()
        conv = _make_conversation(user.id, title="Old Title")
        mock_db = _make_db(scalar_one=conv)
        mock_db.refresh.side_effect = AsyncMock()

        result = await update_conversation(
            conversation_id=conv.id,
            body=ConversationUpdate(title="New Title"),
            current_user=user,
            db=mock_db,
        )

        self.assertEqual(conv.title, "New Title")
        self.assertEqual(result.title, "New Title")

    async def test_pins_conversation(self) -> None:
        user = _make_user()
        conv = _make_conversation(user.id, is_pinned=False)
        mock_db = _make_db(scalar_one=conv)
        mock_db.refresh.side_effect = AsyncMock()

        await update_conversation(
            conversation_id=conv.id,
            body=ConversationUpdate(is_pinned=True),
            current_user=user,
            db=mock_db,
        )

        self.assertTrue(conv.is_pinned)

    async def test_raises_404_for_wrong_user(self) -> None:
        user = _make_user()
        mock_db = _make_db(scalar_one=None)

        with self.assertRaises(HTTPException) as ctx:
            await update_conversation(
                conversation_id=uuid.uuid4(),
                body=ConversationUpdate(title="x"),
                current_user=user,
                db=mock_db,
            )

        self.assertEqual(ctx.exception.status_code, 404)

    def test_title_is_stored_trimmed(self) -> None:
        self.assertEqual(ConversationUpdate(title="  Weekly report  ").title, "Weekly report")

    def test_refuses_titles_the_column_cannot_hold(self) -> None:
        for title in ("", "   ", "x" * 256):
            with self.subTest(length=len(title)), self.assertRaises(ValidationError):
                ConversationUpdate(title=title)

    def test_accepts_a_255_character_title(self) -> None:
        self.assertEqual(ConversationUpdate(title="x" * 255).title, "x" * 255)

    def test_pin_toggle_leaves_the_title_alone(self) -> None:
        body = ConversationUpdate(is_pinned=True)
        self.assertIsNone(body.title)
        self.assertTrue(body.is_pinned)


class TestDeleteConversation(unittest.IsolatedAsyncioTestCase):
    async def test_deletes_conversation(self) -> None:
        user = _make_user()
        conv = _make_conversation(user.id)
        mock_db = _make_db(scalar_one=conv)

        await delete_conversation(
            conversation_id=conv.id,
            current_user=user,
            db=mock_db,
        )

        mock_db.delete.assert_awaited_once_with(conv)
        mock_db.commit.assert_awaited()

    async def test_raises_404_for_wrong_user(self) -> None:
        user = _make_user()
        mock_db = _make_db(scalar_one=None)

        with self.assertRaises(HTTPException) as ctx:
            await delete_conversation(
                conversation_id=uuid.uuid4(),
                current_user=user,
                db=mock_db,
            )

        self.assertEqual(ctx.exception.status_code, 404)


class TestQueuedMessages(unittest.IsolatedAsyncioTestCase):
    async def test_update_queued_message_publishes_running_event(self) -> None:
        user = _make_user()
        conv = _make_conversation(user.id)
        conv.is_running = True
        item = _make_queue_item(conv.id)

        conv_result = MagicMock()
        conv_result.scalar_one_or_none.return_value = conv
        item_result = MagicMock()
        item_result.scalar_one_or_none.return_value = item
        mock_db = AsyncMock()
        mock_db.execute.side_effect = [conv_result, item_result]

        with patch("app.api.chats.registry.publish", new_callable=AsyncMock) as publish:
            result = await update_queued_message(
                conversation_id=conv.id,
                item_id=item.id,
                body=QueuedMessageUpdate(content="  updated message  "),
                current_user=user,
                db=mock_db,
            )

        self.assertEqual(item.content, "updated message")
        self.assertEqual(result.content, "updated message")
        mock_db.commit.assert_awaited_once()
        publish.assert_awaited_once()
        self.assertEqual(publish.await_args.args[1]["type"], "queued_message_updated")

    async def test_delete_queued_message_publishes_running_event(self) -> None:
        user = _make_user()
        conv = _make_conversation(user.id)
        conv.is_running = True
        item = _make_queue_item(conv.id)

        conv_result = MagicMock()
        conv_result.scalar_one_or_none.return_value = conv
        item_result = MagicMock()
        item_result.scalar_one_or_none.return_value = item
        mock_db = AsyncMock()
        mock_db.execute.side_effect = [conv_result, item_result]

        with patch("app.api.chats.registry.publish", new_callable=AsyncMock) as publish:
            await delete_queued_message(
                conversation_id=conv.id,
                item_id=item.id,
                current_user=user,
                db=mock_db,
            )

        mock_db.delete.assert_awaited_once_with(item)
        mock_db.commit.assert_awaited_once()
        publish.assert_awaited_once_with(
            str(conv.id),
            {"type": "queued_message_deleted", "queued_message_id": str(item.id)},
        )


class TestClearConversations(unittest.IsolatedAsyncioTestCase):
    async def test_deletes_all_conversations_for_user(self) -> None:
        user = _make_user()
        mock_db = AsyncMock()

        running = MagicMock()
        running.scalars.return_value.all.return_value = []
        mock_db.execute.side_effect = [running, MagicMock()]

        await clear_conversations(current_user=user, db=mock_db)

        # One read for running conversations to stop, then the delete.
        self.assertEqual(mock_db.execute.await_count, 2)
        mock_db.commit.assert_awaited_once()


class TestStreamConversation(unittest.IsolatedAsyncioTestCase):
    async def test_emits_keepalive_while_waiting_for_chat_events(self) -> None:
        user = _make_user()
        conv = _make_conversation(user.id)
        queue: asyncio.Queue[object | None] = asyncio.Queue()
        mock_db = AsyncMock()

        @contextlib.asynccontextmanager
        async def _fake_session() -> AsyncGenerator[AsyncMock, None]:
            yield mock_db

        with (
            patch(
                "app.api.chats._get_conversation_or_404",
                new_callable=AsyncMock,
                return_value=conv,
            ),
            patch("app.api.chats.async_session_maker", _fake_session),
            patch("app.api.chats.registry.subscribe", return_value=_QueueContext(queue)),
            patch("app.api.chats.CHAT_STREAM_KEEPALIVE_SECONDS", 0.001),
        ):
            response = await stream_conversation(
                conversation_id=conv.id,
                user_id=user.id,
            )

            stream = response.body_iterator
            self.assertEqual(await stream.__anext__(), ": ping\n\n")

            await queue.put({"type": "content", "text": "hello"})
            self.assertEqual(
                await stream.__anext__(),
                'data: {"type": "content", "text": "hello"}\n\n',
            )

            await queue.put({"type": "assistant_done", "message_id": "msg-1"})
            self.assertEqual(
                await stream.__anext__(),
                'data: {"type": "assistant_done", "message_id": "msg-1"}\n\n',
            )

            await queue.put(None)
            self.assertEqual(await stream.__anext__(), 'data: {"type": "done"}\n\n')


class TestSendMessageAuth(unittest.IsolatedAsyncioTestCase):
    async def test_raises_404_when_conversation_not_found(self) -> None:
        from app.api.chats import send_message
        from app.models.chat_schemas import MessageCreate

        user = _make_user()
        mock_db = _make_db(scalar_one=None)

        with self.assertRaises(HTTPException) as ctx:
            await send_message(
                http_request=MagicMock(),
                conversation_id=uuid.uuid4(),
                body=MessageCreate(
                    content="hello", credential_id=str(uuid.uuid4()), model="gpt-4o"
                ),
                current_user=user,
                db=mock_db,
            )

        self.assertEqual(ctx.exception.status_code, 404)

    async def test_uses_accessible_credential_and_returns_202(self) -> None:
        from app.api.chats import send_message
        from app.models.chat_schemas import MessageCreate

        user = _make_user()
        conv = _make_conversation(user.id)
        credential_id = uuid.uuid4()
        credential = MagicMock()
        credential.id = credential_id
        credential.type = CredentialType.openai
        credential.encrypted_config = "encrypted-config"

        conv_result = MagicMock()
        conv_result.scalar_one_or_none.return_value = conv
        messages_result = MagicMock()
        messages_result.scalars.return_value.all.return_value = []
        mock_db = AsyncMock()
        mock_db.execute.side_effect = [conv_result, messages_result]
        mock_db.add = MagicMock()

        with (
            patch(
                "app.api.chats.get_accessible_credential",
                AsyncMock(return_value=credential),
            ) as get_accessible,
            patch(
                "app.api.chats._build_user_message",
                return_value={"role": "user", "content": "hello"},
            ),
            patch("app.api.chats.build_public_base_url", return_value="http://testserver"),
            patch("app.api.chats.registry.create_task", new_callable=AsyncMock),
            patch("asyncio.create_task", side_effect=_close_created_task),
        ):
            result = await send_message(
                http_request=MagicMock(),
                conversation_id=conv.id,
                body=MessageCreate(
                    content="hello",
                    credential_id=str(credential_id),
                    model="gpt-4o",
                ),
                current_user=user,
                db=mock_db,
            )

        self.assertEqual(result.conversation_id, conv.id)
        get_accessible.assert_awaited_once_with(mock_db, credential_id, user.id)
        mock_db.commit.assert_awaited()

    async def test_send_message_saves_credential_and_model_to_conversation(self) -> None:
        from app.api.chats import send_message
        from app.models.chat_schemas import MessageCreate

        user = _make_user()
        conv = _make_conversation(user.id)
        credential_id = uuid.uuid4()
        credential = MagicMock()
        credential.id = credential_id
        credential.type = CredentialType.openai
        credential.encrypted_config = "encrypted-config"

        conv_result = MagicMock()
        conv_result.scalar_one_or_none.return_value = conv
        messages_result = MagicMock()
        messages_result.scalars.return_value.all.return_value = []
        mock_db = AsyncMock()
        mock_db.execute.side_effect = [conv_result, messages_result]
        mock_db.add = MagicMock()

        with (
            patch(
                "app.api.chats.get_accessible_credential",
                AsyncMock(return_value=credential),
            ),
            patch(
                "app.api.chats._build_user_message",
                return_value={"role": "user", "content": "hello"},
            ),
            patch("app.api.chats.build_public_base_url", return_value="http://testserver"),
            patch("app.api.chats.registry.create_task", new_callable=AsyncMock),
            patch("asyncio.create_task", side_effect=_close_created_task),
        ):
            await send_message(
                http_request=MagicMock(),
                conversation_id=conv.id,
                body=MessageCreate(
                    content="hello",
                    credential_id=str(credential_id),
                    model="gpt-4o",
                ),
                current_user=user,
                db=mock_db,
            )

        self.assertEqual(conv.last_credential_id, credential_id)
        self.assertEqual(conv.last_model, "gpt-4o")


class TestGenerateConversationTitle(unittest.IsolatedAsyncioTestCase):
    async def test_fallback_uses_first_word(self) -> None:
        from app.services.chat_title import fallback_title as _fallback_title_from_content

        self.assertEqual(
            _fallback_title_from_content("Please explain dashboard automation history"),
            "Please explain dashboard automation history...",
        )

    async def test_fallback_uses_first_space_after_50_characters(self) -> None:
        from app.services.chat_title import fallback_title as _fallback_title_from_content

        self.assertEqual(
            _fallback_title_from_content(
                "Please explain dashboard automation history for account owners today"
            ),
            "Please explain dashboard automation history for account...",
        )

    async def test_fallback_fits_the_title_column_after_a_long_word(self) -> None:
        from app.services.chat_title import fallback_title as _fallback_title_from_content

        link = "https://reports.example.com/summary.pdf?X-Amz-Signature=" + "a" * 300
        title = _fallback_title_from_content(f"Please summarize the quarterly report {link} now")

        self.assertEqual(title, "Please summarize the quarterly report https://repo...")
        self.assertLessEqual(len(title), 255)

    async def test_fallback_ignores_attachment_metadata(self) -> None:
        from app.services.chat_title import fallback_title as _fallback_title_from_content

        self.assertEqual(
            _fallback_title_from_content("Summarize this\n\n[ATTACHED FILE: report.pdf]\nText"),
            "Summarize this...",
        )

    async def test_fallback_ignores_context_block(self) -> None:
        from app.services.chat_title import fallback_title as _fallback_title_from_content

        self.assertEqual(
            _fallback_title_from_content(
                "Why is it slow?\n\n[HEYM CONTEXT]\n"
                "- Workflow: Lead details (workflow_id: 9f1c2b7e-0d4a-4c1e-9b7a-1a2b3c4d5e6f)"
            ),
            "Why is it slow...",
        )

    async def test_endpoint_stores_fallback_title_for_new_chat(self) -> None:
        from app.api.chats import generate_conversation_title
        from app.models.chat_schemas import ConversationTitleGenerate

        user = _make_user()
        conv = _make_conversation(user.id, title="New Chat")
        user_msg = DashboardMessage()
        user_msg.role = "user"
        user_msg.content = "Why do I get a 500?"
        assistant_msg = DashboardMessage()
        assistant_msg.role = "assistant"
        assistant_msg.content = "The credential field is wrong."

        conv_result = MagicMock()
        conv_result.scalar_one_or_none.return_value = conv
        messages_result = MagicMock()
        messages_result.scalars.return_value.all.return_value = [user_msg, assistant_msg]

        mock_db = AsyncMock()
        mock_db.execute.side_effect = [conv_result, messages_result]

        result = await generate_conversation_title(
            conversation_id=conv.id,
            body=ConversationTitleGenerate(
                credential_id=str(uuid.UUID(int=1)),
                model="gpt-4o",
            ),
            current_user=user,
            db=mock_db,
        )

        self.assertEqual(result.title, "Why do I get a 500...")
        self.assertEqual(conv.title, "Why do I get a 500...")
        mock_db.commit.assert_awaited_once()
        mock_db.refresh.assert_awaited_once_with(conv)

    async def test_endpoint_does_not_overwrite_manual_title(self) -> None:
        from app.api.chats import generate_conversation_title
        from app.models.chat_schemas import ConversationTitleGenerate

        conv = _make_conversation(uuid.uuid4(), title="Manual Title")
        user = _make_user(conv.user_id)
        mock_db = _make_db(scalar_one=conv)

        result = await generate_conversation_title(
            conversation_id=conv.id,
            body=ConversationTitleGenerate(
                credential_id=str(uuid.UUID(int=1)),
                model="gpt-4o",
            ),
            current_user=user,
            db=mock_db,
        )

        self.assertEqual(result.title, "Manual Title")
        self.assertEqual(conv.title, "Manual Title")
        mock_db.commit.assert_not_awaited()


class IngestToolEventTests(unittest.TestCase):
    def test_sse_tool_end_uses_structured_result_not_display_summary(self) -> None:
        from app.api.ai_assistant import _chat_tool_lifecycle_status, _tool_end_yield

        cases = [
            (
                "create_board_task",
                "Created task 'Fix request timeout' on board 'Infra'",
                {"task": {"title": "Fix request timeout"}, "board": {"name": "Infra"}},
                "success",
            ),
            (
                "get_card_detail",
                "Card 'Cancelled deployment': active, 2 comment(s), 1 run(s)",
                {"title": "Cancelled deployment", "status": "active"},
                "success",
            ),
            (
                "get_card_detail",
                "Card 'Foo': error, 0 comment(s), 0 run(s)",
                {"title": "Foo", "status": "error"},
                "success",
            ),
            (
                "execute_workflow",
                "Workflow execution finished",
                {"status": "timeout", "error": "Execution timed out"},
                "timeout",
            ),
            (
                "execute_workflow",
                "Waiting for approval",
                {"status": "pending"},
                "pending",
            ),
            (
                "execute_workflow",
                "Execution stopped",
                {"status": "cancelled", "error": "Workflow execution cancelled"},
                "cancelled",
            ),
            (
                "search_documentation",
                "Search finished",
                {"error": "Search backend failed"},
                "error",
            ),
            (
                "search_documentation",
                "Search finished",
                {"status": "error", "error": "Variable 'request timeout' not found"},
                "error",
            ),
            (
                "search_documentation",
                "Search finished",
                {"status": "error", "error": "Cancelled deployment"},
                "error",
            ),
            (
                "search_documentation",
                "Search finished",
                {"error": "Variable 'request timeout' not found"},
                "error",
            ),
            (
                "search_documentation",
                "Search finished",
                {"error": "Cancelled deployment"},
                "error",
            ),
            (
                "search_documentation",
                "Search finished",
                {"status": "", "error": "boom"},
                "error",
            ),
            (
                "execute_workflow",
                "Execution stopped",
                {"status": "canceled", "error": "Execution canceled"},
                "cancelled",
            ),
        ]
        for tool_name, summary, tool_result, expected in cases:
            with self.subTest(summary=summary):
                status = _chat_tool_lifecycle_status(tool_name, tool_result)
                chunk = _tool_end_yield("tc_1", summary, 42.0, status=status)
                payload = json.loads(chunk.removeprefix("data: ").strip())
                self.assertEqual(payload["status"], expected)

    def test_cancelled_tool_end_closes_started_tool_with_cancelled_status(self) -> None:
        from app.api.ai_assistant import _cancelled_tool_end_yield

        run_steps: list[dict] = []
        result = json.dumps({"status": "cancelled", "error": "Execution cancelled"})
        chunk = _cancelled_tool_end_yield(
            "tc_cancel",
            name="execute_workflow",
            step_label="Running workflow...",
            request={"workflow_id": "wf-1"},
            result=result,
            step_start=0.0,
            run_steps=run_steps,
        )
        payload = json.loads(chunk.removeprefix("data: ").strip())
        self.assertEqual(payload["type"], "tool_end")
        self.assertEqual(payload["id"], "tc_cancel")
        self.assertEqual(payload["status"], "cancelled")
        self.assertEqual(len(run_steps), 1)
        self.assertEqual(run_steps[0]["tool"], "execute_workflow")
        self.assertEqual(run_steps[0]["request"], {"workflow_id": "wf-1"})

    def test_tool_start_appends_running_entry(self) -> None:
        from app.services.chat_reply_record import ingest_tool_event

        bucket: list[dict] = []
        ingest_tool_event(
            bucket,
            {
                "type": "tool_start",
                "id": "tc_1",
                "name": "list_workflows",
                "label": "Listing workflows...",
                "args": {"k": "v"},
            },
        )
        self.assertEqual(len(bucket), 1)
        self.assertEqual(bucket[0]["id"], "tc_1")
        self.assertEqual(bucket[0]["status"], "running")
        self.assertEqual(bucket[0]["args"], {"k": "v"})

    def test_text_between_tool_calls_stays_with_the_next_call(self) -> None:
        from app.models.chat_schemas import ToolCallRecord
        from app.services.chat_reply_record import RoundNarration, ingest_tool_event

        narration = RoundNarration()
        bucket: list[dict] = []
        narration.add({"type": "draft", "round": 1, "text": "Checking the "})
        narration.add({"type": "draft", "round": 1, "text": "file first."})
        ingest_tool_event(bucket, {"type": "tool_start", "id": "a"}, narration.take())
        ingest_tool_event(bucket, {"type": "tool_start", "id": "b"}, narration.take())
        narration.add({"type": "draft", "round": 2, "text": "stale"})
        narration.add({"type": "draft", "round": 3, "text": "Fixing it with `converter`:"})
        ingest_tool_event(bucket, {"type": "tool_start", "id": "c"}, narration.take())

        self.assertEqual(bucket[0]["narration"], "Checking the file first.")
        self.assertNotIn("narration", bucket[1])
        self.assertEqual(bucket[2]["narration"], "Fixing it with `converter`:")
        self.assertEqual(
            ToolCallRecord.model_validate({**bucket[2], "label": ""}).narration,
            "Fixing it with `converter`:",
        )

    def test_a_questions_block_is_not_kept_as_narration(self) -> None:
        from app.services.chat_reply_record import RoundNarration

        narration = RoundNarration()
        narration.add({"round": 1, "text": "One question:\n```heym-clarify\n{}\n```"})
        self.assertEqual(narration.take(), "One question:")
        self.assertEqual(narration.take(), "")

    def test_tool_end_updates_matching_entry(self) -> None:
        from app.services.chat_reply_record import ingest_tool_event

        bucket: list[dict] = [
            {
                "id": "tc_1",
                "name": "list_workflows",
                "label": "Listing...",
                "args": {},
                "status": "running",
            }
        ]
        ingest_tool_event(
            bucket,
            {
                "type": "tool_end",
                "id": "tc_1",
                "response_summary": "3 workflows",
                "elapsed_ms": 42.0,
                "status": "success",
            },
        )
        self.assertEqual(bucket[0]["status"], "success")
        self.assertEqual(bucket[0]["response_summary"], "3 workflows")
        self.assertEqual(bucket[0]["elapsed_ms"], 42.0)

    def test_compressed_appends_compression_entry(self) -> None:
        from app.services.chat_reply_record import ingest_tool_event

        bucket: list[dict] = []
        ingest_tool_event(
            bucket,
            {
                "type": "compressed",
                "messages_compressed": 18,
                "tokens_before": 98_000,
                "tokens_after": 12_000,
                "elapsed_ms": 412.0,
            },
        )
        self.assertEqual(len(bucket), 1)
        self.assertEqual(bucket[0]["name"], "_context_compression")
        self.assertEqual(bucket[0]["status"], "compressed")
        self.assertEqual(bucket[0]["args"], {"messages_compressed": 18})
        self.assertEqual(bucket[0]["response_summary"], "~98k → ~12k tokens")
