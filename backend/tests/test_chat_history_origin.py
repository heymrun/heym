"""Chat history: who started a conversation, its first request, and delete stopping a turn."""

import asyncio
import contextlib
import unittest
import uuid
from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from app.api import chats
from app.api.deps import get_token_client
from app.api.mcp import mcp_sse_post_endpoint
from app.models.chat_schemas import ConversationCreate
from app.services.chat_history_search import (
    INTEGRATION_SOURCES,
    first_request_of,
    normalized_query,
    snippet,
    title_matches,
)
from app.services.heym_agent.errors import AgentError
from app.services.mcp_chat_service import (
    build_chat_mcp_tool,
    normalize_user_request,
    run_chat_tool,
)
from app.services.mcp_elicitation import (
    MCP_SESSION_HEADER,
    MCPClientChannel,
    client_label,
    decode_client_label,
    decode_client_session,
    encode_client_session,
)
from app.services.mcp_session import MCPSSEChannelStore
from tests.test_mcp_elicitation import _FakeSessionContext, _request, _tool_call


def _message(role: str, content: str) -> SimpleNamespace:
    return SimpleNamespace(role=role, content=content)


def _conversation(source: str = "chat", first_request: str | None = None) -> SimpleNamespace:
    return SimpleNamespace(source=source, first_request=first_request)


class FirstRequestTests(unittest.TestCase):
    def test_a_person_wrote_the_first_message_of_a_chat(self) -> None:
        found = first_request_of(
            _conversation("chat"),
            [_message("user", "Plan my week\n\n[HEYM CONTEXT]\nx"), _message("user", "Later")],
        )
        assert found is not None
        self.assertEqual((found.text, found.kind), ("Plan my week", "user"))

    def test_an_integration_wrote_the_first_message_of_its_conversations(self) -> None:
        for source in sorted(INTEGRATION_SOURCES):
            with self.subTest(source=source):
                found = first_request_of(
                    _conversation(source), [_message("user", "READ ONLY: list workflows")]
                )
                assert found is not None
                self.assertEqual(found.kind, "integration")
                self.assertEqual(found.text, "READ ONLY: list workflows")

    def test_the_users_own_words_win_when_the_integration_passed_them(self) -> None:
        found = first_request_of(
            _conversation("mcp", "Which runs failed today?"),
            [_message("user", "READ ONLY: get failed runs for today")],
        )
        assert found is not None
        self.assertEqual((found.text, found.kind), ("Which runs failed today?", "user"))

    def test_nothing_recorded_is_not_guessed(self) -> None:
        self.assertIsNone(first_request_of(_conversation("mcp"), []))
        self.assertIsNone(first_request_of(_conversation("chat"), [_message("assistant", "Hi")]))
        attachment_only = _message("user", "\n\n[ATTACHED FILE: a.txt]\nbody")
        self.assertIsNone(first_request_of(_conversation("chat"), [attachment_only]))


class SearchHelperTests(unittest.TestCase):
    def test_the_query_is_one_trimmed_line(self) -> None:
        self.assertEqual(normalized_query("  berlin\n trip "), "berlin trip")
        self.assertIsNone(normalized_query("   "))
        self.assertIsNone(normalized_query(None))

    def test_the_snippet_surrounds_the_first_hit(self) -> None:
        text = "start " + "x " * 60 + "the Munich invoices " + "y " * 60
        found = snippet(text, "munich")
        self.assertIn("Munich invoices", found)
        self.assertTrue(found.startswith("…") and found.endswith("…"))
        self.assertLessEqual(len(found), 122)
        self.assertEqual(snippet("Short text", "short"), "Short text")

    def test_title_matching_ignores_case(self) -> None:
        self.assertTrue(title_matches("Berlin trip", "BERLIN"))
        self.assertFalse(title_matches("Berlin trip", "50%"))


