import unittest
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from sqlalchemy.dialects import postgresql

from app.services.eval_common import EvalNotFoundError
from app.services.json_output import repair_instruction
from app.services.prompt_suite_history import (
    MAX_HISTORY_PREVIEW_LIMIT,
    HistoryCasePreview,
    list_history_source_nodes,
    preview_history_cases,
    trace_to_case,
)


def _scalar_result(value: object) -> SimpleNamespace:
    return SimpleNamespace(scalar_one_or_none=lambda: value)


def _rows_result(rows: list[object]) -> SimpleNamespace:
    return SimpleNamespace(all=lambda: rows)


class TraceToCaseTests(unittest.TestCase):
    def test_latest_user_turn_survives_internal_followups(self) -> None:
        review = (
            "Human review decision received for a previous approval checkpoint.\nDecision: approved"
        )
        repair = repair_instruction("invalid JSON")
        for followups in ([repair], [review], [review, repair, repair]):
            turns = ["old question", "current question", *followups]
            messages = [{"role": "user", "content": text} for text in turns]
            contents = [{"role": "user", "parts": [{"text": text}]} for text in turns]
            for kind, request in (
                ("chat.completions", {"messages": messages}),
                ("messages", {"messages": messages}),
                ("responses", {"input": messages}),
                ("generateContent", {"contents": contents}),
            ):
                with self.subTest(kind=kind, followups=followups):
                    self.assertEqual(
                        trace_to_case(request, {"text": "final"}, request_type=kind),
                        HistoryCasePreview("current question", "final", False),
                    )
        self.assertIsNone(trace_to_case({"messages": messages[2:]}, {"text": "final"}))

        fallback_resume = {
            "messages": [
                {"role": "user", "content": "old question"},
                {"role": "assistant", "content": "draft plan"},
                {
                    "role": "user",
                    "content": (
                        "This plan has been reviewed by a human. Continue from it and execute it "
                        "now."
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        "Continue the original task after human review.\n\n"
                        "Original task:\ncurrent question\n\n"
                        "Human-approved Markdown plan:\ndraft plan\n\n"
                        "Execute the approved plan now."
                    ),
                },
            ]
        }
        self.assertEqual(
            trace_to_case(fallback_resume, {"text": "final"}),
            HistoryCasePreview("current question", "final", False),
        )

    def test_preserves_recorded_text_and_unicode(self) -> None:
        request = {
            "messages": [
                {"role": "system", "content": "Instructions"},
                {"role": "user", "content": "old"},
                {"role": "user", "content": "  أين طلبي؟\nالسطر الثاني  "},
            ]
        }
        self.assertEqual(
            trace_to_case(request, {"text": "  shipped\nline 2  "}),
            HistoryCasePreview("  أين طلبي؟\nالسطر الثاني  ", "  shipped\nline 2  ", False),
        )

    def test_supports_chat_text_content_blocks(self) -> None:
        request = {
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "Line A"},
                        {"type": "text", "text": "Line B"},
                    ],
                }
            ]
        }
        self.assertEqual(
            trace_to_case(request, {"content": "legacy answer"}),
            HistoryCasePreview("Line A\nLine B", "legacy answer", False),
        )

    def test_supports_anthropic_messages_and_flags_tool_result(self) -> None:
        request = {
            "messages": [
                {"role": "user", "content": [{"type": "text", "text": "Find order 42"}]},
                {
                    "role": "assistant",
                    "content": [{"type": "tool_use", "id": "t1", "name": "lookup", "input": {}}],
                },
                {
                    "role": "user",
                    "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "shipped"}],
                },
            ]
        }
        self.assertEqual(
            trace_to_case(request, {"text": "Order 42 shipped."}, request_type="messages"),
            HistoryCasePreview("Find order 42", "Order 42 shipped.", True),
        )

    def test_supports_gemini_contents_and_flags_function_call(self) -> None:
        request = {
            "contents": [
                {"role": "user", "parts": [{"text": "Weather in Cairo?"}]},
                {"role": "model", "parts": [{"functionCall": {"name": "get_weather", "args": {}}}]},
                {
                    "role": "user",
                    "parts": [{"functionResponse": {"name": "get_weather", "response": {}}}],
                },
            ]
        }
        self.assertEqual(
            trace_to_case(request, {"text": "Sunny 28C"}, request_type="generateContent"),
            HistoryCasePreview("Weather in Cairo?", "Sunny 28C", True),
        )

    def test_skips_gemini_thoughts_and_multimodal(self) -> None:
        thought_only = {"contents": [{"role": "user", "parts": [{"text": "hmm", "thought": True}]}]}
        self.assertIsNone(
            trace_to_case(thought_only, {"text": "ok"}, request_type="generateContent")
        )
        image_part = {
            "contents": [
                {"role": "user", "parts": [{"text": "Describe"}, {"inlineData": {"data": "abc"}}]}
            ]
        }
        self.assertIsNone(trace_to_case(image_part, {"text": "ok"}, request_type="generateContent"))

    def test_supports_responses_input_and_flags_function_call(self) -> None:
        request = {
            "input": [
                {"role": "user", "content": "Lookup ticket 7"},
                {"type": "function_call", "call_id": "c1", "name": "ticket", "arguments": "{}"},
                {"type": "function_call_output", "call_id": "c1", "output": "open"},
            ]
        }
        self.assertEqual(
            trace_to_case(request, {"text": "Ticket 7 is open."}, request_type="responses"),
            HistoryCasePreview("Lookup ticket 7", "Ticket 7 is open.", True),
        )

    def test_flags_recorded_tool_calls_and_metrics_ignoring_internal_events(self) -> None:
        request = {"messages": [{"role": "user", "content": "hello"}]}
        for extra in ({"tool_calls": [{"name": "lookup"}]}, {"tool_metrics": {"count": 1}}):
            with self.subTest(extra=extra):
                self.assertEqual(
                    trace_to_case(request, {"text": "answer", **extra}),
                    HistoryCasePreview("hello", "answer", True),
                )
        # Internal context compression record alone must not flag used_tools.
        self.assertEqual(
            trace_to_case(
                request,
                {"text": "answer", "tool_calls": [{"name": "_context_compression"}]},
            ),
            HistoryCasePreview("hello", "answer", False),
        )
        # Boolean count should not be treated as integer 1.
        self.assertEqual(
            trace_to_case(request, {"text": "answer", "tool_metrics": {"count": True}}),
            HistoryCasePreview("hello", "answer", False),
        )

    def test_skips_errors_cancellation_and_unsupported_content(self) -> None:
        request = {"messages": [{"role": "user", "content": "hello"}]}
        self.assertIsNone(trace_to_case(request, {"text": "partial"}, error="failed"))
        self.assertIsNone(trace_to_case(request, {"text": "partial", "error": "failed"}))
        self.assertIsNone(trace_to_case(request, {"text": "partial", "cancelled": True}))
        self.assertIsNone(trace_to_case(None, {"text": "answer"}))
        self.assertIsNone(trace_to_case({"messages": []}, {"text": "answer"}))
        self.assertIsNone(trace_to_case(request, None))
        self.assertIsNone(trace_to_case(request, {"text": " "}))
        multimodal = {"messages": [{"role": "user", "content": [{"type": "image_url"}]}]}
        self.assertIsNone(trace_to_case(multimodal, {"text": "answer"}))
        anthropic_image = {
            "messages": [{"role": "user", "content": [{"type": "image", "source": {}}]}]
        }
        self.assertIsNone(
            trace_to_case(anthropic_image, {"text": "answer"}, request_type="messages")
        )


