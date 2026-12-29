import asyncio
import json
import unittest
import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

from app.api.ai_assistant import (
    DASHBOARD_CHAT_SYSTEM_PROMPT,
    DASHBOARD_CHAT_TOOLS,
    DashboardChatRequest,
    FileAttachment,
    _append_date_to_user_messages,
    _build_user_message,
    _build_workflow_builder_user_message,
    _build_workflow_editor_user_message,
    _extract_generated_workflow_config,
    _summarize_tool_result,
    create_and_run_generated_workflow_tool,
    dashboard_chat_stream,
    edit_and_run_generated_workflow_tool,
    stream_dashboard_chat,
)
from app.api.chat_work import ChatWorkTools
from app.db.models import CredentialType, WebhookBodyMode, WorkflowAuthType, WorkflowVersion
from app.services.credential_catalog import CatalogCredential, CredentialPromptMode
from app.services.data_table_catalog import CatalogColumn, CatalogDataTable
from app.services.generated_credentials import CredentialChoice
from app.services.generated_data_tables import DataTableChoice
from app.services.llm_trace import LLMTraceContext


def _normalize_chunks(chunks: list[str | bytes]) -> list[str]:
    normalized: list[str] = []
    for chunk in chunks:
        normalized.append(chunk.decode("utf-8") if isinstance(chunk, bytes) else chunk)
    return normalized


_HTTP_CREDENTIALS_SECTION = "\n\n## Credentials for HTTP requests\n\n- `google` (google)\n"

_MINIMAL_BUILDER_CONTENT = """
```json
{
  "name": "Google Lookup",
  "description": "Calls a Google API.",
  "nodes": [
    {
      "id": "input",
      "type": "textInput",
      "position": {"x": 0, "y": 0},
      "data": {"label": "request", "inputFields": [{"key": "text"}]}
    }
  ],
  "edges": []
}
```
"""


def _stub_credential_catalog(test: unittest.TestCase) -> tuple[AsyncMock, AsyncMock]:
    """Stub the credential, data table and knowledge base queries a bare AsyncMock db cannot answer.

    The user can use the catalog's credentials plus the ids a test adds to
    `test.accessible_ids`, like the selected chat credential.
    """
    prompt_patcher = patch(
        "app.api.ai_assistant.build_credentials_prompt", AsyncMock(return_value="")
    )
    catalog = AsyncMock(return_value=[])
    catalog_patcher = patch("app.api.ai_assistant.load_credential_catalog", catalog)
    tables_patcher = patch(
        "app.api.ai_assistant.load_data_table_catalog", AsyncMock(return_value=[])
    )
    knowledge_bases_patcher = patch(
        "app.api.ai_assistant.knowledge_bases_prompt_block", AsyncMock(return_value="")
    )
    test.addCleanup(knowledge_bases_patcher.stop)
    test.knowledge_bases_block = knowledge_bases_patcher.start()  # type: ignore[attr-defined]
    test.accessible_ids = set()  # type: ignore[attr-defined]
    accessible_patcher = patch(
        "app.api.ai_assistant.load_accessible_credential_ids",
        AsyncMock(
            side_effect=lambda _db, _user_id: (
                {str(c.id) for c in catalog.return_value} | test.accessible_ids
            )  # type: ignore[attr-defined]
        ),
    )
    for patcher in (prompt_patcher, catalog_patcher, tables_patcher, accessible_patcher):
        test.addCleanup(patcher.stop)
    tables_patcher.start()
    accessible_patcher.start()
    return prompt_patcher.start(), catalog_patcher.start()


class DashboardChatApiTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.credentials_prompt, self.credential_catalog = _stub_credential_catalog(self)
        work_patcher = patch.object(ChatWorkTools, "load", AsyncMock(return_value=None))
        work_patcher.start()
        self.addCleanup(work_patcher.stop)

    def test_append_date_to_user_messages_only_changes_llm_copy(self) -> None:
        messages = [
            {"role": "assistant", "content": "Earlier answer"},
            {"role": "user", "content": "What happened today?"},
        ]
        now = datetime(2026, 5, 3, 12, 30, tzinfo=timezone.utc)

        result = _append_date_to_user_messages(messages, now)

        self.assertEqual(messages[-1]["content"], "What happened today?")
        self.assertEqual(result[0], messages[0])
        self.assertEqual(
            result[1],
            {
                "role": "user",
                "content": "What happened today?\n\nDate: 2026-05-03T12:30:00+00:00",
            },
        )

    async def test_stream_dashboard_chat_sends_date_with_user_message_to_llm(self) -> None:
        user = MagicMock()
        user.id = uuid.uuid4()
        response = MagicMock()
        response.choices = [MagicMock(message=MagicMock(content="Done", tool_calls=None))]
        fake_client = MagicMock()
        fake_client.chat.completions.create.return_value = response

        with (
            patch("app.api.ai_assistant.record_run_history"),
            patch(
                "app.api.ai_assistant.get_configured_timezone",
                return_value=timezone.utc,
            ),
        ):
            chunks = _normalize_chunks(
                [
                    chunk
                    async for chunk in stream_dashboard_chat(
                        fake_client,
                        "gpt-4o-mini",
                        "system prompt",
                        [{"role": "user", "content": "What is the latest? "}],
                        AsyncMock(),
                        user,
                        "OpenAI",
                        "http://localhost",
                    )
                ]
            )

        # Filter out the new `context` SSE events for this assertion; they carry
        # token-usage metadata orthogonal to what this test verifies.
        non_context_chunks = [c for c in chunks if '"type": "context"' not in c]
        self.assertEqual(
            non_context_chunks,
            [
                'data: {"type": "content", "text": "Done"}\n\n',
                'data: {"type": "done"}\n\n',
            ],
        )
        sent_messages = fake_client.chat.completions.create.call_args.kwargs["messages"]
        sent_kwargs = fake_client.chat.completions.create.call_args.kwargs
        self.assertEqual(sent_kwargs["temperature"], 0.1)
        self.assertEqual(sent_messages[0], {"role": "system", "content": "system prompt"})
        self.assertIn("What is the latest?", sent_messages[1]["content"])
        self.assertRegex(
            sent_messages[1]["content"],
            r"\n\nDate: \d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+00:00$",
        )

    async def test_dashboard_chat_appends_doc_context_rules_and_datetime(self) -> None:
        credential = MagicMock()
        credential.id = uuid.uuid4()
        credential.type = CredentialType.openai
        credential.encrypted_config = "encrypted-config"

        current_user = MagicMock()
        current_user.id = uuid.uuid4()

        http_request = MagicMock()
        http_request.is_disconnected = AsyncMock(return_value=False)

        captured: dict[str, object] = {}

        async def fake_stream_dashboard_chat(
            _client: object,
            _model: str,
            system_prompt: str,
            messages: list[dict],
            _db: object,
            _user: object,
            _provider: str,
            _public_base_url: str,
            _trace_context: object,
            _cancel_event: object,
            _attachment: object = None,
            _selected_credential: object = None,
            **_kwargs: object,
        ):
            captured["system_prompt"] = system_prompt
            captured["messages"] = messages
            captured["trace_context"] = _trace_context
            yield 'data: {"type":"done"}\n\n'

        request = DashboardChatRequest(
            credential_id=credential.id,
            model="gpt-4o-mini",
            message="What does this page explain?",
            conversation_id=uuid.uuid4(),
            conversation_history=[
                {"role": "assistant", "content": "Earlier answer"},
            ],
            chat_surface="documentation",
            user_rules=(
                "The user is currently reading the Heym documentation page: "
                "/docs/nodes/llm-node. Prioritize answers relevant to this page."
            ),
            client_local_datetime="4/10/2026, 10:15:00 AM",
        )

        with (
            patch(
                "app.api.ai_assistant.get_credential_for_user",
                AsyncMock(return_value=credential),
            ),
            patch("app.api.ai_assistant.decrypt_config", return_value={"api_key": "test"}),
            patch(
                "app.api.ai_assistant.get_openai_client",
                return_value=(MagicMock(), "openai"),
            ),
            patch(
                "app.api.ai_assistant.get_workflows_for_user_with_inputs",
                AsyncMock(return_value=[]),
            ),
            patch("app.api.ai_assistant.build_public_base_url", return_value="http://localhost"),
            patch(
                "app.api.ai_assistant.stream_dashboard_chat",
                side_effect=fake_stream_dashboard_chat,
            ),
        ):
            response = await dashboard_chat_stream(
                http_request=http_request,
                request=request,
                current_user=current_user,
                db=AsyncMock(),
            )
            chunks = _normalize_chunks([chunk async for chunk in response.body_iterator])

        self.assertEqual(chunks, ['data: {"type":"done"}\n\n'])
        self.assertTrue(captured["system_prompt"].startswith("You are the Heym Agent"))
        self.assertNotIn("Heym Platform Context", captured["system_prompt"])
        self.assertIn(
            "User preferences / custom instructions (follow these when relevant):",
            captured["system_prompt"],
        )
        self.assertIn("/docs/nodes/llm-node", captured["system_prompt"])
        self.assertIn(
            "Current user local date and time: 4/10/2026, 10:15:00 AM",
            captured["system_prompt"],
        )
        self.assertIn("search the internet, load websites", captured["system_prompt"])
        self.assertIn("Research-before-create behavior", captured["system_prompt"])
        self.assertIn("first try to use available workflows", captured["system_prompt"])
        self.assertIn("Heym-only creation behavior", captured["system_prompt"])
        self.assertIn("Do not recommend alternative platforms", captured["system_prompt"])
        self.assertIn("AI Builder DSL generator", captured["system_prompt"])
        self.assertEqual(captured["trace_context"].node_label, "Documentation Chat")
        self.assertEqual(captured["trace_context"].session_id, str(request.conversation_id))
        self.assertEqual(captured["trace_context"].source, "dashboard_chat")
        self.assertEqual(
            captured["messages"],
            [
                {"role": "assistant", "content": "Earlier answer"},
                {"role": "user", "content": "What does this page explain?"},
            ],
        )

    async def test_dashboard_chat_uses_dashboard_trace_label_by_default(self) -> None:
        credential = MagicMock()
        credential.id = uuid.uuid4()
        credential.type = CredentialType.openai
        credential.encrypted_config = "encrypted-config"

        current_user = MagicMock()
        current_user.id = uuid.uuid4()

        http_request = MagicMock()
        http_request.is_disconnected = AsyncMock(return_value=False)

        captured: dict[str, object] = {}

        async def fake_stream_dashboard_chat(
            _client: object,
            _model: str,
            _system_prompt: str,
            _messages: list[dict],
            _db: object,
            _user: object,
            _provider: str,
            _public_base_url: str,
            _trace_context: object,
            _cancel_event: object,
            _attachment: object = None,
            _selected_credential: object = None,
            **_kwargs: object,
        ):
            captured["trace_context"] = _trace_context
            yield 'data: {"type":"done"}\n\n'

        request = DashboardChatRequest(
            credential_id=credential.id,
            model="gpt-4o-mini",
            message="Hello",
        )

        with (
            patch(
                "app.api.ai_assistant.get_credential_for_user",
                AsyncMock(return_value=credential),
            ),
            patch("app.api.ai_assistant.decrypt_config", return_value={"api_key": "test"}),
            patch(
                "app.api.ai_assistant.get_openai_client",
                return_value=(MagicMock(), "openai"),
            ),
            patch(
                "app.api.ai_assistant.get_workflows_for_user_with_inputs",
                AsyncMock(return_value=[]),
            ),
            patch("app.api.ai_assistant.build_public_base_url", return_value="http://localhost"),
            patch(
                "app.api.ai_assistant.stream_dashboard_chat",
                side_effect=fake_stream_dashboard_chat,
            ),
        ):
            response = await dashboard_chat_stream(
                http_request=http_request,
                request=request,
                current_user=current_user,
                db=AsyncMock(),
            )
            _ = [chunk async for chunk in response.body_iterator]

        self.assertEqual(captured["trace_context"].node_label, "Dashboard Chat")
        self.assertEqual(captured["trace_context"].source, "dashboard_chat")

    async def test_dashboard_chat_records_error_trace_with_label(self) -> None:
        user = MagicMock()
        user.id = uuid.uuid4()
        trace_context = LLMTraceContext(
            user_id=user.id,
            credential_id=uuid.uuid4(),
            workflow_id=None,
            node_label="Dashboard Chat",
            source="dashboard_chat",
        )
        fake_client = MagicMock()
        fake_client.chat.completions.create.side_effect = RuntimeError("model failed")

        with (
            patch("app.api.ai_assistant.record_llm_trace") as record_trace,
            patch("app.api.ai_assistant.record_run_history"),
        ):
            chunks = _normalize_chunks(
                [
                    chunk
                    async for chunk in stream_dashboard_chat(
                        fake_client,
                        "gpt-4o-mini",
                        "system prompt",
                        [{"role": "user", "content": "Hello"}],
                        AsyncMock(),
                        user,
                        "OpenAI",
                        "http://localhost",
                        trace_context,
                    )
                ]
            )

        self.assertEqual(chunks, ['data: {"type": "error", "message": "model failed"}\n\n'])
        record_trace.assert_called_once()
        trace_kwargs = record_trace.call_args.kwargs
        self.assertEqual(trace_kwargs["context"].node_label, "Dashboard Chat")
        self.assertEqual(trace_kwargs["context"].source, "dashboard_chat")
        self.assertEqual(trace_kwargs["error"], "model failed")

    async def test_dashboard_chat_keeps_only_latest_25_history_messages(self) -> None:
        credential = MagicMock()
        credential.id = uuid.uuid4()
        credential.type = CredentialType.openai
        credential.encrypted_config = "encrypted-config"

        current_user = MagicMock()
        current_user.id = uuid.uuid4()

        http_request = MagicMock()
        http_request.is_disconnected = AsyncMock(return_value=False)

        captured: dict[str, object] = {}

        async def fake_stream_dashboard_chat(
            _client: object,
            _model: str,
            _system_prompt: str,
            messages: list[dict],
            _db: object,
            _user: object,
            _provider: str,
            _public_base_url: str,
            _trace_context: object,
            _cancel_event: object,
            _attachment: object = None,
            _selected_credential: object = None,
            **_kwargs: object,
        ):
            captured["messages"] = messages
            yield 'data: {"type":"done"}\n\n'

        history = [
            {"role": "user" if index % 2 == 0 else "assistant", "content": f"msg-{index}"}
            for index in range(30)
        ]
        request = DashboardChatRequest(
            credential_id=credential.id,
            model="gpt-4o-mini",
            message="latest-question",
            conversation_history=history,
        )

        with (
            patch(
                "app.api.ai_assistant.get_credential_for_user",
                AsyncMock(return_value=credential),
            ),
            patch("app.api.ai_assistant.decrypt_config", return_value={"api_key": "test"}),
            patch(
                "app.api.ai_assistant.get_openai_client",
                return_value=(MagicMock(), "openai"),
            ),
            patch(
                "app.api.ai_assistant.get_workflows_for_user_with_inputs",
                AsyncMock(return_value=[]),
            ),
            patch("app.api.ai_assistant.build_public_base_url", return_value="http://localhost"),
            patch(
                "app.api.ai_assistant.stream_dashboard_chat",
                side_effect=fake_stream_dashboard_chat,
            ),
        ):
            response = await dashboard_chat_stream(
                http_request=http_request,
                request=request,
                current_user=current_user,
                db=AsyncMock(),
            )
            _ = [chunk async for chunk in response.body_iterator]

        messages = captured["messages"]
        self.assertEqual(len(messages), 26)
        self.assertEqual(messages[0]["content"], "msg-5")
        self.assertEqual(messages[-1], {"role": "user", "content": "latest-question"})

    async def test_dashboard_chat_forwards_step_events_to_sse_stream(self) -> None:
        credential = MagicMock()
        credential.id = uuid.uuid4()
        credential.type = CredentialType.openai
        credential.encrypted_config = "encrypted-config"

        current_user = MagicMock()
        current_user.id = uuid.uuid4()

        http_request = MagicMock()
        http_request.is_disconnected = AsyncMock(return_value=False)

        async def fake_stream_dashboard_chat(
            _client: object,
            _model: str,
            _system_prompt: str,
            _messages: list[dict],
            _db: object,
            _user: object,
            _provider: str,
            _public_base_url: str,
            _trace_context: object,
            _cancel_event: object,
            _attachment: object = None,
            _selected_credential: object = None,
            **_kwargs: object,
        ):
            yield 'data: {"type":"step","label":"Searching documentation..."}\n\n'
            yield 'data: {"type":"done"}\n\n'

        request = DashboardChatRequest(
            credential_id=credential.id,
            model="gpt-4o-mini",
            message="Explain this page",
        )

        with (
            patch(
                "app.api.ai_assistant.get_credential_for_user",
                AsyncMock(return_value=credential),
            ),
            patch("app.api.ai_assistant.decrypt_config", return_value={"api_key": "test"}),
            patch(
                "app.api.ai_assistant.get_openai_client",
                return_value=(MagicMock(), "openai"),
            ),
            patch(
                "app.api.ai_assistant.get_workflows_for_user_with_inputs",
                AsyncMock(return_value=[]),
            ),
            patch("app.api.ai_assistant.build_public_base_url", return_value="http://localhost"),
            patch(
                "app.api.ai_assistant.stream_dashboard_chat",
                side_effect=fake_stream_dashboard_chat,
            ),
        ):
            response = await dashboard_chat_stream(
                http_request=http_request,
                request=request,
                current_user=current_user,
                db=AsyncMock(),
            )
            chunks = _normalize_chunks([chunk async for chunk in response.body_iterator])

        self.assertEqual(
            chunks,
            [
                'data: {"type":"step","label":"Searching documentation..."}\n\n',
                'data: {"type":"done"}\n\n',
            ],
        )

    async def test_dashboard_chat_emits_ping_while_waiting_for_sse_chunks(self) -> None:
        credential = MagicMock()
        credential.id = uuid.uuid4()
        credential.type = CredentialType.openai
        credential.encrypted_config = "encrypted-config"
        current_user = MagicMock()
        current_user.id = uuid.uuid4()
        http_request = MagicMock()
        http_request.is_disconnected = AsyncMock(return_value=False)
        release_stream = asyncio.Event()

        async def fake_stream_dashboard_chat(
            _client: object,
            _model: str,
            _system_prompt: str,
            _messages: list[dict],
            _db: object,
            _user: object,
            _provider: str,
            _public_base_url: str,
            _trace_context: object,
            _cancel_event: object,
            _attachment: object = None,
            _selected_credential: object = None,
            **_kwargs: object,
        ):
            await release_stream.wait()
            yield 'data: {"type":"done"}\n\n'

        request = DashboardChatRequest(
            credential_id=credential.id,
            model="gpt-4o-mini",
            message="Explain this page",
        )

        with (
            patch(
                "app.api.ai_assistant.get_credential_for_user",
                AsyncMock(return_value=credential),
            ),
            patch("app.api.ai_assistant.decrypt_config", return_value={"api_key": "test"}),
            patch("app.api.ai_assistant.get_openai_client", return_value=(MagicMock(), "openai")),
            patch(
                "app.api.ai_assistant.get_workflows_for_user_with_inputs",
                AsyncMock(return_value=[]),
            ),
            patch("app.api.ai_assistant.build_public_base_url", return_value="http://localhost"),
            patch(
                "app.api.ai_assistant.stream_dashboard_chat", side_effect=fake_stream_dashboard_chat
            ),
            patch("app.api.ai_assistant.DASHBOARD_CHAT_SSE_KEEPALIVE_SECONDS", 0.001),
        ):
            response = await dashboard_chat_stream(
                http_request=http_request,
                request=request,
                current_user=current_user,
                db=AsyncMock(),
            )
            stream = response.body_iterator
            self.assertEqual(await stream.__anext__(), ": ping\n\n")
            release_stream.set()

            while True:
                chunk = await stream.__anext__()
                if chunk == 'data: {"type":"done"}\n\n':
                    break
                self.assertEqual(chunk, ": ping\n\n")

            with self.assertRaises(StopAsyncIteration):
                await stream.__anext__()

    async def test_dashboard_chat_appends_credentials_section(self) -> None:
        self.credentials_prompt.return_value = _HTTP_CREDENTIALS_SECTION
        credential = MagicMock()
        credential.id = uuid.uuid4()
        credential.type = CredentialType.openai
        credential.encrypted_config = "encrypted-config"
        current_user = MagicMock()
        current_user.id = uuid.uuid4()
        http_request = MagicMock()
        http_request.is_disconnected = AsyncMock(return_value=False)
        db = AsyncMock()
        captured: dict[str, str] = {}

        async def fake_stream_dashboard_chat(
            _client: object, _model: str, system_prompt: str, *_args: object, **_kwargs: object
        ):
            captured["system_prompt"] = system_prompt
            yield 'data: {"type":"done"}\n\n'

        with (
            patch(
                "app.api.ai_assistant.get_credential_for_user",
                AsyncMock(return_value=credential),
            ),
            patch("app.api.ai_assistant.decrypt_config", return_value={"api_key": "test"}),
            patch(
                "app.api.ai_assistant.get_openai_client",
                return_value=(MagicMock(), "openai"),
            ),
            patch(
                "app.api.ai_assistant.get_workflows_for_user_with_inputs",
                AsyncMock(return_value=[]),
            ),
            patch("app.api.ai_assistant.build_public_base_url", return_value="http://localhost"),
            patch(
                "app.api.ai_assistant.stream_dashboard_chat",
                side_effect=fake_stream_dashboard_chat,
            ),
        ):
            response = await dashboard_chat_stream(
                http_request=http_request,
                request=DashboardChatRequest(
                    credential_id=credential.id,
                    model="gpt-4o-mini",
                    message="Build a workflow that calls the Google Maps API",
                ),
                current_user=current_user,
                db=db,
            )
            _ = [chunk async for chunk in response.body_iterator]

        self.assertIn(_HTTP_CREDENTIALS_SECTION, captured["system_prompt"])
        self.credentials_prompt.assert_awaited_once_with(
            db, current_user.id, CredentialPromptMode.ASK_AND_CREATE
        )

    async def test_dashboard_chat_lists_knowledge_bases_after_the_workflows(self) -> None:
        block = "\n\nKnowledge bases (search these first):\n- Policies (id 1): Refund policy"
        self.knowledge_bases_block.return_value = block
        self.credentials_prompt.return_value = _HTTP_CREDENTIALS_SECTION
        credential = MagicMock()
        credential.id = uuid.uuid4()
        credential.type = CredentialType.openai
        current_user = MagicMock()
        current_user.id = uuid.uuid4()
        http_request = MagicMock()
        http_request.is_disconnected = AsyncMock(return_value=False)
        db = AsyncMock()
        captured: dict[str, str] = {}

        async def fake_stream_dashboard_chat(
            _client: object, _model: str, system_prompt: str, *_args: object, **_kwargs: object
        ):
            captured["system_prompt"] = system_prompt
            yield 'data: {"type":"done"}\n\n'

        workflows = [{"id": str(uuid.uuid4()), "name": "Weather", "description": "", "inputs": []}]
        with (
            patch(
                "app.api.ai_assistant.get_credential_for_user",
                AsyncMock(return_value=credential),
            ),
            patch("app.api.ai_assistant.decrypt_config", return_value={"api_key": "test"}),
            patch(
                "app.api.ai_assistant.get_openai_client",
                return_value=(MagicMock(), "openai"),
            ),
            patch(
                "app.api.ai_assistant.get_workflows_for_user_with_inputs",
                AsyncMock(return_value=workflows),
            ),
            patch("app.api.ai_assistant.build_public_base_url", return_value="http://localhost"),
            patch(
                "app.api.ai_assistant.stream_dashboard_chat",
                side_effect=fake_stream_dashboard_chat,
            ),
        ):
            response = await dashboard_chat_stream(
                http_request=http_request,
                request=DashboardChatRequest(
                    credential_id=credential.id,
                    model="gpt-4o-mini",
                    message="What is our refund policy?",
                ),
                current_user=current_user,
                db=db,
            )
            _ = [chunk async for chunk in response.body_iterator]

        prompt = captured["system_prompt"]
        self.knowledge_bases_block.assert_awaited_once_with(db, current_user.id)
        self.assertLess(prompt.index("Available workflows"), prompt.index(block))
        self.assertLess(prompt.index(block), prompt.index(_HTTP_CREDENTIALS_SECTION))


class DashboardChatWorkflowBuilderTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        patcher = patch(
            "app.api.ai_assistant.user_can_write_workflow", AsyncMock(return_value=True)
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self.credentials_prompt, self.credential_catalog = _stub_credential_catalog(self)

    def test_extract_generated_workflow_config_from_json_block(self) -> None:
        content = """
Here is the workflow:
```json
{
  "name": "Daily Digest",
  "description": "Summarizes updates every morning.",
  "nodes": [{"id": "input", "type": "textInput", "data": {"label": "request"}}],
  "edges": [],
}
```
"""
        config = _extract_generated_workflow_config(content, "Create a daily digest")

        self.assertEqual(config["name"], "Daily Digest")
        self.assertEqual(config["description"], "Summarizes updates every morning.")
        self.assertEqual(config["nodes"][0]["id"], "input")
        self.assertEqual(config["edges"], [])

    def test_extract_generated_workflow_config_from_prose_around_bare_json(self) -> None:
        content = (
            "I will read the vendors table and group spend by category {roughly}.\n"
            '{"name": "Spend by category", "nodes": [{"id": "c", "type": "chartOutput", '
            '"data": {"chartType": "bar"}}], "edges": []}\n'
            "The chart then shows each category's total."
        )

        config = _extract_generated_workflow_config(content, "Spend by category")

        self.assertEqual(config["name"], "Spend by category")
        self.assertEqual(config["nodes"][0]["type"], "chartOutput")

    def test_extract_generated_workflow_config_refuses_prose_only(self) -> None:
        with self.assertRaises(ValueError):
            _extract_generated_workflow_config("I would use a {dataTable} node.", "x")

    async def test_create_generated_workflow_saves_without_running(self) -> None:
        user = MagicMock()
        user.id = uuid.uuid4()
        user.user_rules = None

        credential = MagicMock()
        credential.id = uuid.uuid4()
        credential.owner_id = user.id
        credential.type = CredentialType.openai
        self.accessible_ids.add(str(credential.id))

        builder_content = """
```json
{
  "name": "Echo Assistant",
  "description": "Echoes the incoming text through an LLM.",
  "nodes": [
    {
      "id": "input",
      "type": "textInput",
      "position": {"x": 0, "y": 0},
      "data": {"label": "request", "inputFields": [{"key": "text"}]}
    },
    {
      "id": "llm",
      "type": "llm",
      "position": {"x": 260, "y": 0},
      "data": {
        "label": "reply",
        "credentialId": "YOUR_CREDENTIAL_ID",
        "model": "",
        "userMessage": "$request.text"
      }
    }
  ],
  "edges": [{"id": "e1", "source": "input", "target": "llm"}]
}
```
"""
        response = MagicMock()
        response.choices = [MagicMock(message=MagicMock(content=builder_content))]
        client = MagicMock()
        client.chat.completions.create.return_value = response

        db = MagicMock()
        credential_result = MagicMock()
        credential_result.scalars.return_value.all.return_value = [credential.id]
        db.execute = AsyncMock(return_value=credential_result)
        db.flush = AsyncMock()

        with (
            patch(
                "app.api.ai_assistant.template_service.list_node_templates",
                AsyncMock(return_value=[]),
            ),
            patch(
                "app.api.ai_assistant.run_execute_workflow_tool",
                AsyncMock(),
            ) as run_tool,
        ):
            raw_result = await create_and_run_generated_workflow_tool(
                db=db,
                user=user,
                client=client,
                model="gpt-4o-mini",
                selected_credential=credential,
                selected_model="gpt-4o-mini",
                goal="Create an echo workflow",
                inputs={"text": "hello"},
                available_workflows=[],
                public_base_url="http://localhost",
            )

        saved_workflow = db.add.call_args.args[0]
        self.assertEqual(saved_workflow.name, "Echo Assistant")
        self.assertEqual(saved_workflow.nodes[1]["data"]["credentialId"], str(credential.id))
        self.assertEqual(saved_workflow.nodes[1]["data"]["model"], "gpt-4o-mini")
        run_tool.assert_not_awaited()
        payload = json.loads(raw_result)
        self.assertEqual(payload["status"], "created")
        self.assertNotIn("execution", payload)
        self.assertEqual(payload["workflow_preview"]["name"], "Echo Assistant")
        self.assertEqual(payload["workflow_name"], "Echo Assistant")
        self.assertEqual(payload["workflow_url"], f"/workflows/{saved_workflow.id}")
        self.assertIn('Open "Echo Assistant" in a new tab', payload["workflow_link_markdown"])
        self.assertEqual(payload["workflow_preview"]["id"], str(saved_workflow.id))
        self.assertEqual(payload["workflow_preview"]["nodes"][1]["id"], "llm")
        builder_kwargs = client.chat.completions.create.call_args.kwargs
        self.assertEqual(builder_kwargs["temperature"], 0.0)

    async def test_edit_generated_workflow_updates_same_workflow_without_running(self) -> None:
        user = MagicMock()
        user.id = uuid.uuid4()
        user.user_rules = None

        credential = MagicMock()
        credential.id = uuid.uuid4()
        credential.owner_id = user.id
        credential.type = CredentialType.openai

        workflow = MagicMock()
        workflow.id = uuid.uuid4()
        workflow.name = "Echo Assistant"
        workflow.description = "Old description"
        workflow.nodes = [
            {
                "id": "input",
                "type": "textInput",
                "position": {"x": 0, "y": 0},
                "data": {"label": "request", "inputFields": [{"key": "text"}]},
            }
        ]
        workflow.edges = []
        workflow.auth_type = WorkflowAuthType.anonymous
        workflow.auth_header_key = None
        workflow.auth_header_value = None
        workflow.webhook_body_mode = WebhookBodyMode.generic
        workflow.cache_ttl_seconds = None
        workflow.rate_limit_requests = None
        workflow.rate_limit_window_seconds = None

        builder_content = """
```json
{
  "name": "Echo Assistant With Output",
  "description": "Echoes text and formats it.",
  "nodes": [
    {
      "id": "input",
      "type": "textInput",
      "position": {"x": 0, "y": 0},
      "data": {"label": "request", "inputFields": [{"key": "text"}]}
    },
    {
      "id": "output",
      "type": "output",
      "position": {"x": 260, "y": 0},
      "data": {"label": "done", "message": "$request.text"}
    }
  ],
  "edges": [{"id": "e1", "source": "input", "target": "output"}]
}
```
"""
        response = MagicMock()
        response.choices = [MagicMock(message=MagicMock(content=builder_content))]
        client = MagicMock()
        client.chat.completions.create.return_value = response

        db = MagicMock()
        max_version_result = MagicMock()
        max_version_result.scalar.return_value = 3
        db.execute = AsyncMock(side_effect=[max_version_result])
        db.flush = AsyncMock()

        with (
            patch("app.api.ai_assistant.get_workflow_for_user", AsyncMock(return_value=workflow)),
            patch(
                "app.api.ai_assistant.template_service.list_node_templates",
                AsyncMock(return_value=[]),
            ),
            patch(
                "app.api.ai_assistant.run_execute_workflow_tool",
                AsyncMock(),
            ) as run_tool,
        ):
            raw_result = await edit_and_run_generated_workflow_tool(
                db=db,
                user=user,
                client=client,
                model="gpt-4o-mini",
                selected_credential=credential,
                selected_model="gpt-4o-mini",
                workflow_id=str(workflow.id),
                instructions="Add an output node",
                inputs={"text": "hello"},
                available_workflows=[],
                public_base_url="http://localhost",
            )

        self.assertEqual(workflow.name, "Echo Assistant With Output")
        self.assertEqual(workflow.description, "Echoes text and formats it.")
        self.assertEqual(workflow.nodes[1]["id"], "output")
        self.assertEqual(workflow.edges[0]["target"], "output")
        saved_version = db.add.call_args.args[0]
        self.assertIsInstance(saved_version, WorkflowVersion)
        self.assertEqual(saved_version.workflow_id, workflow.id)
        self.assertEqual(saved_version.version_number, 4)
        self.assertEqual(
            saved_version.nodes,
            [
                {
                    "id": "input",
                    "type": "textInput",
                    "position": {"x": 0, "y": 0},
                    "data": {"label": "request", "inputFields": [{"key": "text"}]},
                }
            ],
        )
        self.assertEqual(saved_version.edges, [])
        run_tool.assert_not_awaited()

        result = json.loads(raw_result)
        self.assertEqual(result["status"], "edited")
        self.assertNotIn("execution", result)
        self.assertEqual(result["workflow_id"], str(workflow.id))
        self.assertEqual(result["workflow_preview"]["nodes"][1]["id"], "output")
        builder_kwargs = client.chat.completions.create.call_args.kwargs
        self.assertEqual(builder_kwargs["temperature"], 0.0)

    async def _edit_with_reply(self, workflow: MagicMock, reply: str) -> dict:
        response = MagicMock()
        response.choices = [MagicMock(message=MagicMock(content=reply))]
        client = MagicMock()
        client.chat.completions.create.return_value = response
        db = MagicMock()
        db.execute = AsyncMock(return_value=MagicMock(scalar=MagicMock(return_value=3)))
        db.flush = AsyncMock()
        with (
            patch("app.api.ai_assistant.get_workflow_for_user", AsyncMock(return_value=workflow)),
            patch(
                "app.api.ai_assistant.template_service.list_node_templates",
                AsyncMock(return_value=[]),
            ),
        ):
            raw = await edit_and_run_generated_workflow_tool(
                db=db,
                user=MagicMock(id=workflow.owner_id, user_rules=None),
                client=client,
                model="gpt-4o-mini",
                selected_credential=MagicMock(id=uuid.uuid4(), owner_id=workflow.owner_id),
                selected_model="gpt-4o-mini",
                workflow_id=str(workflow.id),
                instructions="Shorter",
                inputs={},
                available_workflows=[],
                public_base_url="http://localhost",
            )
        return json.loads(raw)

    def _two_node_workflow(self) -> MagicMock:
        workflow = MagicMock()
        workflow.id, workflow.owner_id = uuid.uuid4(), uuid.uuid4()
        workflow.name, workflow.description = "Echo", "Echoes text."
        workflow.nodes = [
            {
                "id": "input",
                "type": "textInput",
                "position": {"x": 0, "y": 0},
                "data": {"label": "request", "inputFields": [{"key": "text"}]},
            },
            {
                "id": "output",
                "type": "output",
                "position": {"x": 260, "y": 0},
                "data": {"label": "done", "message": "$request.text and more"},
            },
        ]
        workflow.edges = [{"id": "e1", "source": "input", "target": "output"}]
        return workflow

    async def test_edit_applies_every_change_block_of_the_builders_reply(self) -> None:
        workflow = self._two_node_workflow()
        blocks = [
            {
                "op": "replace_text",
                "id": "output",
                "field": "message",
                "old_text": " and more",
                "new_text": "",
            },
            {"op": "update_workflow", "name": "Short echo"},
        ]
        reply = "\n".join(f"```json\n{json.dumps({'changes': [b]})}\n```" for b in blocks)

        result = await self._edit_with_reply(workflow, reply)

        self.assertEqual(result["status"], "edited")
        self.assertEqual(workflow.nodes[1]["data"]["message"], "$request.text")
        self.assertEqual(workflow.name, "Short echo")
        self.assertEqual(workflow.edges[0]["id"], "e1")

    async def test_an_edit_whose_change_does_not_fit_leaves_the_workflow_alone(self) -> None:
        workflow = self._two_node_workflow()
        reply = json.dumps({"changes": [{"op": "remove_node", "id": "ghost"}]})

        result = await self._edit_with_reply(workflow, reply)

        self.assertEqual(result["status"], "error")
        self.assertIn("there is no node", result["error"])
        self.assertEqual(workflow.name, "Echo")
        self.assertEqual(len(workflow.nodes), 2)

    async def test_create_generated_workflow_builder_gets_the_catalog_without_asking(
        self,
    ) -> None:
        self.credential_catalog.return_value = [
            CatalogCredential(uuid.uuid4(), "google", CredentialType.google)
        ]
        user = MagicMock()
        user.id = uuid.uuid4()
        user.user_rules = None
        credential = MagicMock()
        credential.id = uuid.uuid4()
        credential.owner_id = user.id
        credential.type = CredentialType.openai
        response = MagicMock()
        response.choices = [MagicMock(message=MagicMock(content=_MINIMAL_BUILDER_CONTENT))]
        client = MagicMock()
        client.chat.completions.create.return_value = response
        db = MagicMock()
        db.execute = AsyncMock()
        db.flush = AsyncMock()

        with (
            patch(
                "app.api.ai_assistant.template_service.list_node_templates",
                AsyncMock(return_value=[]),
            ),
            patch("app.api.ai_assistant.run_execute_workflow_tool", AsyncMock()),
        ):
            await create_and_run_generated_workflow_tool(
                db=db,
                user=user,
                client=client,
                model="gpt-4o-mini",
                selected_credential=credential,
                selected_model="gpt-4o-mini",
                goal="Call the Google Maps API with credential google",
                inputs={},
                available_workflows=[],
                public_base_url="http://localhost",
            )

        system_prompt = client.chat.completions.create.call_args.kwargs["messages"][0]["content"]
        self.assertIn("`$credentials.google`", system_prompt)
        self.assertIn("You cannot ask questions in this step", system_prompt)
        self.credential_catalog.assert_awaited_once_with(db, user.id)

    async def test_edit_generated_workflow_builder_gets_the_catalog_without_asking(
        self,
    ) -> None:
        self.credential_catalog.return_value = [
            CatalogCredential(uuid.uuid4(), "google", CredentialType.google)
        ]
        user = MagicMock()
        user.id = uuid.uuid4()
        user.user_rules = None
        credential = MagicMock()
        credential.id = uuid.uuid4()
        credential.owner_id = user.id
        credential.type = CredentialType.openai
        workflow = MagicMock()
        workflow.id = uuid.uuid4()
        workflow.name = "Google Lookup"
        workflow.description = "Calls a Google API."
        workflow.nodes = []
        workflow.edges = []
        workflow.auth_type = WorkflowAuthType.anonymous
        workflow.auth_header_key = None
        workflow.auth_header_value = None
        workflow.webhook_body_mode = WebhookBodyMode.generic
        workflow.cache_ttl_seconds = None
        workflow.rate_limit_requests = None
        workflow.rate_limit_window_seconds = None
        response = MagicMock()
        response.choices = [MagicMock(message=MagicMock(content=_MINIMAL_BUILDER_CONTENT))]
        client = MagicMock()
        client.chat.completions.create.return_value = response
        db = MagicMock()
        max_version_result = MagicMock()
        max_version_result.scalar.return_value = 1
        db.execute = AsyncMock(side_effect=[max_version_result])
        db.flush = AsyncMock()

        with (
            patch("app.api.ai_assistant.get_workflow_for_user", AsyncMock(return_value=workflow)),
            patch(
                "app.api.ai_assistant.template_service.list_node_templates",
                AsyncMock(return_value=[]),
            ),
            patch("app.api.ai_assistant.run_execute_workflow_tool", AsyncMock()),
        ):
            await edit_and_run_generated_workflow_tool(
                db=db,
                user=user,
                client=client,
                model="gpt-4o-mini",
                selected_credential=credential,
                selected_model="gpt-4o-mini",
                workflow_id=str(workflow.id),
                instructions="Authenticate the Google call with credential google",
                inputs={},
                available_workflows=[],
                public_base_url="http://localhost",
            )

        system_prompt = client.chat.completions.create.call_args.kwargs["messages"][0]["content"]
        self.assertIn("`$credentials.google`", system_prompt)
        self.assertIn("You cannot ask questions in this step", system_prompt)
        self.credential_catalog.assert_awaited_once_with(db, user.id)

    def test_workflow_builder_prompt_requires_discovery_for_current_web_sources(self) -> None:
        prompt = _build_workflow_builder_user_message(
            "Notify Slack when n8n, Needle, or Activepieces releases new features",
            {},
            None,
        )

        self.assertIn("do not hardcode guessed source URLs", prompt)
        self.assertIn("find official release or changelog sources", prompt)

    def test_workflow_editor_prompt_allows_renaming_updated_workflow(self) -> None:
        workflow = MagicMock()
        workflow.id = uuid.uuid4()
        workflow.name = "Old Workflow"
        workflow.description = "Old description"
        workflow.nodes = [
            {
                "id": "input",
                "type": "textInput",
                "position": {"x": 0, "y": 0},
                "data": {"label": "old input"},
            }
        ]
        workflow.edges = []

        prompt = _build_workflow_editor_user_message(
            workflow,
            "Make this workflow fetch Google results instead",
            {},
            None,
        )

        self.assertIn("Update the workflow name, description, and node labels", prompt)
        self.assertIn("Preserve node ids", prompt)
        self.assertNotIn("Preserve node ids, labels", prompt)


class BuildUserMessageTests(unittest.TestCase):
    def test_no_attachment_returns_string_content(self) -> None:
        result = _build_user_message("Hello")
        self.assertEqual(result, {"role": "user", "content": "Hello"})

    def test_text_attachment_embeds_in_content(self) -> None:
        attachment = FileAttachment(name="notes.txt", kind="text", content="line1\nline2")
        result = _build_user_message("Summarize this", [attachment])
        self.assertEqual(result["role"], "user")
        self.assertIsInstance(result["content"], str)
        self.assertIn("Summarize this", result["content"])
        self.assertIn("[ATTACHED FILE: notes.txt]", result["content"])
        self.assertIn("line1\nline2", result["content"])

    def test_pdf_attachment_embeds_in_content(self) -> None:
        attachment = FileAttachment(name="report.pdf", kind="pdf", content="Extracted text")
        result = _build_user_message("Analyze this", [attachment])
        self.assertIsInstance(result["content"], str)
        self.assertIn("[ATTACHED FILE: report.pdf]", result["content"])
        self.assertIn("Extracted text", result["content"])

    def test_image_attachment_embeds_metadata_only(self) -> None:
        attachment = FileAttachment(
            name="photo.png", kind="image", content="data:image/png;base64,abc123"
        )
        result = _build_user_message("Describe this", [attachment])
        self.assertEqual(result["role"], "user")
        self.assertIsInstance(result["content"], str)
        self.assertIn("Describe this", result["content"])
        self.assertIn("[ATTACHED IMAGE: photo.png]", result["content"])
        # base64 data must NOT appear in the LLM context to avoid context overflow
        self.assertNotIn("data:image/png;base64,abc123", result["content"])


class DashboardChatAttachmentIntegrationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.credentials_prompt, self.credential_catalog = _stub_credential_catalog(self)
        work_patcher = patch.object(ChatWorkTools, "load", AsyncMock(return_value=None))
        work_patcher.start()
        self.addCleanup(work_patcher.stop)

    async def test_dashboard_chat_injects_routing_instructions_when_attachment_present(
        self,
    ) -> None:
        credential = MagicMock()
        credential.id = uuid.uuid4()
        credential.type = CredentialType.openai
        credential.encrypted_config = "encrypted-config"

        current_user = MagicMock()
        current_user.id = uuid.uuid4()

        http_request = MagicMock()
        http_request.is_disconnected = AsyncMock(return_value=False)

        captured: dict[str, object] = {}

        async def fake_stream(
            _client: object,
            _model: str,
            system_prompt: str,
            messages: list[dict],
            _db: object,
            _user: object,
            _provider: str,
            _public_base_url: str,
            _trace_context: object,
            _cancel_event: object,
            _attachment: object = None,
            _selected_credential: object = None,
            **_kwargs: object,
        ):
            captured["system_prompt"] = system_prompt
            captured["messages"] = messages
            yield 'data: {"type":"done"}\n\n'

        request = DashboardChatRequest(
            credential_id=credential.id,
            model="gpt-4o-mini",
            message="Analyze this",
            attachment=FileAttachment(name="data.csv", kind="text", content="a,b\n1,2"),
        )

        db = AsyncMock()

        with (
            patch("app.api.ai_assistant.get_credential_for_user", return_value=credential),
            patch("app.api.ai_assistant.decrypt_config", return_value={}),
            patch("app.api.ai_assistant.get_openai_client", return_value=(MagicMock(), "openai")),
            patch(
                "app.api.ai_assistant.get_workflows_for_user_with_inputs",
                new_callable=AsyncMock,
                return_value=[],
            ),
            patch("app.api.ai_assistant.build_public_base_url", return_value="http://localhost"),
            patch("app.api.ai_assistant.stream_dashboard_chat", side_effect=fake_stream),
        ):
            response = await dashboard_chat_stream(
                http_request=http_request,
                request=request,
                current_user=current_user,
                db=db,
            )
            _chunks = [chunk async for chunk in response.body_iterator]

        self.assertIn("route its content", captured["system_prompt"])
        last_msg = captured["messages"][-1]
        self.assertIsInstance(last_msg["content"], str)
        self.assertIn("[ATTACHED FILE: data.csv]", last_msg["content"])
        self.assertIn("a,b\n1,2", last_msg["content"])


class DashboardChatBreakdownTests(unittest.IsolatedAsyncioTestCase):
    def test_context_breakdown_keys_and_values(self) -> None:
        from app.api.ai_assistant import _context_breakdown
        from app.services.context_compressor import _estimate_tokens

        history = [{"role": "user", "content": "hello"}]
        breakdown = _context_breakdown(
            base_system_prompt="sys",
            workflows_block="wf",
            user_rules="rules",
            history=history,
            attachment_content=None,
        )

        self.assertIn("system", breakdown)
        self.assertNotIn("agents_md", breakdown)
        self.assertIn("workflows", breakdown)
        self.assertIn("user_rules", breakdown)
        self.assertIn("history", breakdown)
        self.assertIn("attachment", breakdown)
        self.assertEqual(breakdown["attachment"], 0)
        self.assertEqual(breakdown["history"], _estimate_tokens(history))

    def test_context_breakdown_empty_inputs_return_zero(self) -> None:
        from app.api.ai_assistant import _context_breakdown

        breakdown = _context_breakdown(
            base_system_prompt="",
            workflows_block="",
            user_rules="",
            history=[],
            attachment_content=None,
        )
        self.assertEqual(breakdown["system"], 0)
        self.assertEqual(breakdown["workflows"], 0)
        self.assertEqual(breakdown["user_rules"], 0)
        self.assertEqual(breakdown["history"], 0)
        self.assertEqual(breakdown["attachment"], 0)


class DashboardChatToolEventsTests(unittest.IsolatedAsyncioTestCase):
    async def test_stream_emits_tool_start_and_tool_end(self) -> None:
        user = MagicMock()
        user.id = uuid.uuid4()

        tool_call_msg = MagicMock()
        tool_call_msg.content = None
        tc = MagicMock()
        tc.id = "tc_abc"
        tc.function.name = "list_workflows"
        tc.function.arguments = "{}"
        tool_call_msg.tool_calls = [tc]

        final_msg = MagicMock()
        final_msg.content = "Here are your workflows."
        final_msg.tool_calls = None

        response_with_tools = MagicMock()
        response_with_tools.choices = [MagicMock(message=tool_call_msg)]
        response_with_tools.usage = MagicMock(
            prompt_tokens=10, completion_tokens=5, total_tokens=15
        )

        response_final = MagicMock()
        response_final.choices = [MagicMock(message=final_msg)]
        response_final.usage = MagicMock(prompt_tokens=20, completion_tokens=8, total_tokens=28)

        fake_client = MagicMock()
        fake_client.chat.completions.create.side_effect = [response_with_tools, response_final]

        db_mock = AsyncMock()
        with (
            patch("app.api.ai_assistant.record_run_history"),
            patch(
                "app.api.ai_assistant.get_workflows_for_user_with_inputs",
                new=AsyncMock(return_value=[]),
            ),
        ):
            chunks = _normalize_chunks(
                [
                    chunk
                    async for chunk in stream_dashboard_chat(
                        fake_client,
                        "gpt-4o-mini",
                        "system",
                        [{"role": "user", "content": "list workflows"}],
                        db_mock,
                        user,
                        "OpenAI",
                        "http://localhost",
                    )
                ]
            )

        joined = "".join(chunks)
        self.assertIn('"type": "tool_start"', joined)
        self.assertIn('"id": "tc_abc"', joined)
        self.assertIn('"type": "tool_end"', joined)
        self.assertNotIn('"type": "step"', joined)


class DashboardChatContextEventTests(unittest.IsolatedAsyncioTestCase):
    async def test_stream_emits_context_event_with_prompt_tokens(self) -> None:
        user = MagicMock()
        user.id = uuid.uuid4()
        final_msg = MagicMock()
        final_msg.content = "ok"
        final_msg.tool_calls = None
        response = MagicMock()
        response.choices = [MagicMock(message=final_msg)]
        response.usage = MagicMock(prompt_tokens=42, completion_tokens=3, total_tokens=45)
        fake_client = MagicMock()
        fake_client.chat.completions.create.return_value = response

        with patch("app.api.ai_assistant.record_run_history"):
            chunks = _normalize_chunks(
                [
                    chunk
                    async for chunk in stream_dashboard_chat(
                        fake_client,
                        "gpt-4o-mini",
                        "system",
                        [{"role": "user", "content": "hi"}],
                        AsyncMock(),
                        user,
                        "OpenAI",
                        "http://localhost",
                    )
                ]
            )

        joined = "".join(chunks)
        self.assertIn('"type": "context"', joined)
        self.assertIn('"used": 42', joined)
        self.assertIn('"limit": 128000', joined)


class DashboardChatCompressionTests(unittest.IsolatedAsyncioTestCase):
    async def test_stream_emits_compressed_when_compression_runs(self) -> None:
        user = MagicMock()
        user.id = uuid.uuid4()
        final_msg = MagicMock()
        final_msg.content = "ok"
        final_msg.tool_calls = None
        response = MagicMock()
        response.choices = [MagicMock(message=final_msg)]
        response.usage = MagicMock(prompt_tokens=10, completion_tokens=3, total_tokens=13)
        fake_client = MagicMock()
        fake_client.chat.completions.create.return_value = response

        fake_compressed = [
            {"role": "user", "content": "u"},
            {"role": "assistant", "content": "summary"},
        ]
        fake_info = {
            "messages_compressed": 18,
            "messages_before_count": 22,
            "messages_after_count": 4,
            "tokens_before": 98_000,
            "tokens_after": 12_000,
            "elapsed_ms": 412.0,
        }
        with (
            patch("app.api.ai_assistant.record_run_history"),
            patch(
                "app.services.context_compressor.maybe_compress_messages",
                new=AsyncMock(return_value=(fake_compressed, fake_info)),
            ),
        ):
            chunks = _normalize_chunks(
                [
                    chunk
                    async for chunk in stream_dashboard_chat(
                        fake_client,
                        "gpt-4o-mini",
                        "system",
                        [{"role": "user", "content": "hi"}],
                        AsyncMock(),
                        user,
                        "OpenAI",
                        "http://localhost",
                    )
                ]
            )

        joined = "".join(chunks)
        self.assertIn('"type": "compressed"', joined)
        self.assertIn('"messages_compressed": 18', joined)
        self.assertIn('"tokens_before": 98000', joined)

    async def test_stream_retries_context_overflow_with_hard_compression(self) -> None:
        user = MagicMock()
        user.id = uuid.uuid4()
        final_msg = MagicMock()
        final_msg.content = "ok"
        final_msg.tool_calls = None
        response = MagicMock()
        response.choices = [MagicMock(message=final_msg)]
        response.usage = MagicMock(prompt_tokens=12, completion_tokens=3, total_tokens=15)
        fake_client = MagicMock()
        fake_client.chat.completions.create.side_effect = [
            Exception("maximum context length exceeded"),
            response,
        ]
        hard_compressed = [
            {"role": "system", "content": "system"},
            {"role": "user", "content": "[Context hard-compressed]\nsummary"},
        ]
        hard_info = {
            "messages_compressed": 1,
            "messages_before_count": 2,
            "messages_after_count": 2,
            "tokens_before": 18_000,
            "tokens_after": 1_200,
            "elapsed_ms": 55.0,
            "mode": "hard",
        }

        with (
            patch("app.api.ai_assistant.record_run_history"),
            patch(
                "app.services.context_compressor.maybe_compress_messages",
                new=AsyncMock(return_value=([], None)),
            ),
            patch(
                "app.services.context_compressor.hard_compress_messages",
                new=AsyncMock(return_value=(hard_compressed, hard_info)),
            ) as hard_compress,
        ):
            chunks = _normalize_chunks(
                [
                    chunk
                    async for chunk in stream_dashboard_chat(
                        fake_client,
                        "gpt-4o-mini",
                        "system",
                        [{"role": "user", "content": "large input"}],
                        AsyncMock(),
                        user,
                        "OpenAI",
                        "http://localhost",
                    )
                ]
            )

        joined = "".join(chunks)
        self.assertIn('"type": "compressed"', joined)
        self.assertIn('"tokens_after": 1200', joined)
        self.assertIn('"type": "content"', joined)
        hard_compress.assert_awaited_once()
        retry_messages = fake_client.chat.completions.create.call_args_list[1].kwargs["messages"]
        self.assertEqual(retry_messages[-1]["content"], "[Context hard-compressed]\nsummary")


class ContextSummaryEndpointTests(unittest.IsolatedAsyncioTestCase):
    async def test_get_context_summary_returns_breakdown(self) -> None:
        from app.api.chats import SystemPromptParts, get_context_summary
        from app.models.chat_schemas import ContextSummaryResponse

        conv_id = uuid.uuid4()
        user = MagicMock()
        user.id = uuid.uuid4()
        user.user_rules = ""

        conversation = MagicMock()
        conversation.id = conv_id
        conversation.user_id = user.id

        mock_db = AsyncMock()
        scalar_result = MagicMock()
        scalar_result.scalar_one_or_none = MagicMock(return_value=conversation)
        scalars_result = MagicMock()
        scalars_result.scalars.return_value.all.return_value = []
        mock_db.execute = AsyncMock(side_effect=[scalar_result, scalars_result])

        fake_credential = MagicMock()
        fake_credential.encrypted_config = "{}"
        fake_credential.type = "openai"

        fake_parts = SystemPromptParts(
            full_system_prompt="sys",
            base_system_prompt="sys",
            workflows_block="",
            user_rules="",
        )

        with (
            patch(
                "app.api.chats.get_accessible_credential",
                new=AsyncMock(return_value=fake_credential),
            ),
            patch("app.api.chats.decrypt_config", return_value={"api_key": "x"}),
            # The context summary now binds through resolve_model_binding, so Auto Model
            # reports a window without spending a decision call.
            patch(
                "app.api.chats.resolve_model_binding",
                return_value=(MagicMock(), "OpenAI", "gpt-4o", None),
            ),
            patch(
                "app.api.chats._assemble_system_prompt_parts",
                new=AsyncMock(return_value=fake_parts),
            ),
            patch(
                "app.api.ai_assistant._context_breakdown",
                return_value={
                    "system": 1,
                    "workflows": 0,
                    "user_rules": 0,
                    "history": 0,
                    "attachment": 0,
                },
            ),
            patch(
                "app.services.context_compressor.get_context_limit",
                return_value=128_000,
            ) as context_limit,
        ):
            result = await get_context_summary(
                conversation_id=conv_id,
                credential_id=uuid.uuid4(),
                model="gpt-4o-mini",
                current_user=user,
                db=mock_db,
            )

        self.assertIsInstance(result, ContextSummaryResponse)
        self.assertEqual(result.limit, 128_000)
        self.assertEqual(result.used, 1)
        self.assertEqual(context_limit.call_args.args[-1], user.id)
        self.assertEqual(result.breakdown.system, 1)


_GITHUB_BUILDER_CONTENT = """
```json
{
  "name": "List My Repositories",
  "description": "Lists the user's GitHub repositories.",
  "nodes": [
    {
      "id": "repos",
      "type": "github",
      "position": {"x": 0, "y": 0},
      "data": {"label": "fetchRepos", "credentialId": "", "githubOperation": "listUserRepositories"}
    }
  ],
  "edges": []
}
```
"""


def _builder_client(content: str) -> MagicMock:
    response = MagicMock()
    response.choices = [MagicMock(message=MagicMock(content=content))]
    client = MagicMock()
    client.chat.completions.create.return_value = response
    return client


def _owner_and_llm_credential() -> tuple[MagicMock, MagicMock]:
    user = MagicMock()
    user.id = uuid.uuid4()
    user.user_rules = None
    credential = MagicMock()
    credential.id = uuid.uuid4()
    credential.owner_id = user.id
    credential.type = CredentialType.openai
    return user, credential


class DashboardChatCredentialChoiceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        patcher = patch(
            "app.api.ai_assistant.user_can_write_workflow", AsyncMock(return_value=True)
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self.credentials_prompt, self.credential_catalog = _stub_credential_catalog(self)
        self.github_work = CatalogCredential(uuid.uuid4(), "github-work", CredentialType.github)
        self.credential_catalog.return_value = [self.github_work]

    async def _create(self, client: MagicMock, **kwargs: object) -> tuple[dict, MagicMock]:
        user, credential = _owner_and_llm_credential()
        db = MagicMock()
        db.execute = AsyncMock()
        db.flush = AsyncMock()
        with patch(
            "app.api.ai_assistant.template_service.list_node_templates",
            AsyncMock(return_value=[]),
        ):
            raw = await create_and_run_generated_workflow_tool(
                db=db,
                user=user,
                client=client,
                model="gpt-4o-mini",
                selected_credential=credential,
                selected_model="gpt-4o-mini",
                goal="List my GitHub repositories",
                inputs={},
                available_workflows=[],
                public_base_url="http://localhost",
                **kwargs,
            )
        return json.loads(raw), db

    async def test_undecided_new_node_is_not_saved(self) -> None:
        payload, db = await self._create(_builder_client(_GITHUB_BUILDER_CONTENT))

        self.assertEqual(payload["status"], "requires_credentials")
        self.assertEqual(payload["needs"][0]["node"], "fetchRepos")
        self.assertEqual(payload["needs"][0]["existing"], ["github-work"])
        db.add.assert_not_called()

    async def test_chosen_credential_is_wired_into_the_node(self) -> None:
        client = _builder_client(_GITHUB_BUILDER_CONTENT)

        payload, db = await self._create(
            client,
            credential_choices=[CredentialChoice(CredentialType.github, "github-work")],
        )

        self.assertEqual(payload["status"], "created")
        saved = db.add.call_args.args[0]
        self.assertEqual(saved.nodes[0]["data"]["credentialId"], str(self.github_work.id))
        user_message = client.chat.completions.create.call_args.kwargs["messages"][1]["content"]
        self.assertIn("- github: use `github-work`", user_message)

    async def test_declined_credential_saves_the_node_empty(self) -> None:
        payload, db = await self._create(
            _builder_client(_GITHUB_BUILDER_CONTENT),
            credential_choices=[CredentialChoice(CredentialType.github, "")],
        )

        self.assertEqual(payload["status"], "created")
        self.assertEqual(db.add.call_args.args[0].nodes[0]["data"]["credentialId"], "")

    async def test_mcp_turn_saves_without_credentials_and_lists_them_for_the_ui(self) -> None:
        client = _builder_client(_GITHUB_BUILDER_CONTENT)

        payload, db = await self._create(
            client,
            credential_choices=[CredentialChoice(CredentialType.github, "github-work")],
            credential_mode=CredentialPromptMode.OFF,
        )

        self.assertEqual(payload["status"], "created")
        self.assertEqual(db.add.call_args.args[0].nodes[0]["data"]["credentialId"], "")
        self.assertEqual(
            payload["credentials_to_assign_in_ui"],
            [{"node": "fetchRepos", "node_type": "github", "credential_types": ["github"]}],
        )
        system_prompt = client.chat.completions.create.call_args.kwargs["messages"][0]["content"]
        self.assertIn("You cannot use credentials in this step", system_prompt)
        self.assertNotIn("github-work", system_prompt)

    async def test_edit_does_not_ask_again_for_a_node_that_already_existed(self) -> None:
        user, credential = _owner_and_llm_credential()
        workflow = MagicMock()
        workflow.id = uuid.uuid4()
        workflow.name = "List My Repositories"
        workflow.description = "Lists the user's GitHub repositories."
        workflow.nodes = [
            {
                "id": "repos",
                "type": "github",
                "position": {"x": 0, "y": 0},
                "data": {"label": "fetchRepos", "credentialId": ""},
            }
        ]
        workflow.edges = []
        workflow.auth_type = WorkflowAuthType.anonymous
        workflow.auth_header_key = None
        workflow.auth_header_value = None
        workflow.webhook_body_mode = WebhookBodyMode.generic
        workflow.cache_ttl_seconds = None
        workflow.rate_limit_requests = None
        workflow.rate_limit_window_seconds = None
        max_version_result = MagicMock()
        max_version_result.scalar.return_value = 1
        db = MagicMock()
        db.execute = AsyncMock(side_effect=[max_version_result])
        db.flush = AsyncMock()

        with (
            patch("app.api.ai_assistant.get_workflow_for_user", AsyncMock(return_value=workflow)),
            patch(
                "app.api.ai_assistant.template_service.list_node_templates",
                AsyncMock(return_value=[]),
            ),
        ):
            raw = await edit_and_run_generated_workflow_tool(
                db=db,
                user=user,
                client=_builder_client(_GITHUB_BUILDER_CONTENT),
                model="gpt-4o-mini",
                selected_credential=credential,
                selected_model="gpt-4o-mini",
                workflow_id=str(workflow.id),
                instructions="Rename it",
                inputs={},
                available_workflows=[],
                public_base_url="http://localhost",
            )

        self.assertEqual(json.loads(raw)["status"], "edited")

    async def test_stream_hands_choices_and_mode_to_create_workflow(self) -> None:
        user = MagicMock()
        user.id = uuid.uuid4()
        tool_message = MagicMock(content=None)
        tool_call = MagicMock()
        tool_call.id = "create-call"
        tool_call.function.name = "create_workflow"
        tool_call.function.arguments = json.dumps(
            {
                "goal": "List my GitHub repositories",
                "credential_choices": [
                    {"credential_type": "github", "credential_name": "github-work"}
                ],
            }
        )
        tool_message.tool_calls = [tool_call]
        final_message = MagicMock(content="Added github-work, building it.", tool_calls=None)
        usage = MagicMock(prompt_tokens=1, completion_tokens=1, total_tokens=2)
        client = MagicMock()
        client.chat.completions.create.side_effect = [
            MagicMock(choices=[MagicMock(message=tool_message)], usage=usage),
            MagicMock(choices=[MagicMock(message=final_message)], usage=usage),
        ]
        selected = MagicMock(id=uuid.uuid4(), owner_id=user.id, type=CredentialType.openai)

        with (
            patch("app.api.ai_assistant.record_run_history"),
            patch(
                "app.api.ai_assistant.get_workflows_for_user_with_inputs",
                AsyncMock(return_value=[]),
            ),
            patch(
                "app.api.ai_assistant.create_and_run_generated_workflow_tool",
                AsyncMock(return_value=json.dumps({"status": "requires_credentials", "needs": []})),
            ) as create_tool,
        ):
            _ = [
                chunk
                async for chunk in stream_dashboard_chat(
                    client,
                    "gpt-4o-mini",
                    "system",
                    [{"role": "user", "content": "list my GitHub repositories"}],
                    AsyncMock(),
                    user,
                    "OpenAI",
                    "http://localhost",
                    selected_credential=selected,
                    credential_mode=CredentialPromptMode.OFF,
                )
            ]

        kwargs = create_tool.await_args.kwargs
        self.assertEqual(kwargs["credential_mode"], CredentialPromptMode.OFF)
        self.assertEqual(
            kwargs["credential_choices"],
            [CredentialChoice(CredentialType.github, "github-work")],
        )

    def test_requires_credentials_result_is_summarized_by_type(self) -> None:
        summary = _summarize_tool_result(
            "create_workflow",
            json.dumps(
                {
                    "status": "requires_credentials",
                    "needs": [{"credential_types": ["github"]}, {"credential_types": ["slack"]}],
                }
            ),
        )

        self.assertEqual(summary, "Needs credentials: github, slack")


_DATA_TABLE_BUILDER_CONTENT = """
```json
{
  "name": "Save Leads",
  "description": "Stores each lead.",
  "nodes": [
    {
      "id": "save",
      "type": "dataTable",
      "position": {"x": 0, "y": 0},
      "data": {
        "label": "saveLead",
        "dataTableId": "datatable-uuid",
        "dataTableOperation": "insert",
        "dataTableData": "{\\"email\\": \\"$request.text\\", \\"phone\\": \\"$request.text\\"}"
      }
    }
  ],
  "edges": []
}
```
"""


class DashboardChatDataTableChoiceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        patcher = patch(
            "app.api.ai_assistant.user_can_write_workflow", AsyncMock(return_value=True)
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self.credentials_prompt, self.credential_catalog = _stub_credential_catalog(self)
        self.leads = CatalogDataTable(
            uuid.uuid4(),
            "leads",
            "Website leads",
            "owner",
            None,
            (CatalogColumn("email", "string", unique=True), CatalogColumn("name", "string")),
        )
        patcher = patch(
            "app.api.ai_assistant.load_data_table_catalog",
            AsyncMock(return_value=[self.leads]),
        )
        self.addCleanup(patcher.stop)
        self.table_catalog = patcher.start()

    async def _create(self, client: MagicMock, **kwargs: object) -> tuple[dict, MagicMock]:
        user, credential = _owner_and_llm_credential()
        db = MagicMock()
        db.execute = AsyncMock()
        db.flush = AsyncMock()
        with patch(
            "app.api.ai_assistant.template_service.list_node_templates",
            AsyncMock(return_value=[]),
        ):
            raw = await create_and_run_generated_workflow_tool(
                db=db,
                user=user,
                client=client,
                model="gpt-4o-mini",
                selected_credential=credential,
                selected_model="gpt-4o-mini",
                goal="Save each lead in a table",
                inputs={},
                available_workflows=[],
                public_base_url="http://localhost",
                **kwargs,
            )
        return json.loads(raw), db

    async def test_undecided_new_node_is_not_saved(self) -> None:
        payload, db = await self._create(_builder_client(_DATA_TABLE_BUILDER_CONTENT))

        self.assertEqual(payload["status"], "requires_data_table")
        self.assertEqual(
            payload["needs"], [{"node": "saveLead", "operation": "insert", "writes": True}]
        )
        db.add.assert_not_called()

    async def test_chosen_table_is_wired_and_unknown_columns_are_reported(self) -> None:
        client = _builder_client(_DATA_TABLE_BUILDER_CONTENT)

        payload, db = await self._create(
            client, data_table_choices=[DataTableChoice(str(self.leads.id))]
        )

        self.assertEqual(payload["status"], "created")
        saved = db.add.call_args.args[0]
        self.assertEqual(saved.nodes[0]["data"]["dataTableId"], str(self.leads.id))
        self.assertEqual(
            payload["data_table_warnings"],
            [{"node": "saveLead", "table": "leads", "unknown_columns": ["phone"]}],
        )
        messages = client.chat.completions.create.call_args.kwargs["messages"]
        self.assertIn("## Data tables", messages[0]["content"])
        self.assertIn(
            "Put a chosen table's id in each new `dataTable` node it fits", messages[0]["content"]
        )
        self.assertIn(f"- `leads` (id `{self.leads.id}`)", messages[1]["content"])

    async def test_leave_empty_choice_saves_the_node_empty(self) -> None:
        payload, db = await self._create(
            _builder_client(_DATA_TABLE_BUILDER_CONTENT),
            data_table_choices=[DataTableChoice("")],
        )

        self.assertEqual(payload["status"], "created")
        self.assertEqual(db.add.call_args.args[0].nodes[0]["data"]["dataTableId"], "")

    async def test_edit_does_not_ask_again_for_a_node_that_already_existed(self) -> None:
        user, credential = _owner_and_llm_credential()
        workflow = MagicMock()
        workflow.id = uuid.uuid4()
        workflow.name = "Save Leads"
        workflow.description = "Stores each lead."
        workflow.nodes = [
            {
                "id": "save",
                "type": "dataTable",
                "position": {"x": 0, "y": 0},
                "data": {"label": "saveLead", "dataTableId": ""},
            }
        ]
        workflow.edges = []
        workflow.auth_type = WorkflowAuthType.anonymous
        workflow.auth_header_key = None
        workflow.auth_header_value = None
        workflow.webhook_body_mode = WebhookBodyMode.generic
        workflow.cache_ttl_seconds = None
        workflow.rate_limit_requests = None
        workflow.rate_limit_window_seconds = None
        max_version_result = MagicMock()
        max_version_result.scalar.return_value = 1
        db = MagicMock()
        db.execute = AsyncMock(side_effect=[max_version_result])
        db.flush = AsyncMock()

        with (
            patch("app.api.ai_assistant.get_workflow_for_user", AsyncMock(return_value=workflow)),
            patch(
                "app.api.ai_assistant.template_service.list_node_templates",
                AsyncMock(return_value=[]),
            ),
        ):
            raw = await edit_and_run_generated_workflow_tool(
                db=db,
                user=user,
                client=_builder_client(_DATA_TABLE_BUILDER_CONTENT),
                model="gpt-4o-mini",
                selected_credential=credential,
                selected_model="gpt-4o-mini",
                workflow_id=str(workflow.id),
                instructions="Rename it",
                inputs={},
                available_workflows=[],
                public_base_url="http://localhost",
            )

        payload = json.loads(raw)
        self.assertEqual(payload["status"], "edited")
        self.assertEqual(workflow.nodes[0]["data"]["dataTableId"], "")

    async def test_stream_hands_data_table_choices_to_create_workflow(self) -> None:
        user = MagicMock()
        user.id = uuid.uuid4()
        tool_message = MagicMock(content=None)
        tool_call = MagicMock()
        tool_call.id = "create-call"
        tool_call.function.name = "create_workflow"
        tool_call.function.arguments = json.dumps(
            {"goal": "Save each lead", "data_table_choices": [{"table_id": "leads"}]}
        )
        tool_message.tool_calls = [tool_call]
        final_message = MagicMock(content="Saved.", tool_calls=None)
        usage = MagicMock(prompt_tokens=1, completion_tokens=1, total_tokens=2)
        client = MagicMock()
        client.chat.completions.create.side_effect = [
            MagicMock(choices=[MagicMock(message=tool_message)], usage=usage),
            MagicMock(choices=[MagicMock(message=final_message)], usage=usage),
        ]
        selected = MagicMock(id=uuid.uuid4(), owner_id=user.id, type=CredentialType.openai)

        with (
            patch("app.api.ai_assistant.record_run_history"),
            patch(
                "app.api.ai_assistant.get_workflows_for_user_with_inputs",
                AsyncMock(return_value=[]),
            ),
            patch(
                "app.api.ai_assistant.create_and_run_generated_workflow_tool",
                AsyncMock(return_value=json.dumps({"status": "requires_data_table", "needs": []})),
            ) as create_tool,
        ):
            _ = [
                chunk
                async for chunk in stream_dashboard_chat(
                    client,
                    "gpt-4o-mini",
                    "system",
                    [{"role": "user", "content": "save each lead"}],
                    AsyncMock(),
                    user,
                    "OpenAI",
                    "http://localhost",
                    selected_credential=selected,
                )
            ]

        self.assertEqual(
            create_tool.await_args.kwargs["data_table_choices"], [DataTableChoice("leads")]
        )

    def test_requires_data_table_result_is_summarized(self) -> None:
        for tool_name in ("create_workflow", "edit_workflow"):
            summary = _summarize_tool_result(
                tool_name, json.dumps({"status": "requires_data_table", "needs": []})
            )
            self.assertEqual(summary, "Data table choice required")

    def test_builder_tools_and_prompt_accept_data_table_choices(self) -> None:
        for name in ("create_workflow", "edit_workflow"):
            tool = next(t for t in DASHBOARD_CHAT_TOOLS if t["function"]["name"] == name)
            self.assertIn("data_table_choices", tool["function"]["parameters"]["properties"])
        self.assertIn("in data_table_choices", DASHBOARD_CHAT_SYSTEM_PROMPT)
        self.assertIn("requires_data_table", DASHBOARD_CHAT_SYSTEM_PROMPT)
        self.assertIn("data_table_warnings", DASHBOARD_CHAT_SYSTEM_PROMPT)