class WorkClientTests(unittest.IsolatedAsyncioTestCase):
    async def _create(self, token_client: str | None, body: dict[str, Any]) -> Any:
        db = AsyncMock()
        db.add = MagicMock()
        user = SimpleNamespace(id=uuid.uuid4())
        with patch.object(chats.ConversationResponse, "model_validate", MagicMock()):
            await chats.create_conversation(
                ConversationCreate(**body), current_user=user, token_client=token_client, db=db
            )
        return db.add.call_args.args[0]

    async def test_a_conversation_created_with_works_token_is_works(self) -> None:
        created = await self._create("work", {})
        self.assertEqual(created.client, "work")

    async def test_heyms_own_chat_and_the_request_body_cannot_claim_it(self) -> None:
        self.assertIsNone((await self._create(None, {})).client)
        self.assertIsNone((await self._create(None, {"client": "work"})).client)
        self.assertIsNone((await self._create("other", {})).client)

    async def test_the_token_names_its_app_only_when_its_binding_holds(self) -> None:
        request = SimpleNamespace(cookies={}, headers={})
        credentials = SimpleNamespace(credentials="token")
        with patch(
            "app.api.deps.resolve_token_claims",
            AsyncMock(return_value=SimpleNamespace(client="work")),
        ):
            self.assertEqual(await get_token_client(request, credentials), "work")
        with patch("app.api.deps.resolve_token_claims", AsyncMock(return_value=None)):
            self.assertIsNone(await get_token_client(request, credentials))
        self.assertIsNone(await get_token_client(request, None))


class MCPClientLabelTests(unittest.TestCase):
    def test_claude_and_chatgpt_are_named_and_nothing_else_is_guessed(self) -> None:
        cases = [
            ({"name": "claude-ai", "version": "0.1"}, "claude"),
            ({"name": "claude-code"}, "claude"),
            ({"name": "connector", "title": "Claude"}, "claude"),
            ({"name": "openai-mcp"}, "chatgpt"),
            ({"name": "ChatGPT"}, "chatgpt"),
            ({"name": "openai-agents"}, None),
            ({"name": "cursor-vscode"}, None),
            ({}, None),
            ("claude", None),
            (None, None),
        ]
        for info, expected in cases:
            with self.subTest(info=info):
                self.assertEqual(client_label(info), expected)

    def test_the_session_id_carries_the_client_for_its_user_and_server_only(self) -> None:
        user_id, server_id = uuid.uuid4(), uuid.uuid4()
        token = encode_client_session(
            user_id=user_id, server_id=server_id, modes=frozenset({"url"}), client="chatgpt"
        )
        self.assertEqual(
            decode_client_label(token, user_id=user_id, server_id=server_id), "chatgpt"
        )
        self.assertEqual(
            decode_client_session(token, user_id=user_id, server_id=server_id),
            frozenset({"url"}),
        )
        self.assertIsNone(decode_client_label(token, user_id=uuid.uuid4(), server_id=server_id))
        self.assertIsNone(decode_client_label(token, user_id=user_id, server_id=None))
        self.assertIsNone(decode_client_label("forged", user_id=user_id, server_id=server_id))
        other = encode_client_session(
            user_id=user_id, server_id=None, modes=frozenset(), client="cursor"
        )
        self.assertIsNone(decode_client_label(other, user_id=user_id, server_id=None))

    def test_a_legacy_sse_session_keeps_its_client_until_it_closes(self) -> None:
        store = MCPSSEChannelStore()
        store.set_client_label("unknown", "claude")
        self.assertIsNone(store.client_label("unknown"))
        store.register("session")
        store.set_client_label("session", "claude")
        self.assertEqual(store.client_label("session"), "claude")
        store.unregister("session")
        self.assertIsNone(store.client_label("session"))


class MCPTransportClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_initialize_signs_the_client_and_tool_calls_receive_it(self) -> None:
        user_id = uuid.uuid4()
        initialize = {
            "jsonrpc": "2.0",
            "id": 0,
            "method": "initialize",
            "params": {"capabilities": {}, "clientInfo": {"name": "claude-ai", "version": "1"}},
        }
        with patch(
            "app.api.mcp.async_session_maker", MagicMock(return_value=_FakeSessionContext())
        ):
            response = await mcp_sse_post_endpoint(
                request=_request("/api/mcp/sse", initialize),
                mcp_user=SimpleNamespace(id=user_id),
            )
        token = response.headers[MCP_SESSION_HEADER]
        self.assertEqual(decode_client_label(token, user_id=user_id, server_id=None), "claude")

        seen: dict[str, MCPClientChannel] = {}

        async def fake_dispatch(*_args: object, **kwargs: Any) -> dict[str, Any]:
            seen["client"] = kwargs["client"]
            return {"jsonrpc": "2.0", "id": "call-1", "result": {"content": [], "isError": False}}

        with (
            patch("app.api.mcp._dispatch_mcp_jsonrpc", AsyncMock(side_effect=fake_dispatch)),
            patch("app.api.mcp.async_session_maker", MagicMock(return_value=_FakeSessionContext())),
        ):
            streamed = await mcp_sse_post_endpoint(
                request=_request(
                    "/api/mcp/sse",
                    _tool_call(),
                    headers=[(MCP_SESSION_HEADER.lower().encode(), token.encode())],
                ),
                mcp_user=SimpleNamespace(id=user_id),
            )
            async for _chunk in streamed.body_iterator:
                pass
        self.assertEqual(seen["client"].client, "claude")