class HistoryRetrievalTests(unittest.IsolatedAsyncioTestCase):
    async def test_list_history_source_nodes_filters_and_sorts(self) -> None:
        wf_a = uuid.uuid4()
        wf_b = uuid.uuid4()
        db = AsyncMock()
        db.execute.return_value = _rows_result(
            [
                (
                    wf_b,
                    "Zeta",
                    [
                        {"id": "n1", "type": "llm", "data": {"label": "Summarizer"}},
                        {"id": "n2", "type": "set", "data": {"label": "Set Vars"}},
                        {"id": "", "type": "agent", "data": {"label": "Missing Id"}},
                    ],
                ),
                (
                    wf_a,
                    "Alpha",
                    [{"id": "a1", "type": "agent", "data": {"label": "Support Agent"}}],
                ),
            ]
        )

        sources = await list_history_source_nodes(db, user_id=uuid.uuid4(), is_admin=False)
        self.assertEqual(
            [(s.workflow_name, s.node_id, s.node_type) for s in sources],
            [("Alpha", "a1", "agent"), ("Zeta", "n1", "llm")],
        )

    async def test_preview_rejects_inaccessible_workflow(self) -> None:
        db = AsyncMock()
        with patch(
            "app.services.prompt_suite_history.get_accessible_workflow",
            new=AsyncMock(return_value=None),
        ):
            with self.assertRaises(EvalNotFoundError):
                await preview_history_cases(
                    db,
                    user_id=uuid.uuid4(),
                    workflow_id=uuid.uuid4(),
                    node_id="llm-1",
                )

    async def test_preview_rejects_missing_or_non_llm_agent_node(self) -> None:
        wf = SimpleNamespace(nodes=[{"id": "set-1", "type": "set", "data": {}}])
        db = AsyncMock()
        with patch(
            "app.services.prompt_suite_history.get_accessible_workflow",
            new=AsyncMock(return_value=wf),
        ):
            with self.assertRaises(EvalNotFoundError):
                await preview_history_cases(
                    db,
                    user_id=uuid.uuid4(),
                    workflow_id=uuid.uuid4(),
                    node_id="set-1",
                )

    async def test_preview_ignores_drafts_and_nodes_that_did_not_run(self) -> None:
        wf = SimpleNamespace(nodes=[{"id": "bot", "type": "agent"}])
        entries = [
            {"node_id": "bot", "status": "skipped"},
            {"node_id": "bot", "status": "success", "metadata": {"hitl_wait": True}},
            {
                "node_id": "bot",
                "status": "success",
                "metadata": {"hitl_phase": "pre_review", "trace_id": str(uuid.uuid4())},
            },
            {
                "node_id": "bot",
                "status": "success",
                "output": {"hitlPhase": "pre_review"},
                "metadata": {"trace_id": str(uuid.uuid4())},
            },
        ]
        db = AsyncMock()
        db.execute.return_value = _rows_result(
            [(uuid.uuid4(), datetime.now(timezone.utc), entries)]
        )
        with patch("app.services.prompt_suite_history.get_accessible_workflow", return_value=wf):
            page = await preview_history_cases(
                db, user_id=uuid.uuid4(), workflow_id=uuid.uuid4(), node_id="bot"
            )
        db.execute.assert_awaited_once()
        self.assertEqual(page.items, [])
        self.assertEqual(page.skipped_count, 0)

    async def test_preview_batches_traces_enforces_filters_and_handles_retries(self) -> None:
        user_id = uuid.uuid4()
        wf_id = uuid.uuid4()
        exec_1 = uuid.uuid4()
        exec_2 = uuid.uuid4()
        trace_ok = uuid.uuid4()
        trace_retry = uuid.uuid4()
        trace_deleted = uuid.uuid4()
        started_1 = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
        started_2 = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)

        wf = SimpleNamespace(nodes=[{"id": "agent-1", "type": "agent", "data": {"label": "Bot"}}])
        executed_sql: list[str] = []

        history_rows = [
            (
                exec_1,
                started_1,
                [
                    {
                        "node_id": "agent-1",
                        "status": "error",
                        "metadata": {"trace_id": str(uuid.uuid4())},
                    },
                    {
                        "node_id": "agent-1",
                        "status": "success",
                        "metadata": {"trace_id": "not-a-uuid"},
                    },
                    {
                        "node_id": "agent-1",
                        "status": "success",
                        "metadata": {"trace_id": str(trace_ok)},
                    },
                    # Duplicate trace id should be deduplicated.
                    {
                        "node_id": "agent-1",
                        "status": "success",
                        "metadata": {"trace_id": str(trace_ok)},
                    },
                    # Second execution (retry) of the same node with a distinct trace.
                    {
                        "node_id": "agent-1",
                        "status": "success",
                        "metadata": {"trace_id": str(trace_retry)},
                    },
                    {
                        "node_id": "agent-1",
                        "status": "success",
                        "metadata": {"trace_id": str(trace_deleted)},
                    },
                ],
            ),
            (exec_2, started_2, []),
        ]
        trace_rows = [
            SimpleNamespace(
                id=trace_ok,
                request_type="chat.completions",
                model="gpt-4o-mini",
                request={"messages": [{"role": "user", "content": "hi"}]},
                response={"text": "hello", "tool_metrics": {"count": 2}},
                error=None,
            ),
            SimpleNamespace(
                id=trace_retry,
                request_type="chat.completions",
                model="gpt-4o-mini",
                request={"messages": [{"role": "user", "content": "retry prompt"}]},
                response={"text": "retry answer"},
                error=None,
            ),
        ]

        responses = [_rows_result(history_rows), _rows_result(trace_rows)]

        async def fake_execute(stmt: object) -> SimpleNamespace:
            executed_sql.append(str(stmt.compile(dialect=postgresql.dialect())))
            return responses.pop(0)

        db = AsyncMock()
        db.execute.side_effect = fake_execute

        with patch(
            "app.services.prompt_suite_history.get_accessible_workflow",
            new=AsyncMock(return_value=wf),
        ):
            page = await preview_history_cases(
                db,
                user_id=user_id,
                workflow_id=wf_id,
                node_id="agent-1",
                limit=1,
                offset=0,
            )

        # Exactly 2 queries: bounded execution history + single batched trace fetch (no N+1).
        self.assertEqual(len(executed_sql), 2)
        self.assertIn("execution_history.encrypted IS false", executed_sql[0])
        self.assertIn("execution_history.status =", executed_sql[0])
        self.assertIn("llm_traces.user_id =", executed_sql[1])
        self.assertIn("llm_traces.workflow_id =", executed_sql[1])
        self.assertIn("llm_traces.node_id =", executed_sql[1])
        self.assertIn("NOT IN", executed_sql[1])

        self.assertTrue(page.has_more)
        self.assertEqual(page.skipped_count, 3)  # error + malformed UUID + deleted/unauthorized
        self.assertEqual(len(page.items), 2)
        self.assertEqual(page.items[0].trace_id, trace_ok)
        self.assertTrue(page.items[0].used_tools)
        self.assertEqual(page.items[1].trace_id, trace_retry)
        self.assertFalse(page.items[1].used_tools)

    async def test_preview_caps_limit_to_max(self) -> None:
        wf = SimpleNamespace(nodes=[{"id": "llm-1", "type": "llm", "data": {}}])
        db = AsyncMock()
        db.execute.return_value = _rows_result([])
        with patch(
            "app.services.prompt_suite_history.get_accessible_workflow",
            new=AsyncMock(return_value=wf),
        ):
            page = await preview_history_cases(
                db,
                user_id=uuid.uuid4(),
                workflow_id=uuid.uuid4(),
                node_id="llm-1",
                limit=999,
                offset=-5,
            )
        self.assertEqual(page.limit, MAX_HISTORY_PREVIEW_LIMIT)
        self.assertEqual(page.offset, 0)
        self.assertEqual(page.items, [])
        self.assertFalse(page.has_more)