class UserRequestArgumentTests(unittest.IsolatedAsyncioTestCase):
    def test_the_tool_offers_an_optional_user_request(self) -> None:
        tool = build_chat_mcp_tool()
        self.assertIn("user_request", tool.inputSchema.properties)
        self.assertEqual(tool.inputSchema.required, ["message"])

    def test_the_argument_is_trimmed_text_or_nothing(self) -> None:
        self.assertIsNone(normalize_user_request({}))
        self.assertIsNone(normalize_user_request({"user_request": "   "}))
        self.assertEqual(normalize_user_request({"user_request": " Hi "}), "Hi")
        with self.assertRaises(AgentError):
            normalize_user_request({"user_request": 3})
        with self.assertRaises(AgentError):
            normalize_user_request({"user_request": "x" * 20001})

    async def test_the_tool_passes_the_users_words_and_client_to_the_turn(self) -> None:
        run_turn = AsyncMock(return_value="result")
        client = MCPClientChannel(frozenset(), AsyncMock(), client="claude")
        with patch("app.services.mcp_chat_service.run_agent_turn", run_turn):
            await run_chat_tool(
                AsyncMock(),
                user_id=uuid.uuid4(),
                settings=SimpleNamespace(),
                arguments={"message": "READ ONLY: list runs", "user_request": "Show my runs"},
                public_base_url="https://heym.test",
                client=client,
            )
        request = run_turn.await_args.args[0]
        self.assertEqual(request.user_request, "Show my runs")
        self.assertIs(request.client, client)


def _sessions(assistant: SimpleNamespace) -> Any:
    db = AsyncMock()
    db.add = MagicMock()
    db.execute = AsyncMock(
        return_value=MagicMock(scalar_one_or_none=MagicMock(return_value=assistant))
    )

    @contextlib.asynccontextmanager
    async def maker() -> AsyncIterator[AsyncMock]:
        yield db

    return maker


class AgentFirstTurnTests(unittest.IsolatedAsyncioTestCase):
    def _conversation(self, title: str = "New Chat") -> SimpleNamespace:
        return SimpleNamespace(
            id=uuid.uuid4(),
            is_running=False,
            title=title,
            first_request=None,
            has_unread=False,
            queue_paused_by_message_id=None,
            last_credential_id=None,
            last_model=None,
        )

    async def _run(
        self, conversation: SimpleNamespace, is_new: bool, **kwargs: Any
    ) -> tuple[AsyncMock, MagicMock, MagicMock]:
        get_or_create = AsyncMock(return_value=(conversation, is_new))
        start_title = MagicMock()
        registry = MagicMock(create_task=AsyncMock(), finish=AsyncMock(), publish=AsyncMock())

        async def run_chat_turn(*_args: Any) -> Any:
            return chats.ChatTurnResult(False, uuid.uuid4())

        with (
            patch.object(
                chats,
                "async_session_maker",
                _sessions(SimpleNamespace(content="Done.", tool_calls=[])),
            ),
            patch.object(chats, "_get_or_create_agent_conversation", get_or_create),
            patch.object(chats, "_run_chat_turn", run_chat_turn),
            patch.object(chats, "_finish_worker_state", AsyncMock()),
            patch.object(chats, "registry", registry),
            patch.object(chats, "_start_intent_title", start_title),
            patch.object(chats, "_saved_workflow_links", AsyncMock(return_value=())),
            patch.object(chats, "_saved_eval_suite_links", AsyncMock(return_value=())),
        ):
            await chats.run_agent_chat_turn(
                user_id=uuid.uuid4(),
                message="READ ONLY: list failed runs for today",
                conversation_id=None if is_new else conversation.id,
                credential_id=uuid.uuid4(),
                model="gpt-4.1",
                public_base_url="https://heym.test",
                **kwargs,
            )
        return get_or_create, start_title, registry.publish

    async def test_the_first_turn_keeps_the_users_words_and_names_the_chat_from_them(
        self,
    ) -> None:
        conversation = self._conversation()
        client = MCPClientChannel(frozenset(), AsyncMock(), client="chatgpt")
        get_or_create, start_title, publish = await self._run(
            conversation, True, client=client, user_request="Which runs failed today?"
        )
        self.assertEqual(get_or_create.await_args.kwargs["client_label"], "chatgpt")
        self.assertEqual(conversation.first_request, "Which runs failed today?")
        self.assertEqual(conversation.title, "Which runs failed today...")
        publish.assert_awaited_once_with(
            str(conversation.id), {"type": "title", "title": "Which runs failed today..."}
        )
        args = start_title.call_args.args
        self.assertEqual(args[4:], ("Which runs failed today?", "Which runs failed today..."))

    async def test_without_the_users_words_the_instruction_names_it_without_its_prefix(
        self,
    ) -> None:
        conversation = self._conversation()
        _, start_title, _ = await self._run(conversation, True)
        self.assertIsNone(conversation.first_request)
        self.assertEqual(conversation.title, "list failed runs for today...")
        self.assertEqual(start_title.call_args.args[4], "READ ONLY: list failed runs for today")

    async def test_a_later_turn_changes_neither_title_nor_first_request(self) -> None:
        conversation = self._conversation(title="Show failed runs")
        _, start_title, publish = await self._run(
            conversation, False, user_request="And yesterday?"
        )
        self.assertEqual(conversation.title, "Show failed runs")
        self.assertIsNone(conversation.first_request)
        start_title.assert_not_called()
        publish.assert_not_awaited()


class DeleteStopsTheTurnTests(unittest.IsolatedAsyncioTestCase):
    async def test_a_running_turn_is_stopped_and_finished_before_the_delete(self) -> None:
        conv_id = str(uuid.uuid4())
        stopped = asyncio.Event()

        async def turn() -> None:
            try:
                await asyncio.sleep(30)
            except asyncio.CancelledError:
                stopped.set()
                raise

        task = asyncio.create_task(turn())
        await asyncio.sleep(0)
        chats._chat_tasks[conv_id] = task
        try:
            await chats._stop_turn_before_delete(conv_id)
        finally:
            chats._chat_tasks.pop(conv_id, None)
        self.assertTrue(stopped.is_set())
        self.assertTrue(task.done())

    async def test_delete_stops_the_turn_before_it_deletes(self) -> None:
        conversation_id = uuid.uuid4()
        order: list[str] = []
        db = AsyncMock()
        db.execute = AsyncMock(return_value=MagicMock(scalars=MagicMock(return_value=[])))
        db.delete = AsyncMock(side_effect=lambda _row: order.append("delete"))
        with (
            patch.object(
                chats, "_get_conversation_or_404", AsyncMock(return_value=SimpleNamespace())
            ),
            patch.object(
                chats,
                "_stop_turn_before_delete",
                AsyncMock(side_effect=lambda _id: order.append("stop")),
            ) as stop,
            patch.object(chats, "delete_chat_workspace", MagicMock()),
        ):
            await chats.delete_conversation(
                conversation_id, current_user=SimpleNamespace(id=uuid.uuid4()), db=db
            )
        stop.assert_awaited_once_with(str(conversation_id))
        self.assertEqual(order, ["stop", "delete"])


class ClearStopsRunningTurnsTests(unittest.IsolatedAsyncioTestCase):
    async def test_clearing_stops_every_running_turn_before_it_deletes(self) -> None:
        first, second = uuid.uuid4(), uuid.uuid4()
        order: list[str] = []
        running = MagicMock()
        running.scalars.return_value.all.return_value = [first, second]

        async def execute(statement: Any) -> Any:
            order.append("delete" if str(statement).startswith("DELETE") else "read")
            return running

        db = AsyncMock()
        db.execute = AsyncMock(side_effect=execute)
        stop = AsyncMock(side_effect=lambda *_ids: order.append("stop"))
        with (
            patch.object(chats, "_stop_turn_before_delete", stop),
            patch.object(chats, "delete_all_chat_workspaces", MagicMock()),
        ):
            await chats.clear_conversations(current_user=SimpleNamespace(id=uuid.uuid4()), db=db)
        stop.assert_awaited_once_with(str(first), str(second))
        self.assertEqual(order, ["read", "stop", "delete"])
