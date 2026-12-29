"""Chat's get_llm_usage: the numbers of the Traces page, for Chat, MCP and A2A."""

import json
import unittest
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from app.api import ai_assistant
from app.api.chat_llm_usage import (
    TOOL_NAME,
    TRACE_SOURCES,
    call_llm_usage_tool,
    summarize_llm_usage,
)
from app.services.chat_reply_versions import READ_ONLY_CHAT_TOOLS
from app.services.heym_agent import profile
from app.services.trace_metrics import RANGE_TABLE


def _tool() -> dict:
    return next(
        item["function"]
        for item in ai_assistant.DASHBOARD_CHAT_TOOLS
        if item["function"]["name"] == TOOL_NAME
    )


class LlmUsageToolDeclarationTests(unittest.TestCase):
    def test_it_offers_every_window_and_filter_of_the_traces_page(self) -> None:
        properties = _tool()["parameters"]["properties"]
        self.assertEqual(
            set(properties),
            {"time_range", "source", "credential", "workflow_id", "model", "search"},
        )
        self.assertEqual(properties["time_range"]["enum"], [*RANGE_TABLE, "all"])
        self.assertEqual(properties["source"]["enum"], list(TRACE_SOURCES))
        self.assertEqual(_tool()["parameters"]["required"], ["time_range"])

    def test_a_regenerated_reply_may_call_it(self) -> None:
        self.assertIn(TOOL_NAME, READ_ONLY_CHAT_TOOLS)

    def test_the_prompt_sends_spend_questions_to_it_and_not_to_an_alert(self) -> None:
        prompt = ai_assistant.DASHBOARD_CHAT_SYSTEM_PROMPT
        self.assertIn("use get_llm_usage", prompt)
        self.assertIn("Never answer a spend or token question from an alert", prompt)

    def test_mcp_and_a2a_advertise_it_inside_heym_chat(self) -> None:
        self.assertIn("USD spend", profile.MCP_TOOL_DESCRIPTION)
        self.assertIn("USD spend", profile.A2A_DESCRIPTION)
        observability = next(skill for skill in profile.AGENT_SKILLS if skill.id == "observability")
        self.assertIn("USD spend", observability.description)


class LlmUsageArgumentTests(unittest.IsolatedAsyncioTestCase):
    """A wrong filter is refused: ignoring it would answer with the numbers of everything."""

    async def _call(self, args: dict) -> dict:
        db = MagicMock()
        db.execute = AsyncMock(side_effect=AssertionError("nothing may be read"))
        return await call_llm_usage_tool(db, SimpleNamespace(id=uuid.uuid4()), args)

    async def test_an_unknown_window_is_refused(self) -> None:
        result = await self._call({"time_range": "yesterday"})
        self.assertIn("time_range", result["error"])
        self.assertIn("24h", result["error"])

    async def test_an_unknown_source_is_refused(self) -> None:
        result = await self._call({"time_range": "24h", "source": "slack"})
        self.assertIn("source", result["error"])
        self.assertIn("dashboard_chat", result["error"])

    async def test_a_workflow_name_instead_of_its_id_is_refused(self) -> None:
        result = await self._call({"time_range": "24h", "workflow_id": "Invoice sync"})
        self.assertIn("workflow_id", result["error"])


class LlmUsageSummaryTests(unittest.TestCase):
    def test_the_step_shows_what_the_page_shows(self) -> None:
        payload = {
            "time_range": "24h",
            "total_calls": 589,
            "total_tokens": 120_600_000,
            "total_cost_usd": 34.69,
        }
        self.assertEqual(
            ai_assistant._summarize_tool_result(TOOL_NAME, json.dumps(payload)),
            "LLM usage (24h): 589 call(s), 120,600,000 tokens, $34.69",
        )

    def test_a_small_spend_does_not_read_as_nothing(self) -> None:
        summary = summarize_llm_usage(
            {"time_range": "1h", "total_calls": 1, "total_tokens": 900, "total_cost_usd": 0.0004}
        )
        self.assertEqual(summary, "LLM usage (1h): 1 call(s), 900 tokens, $0.0004")

    def test_an_error_is_shown(self) -> None:
        self.assertEqual(summarize_llm_usage({"error": "Unknown source"}), "Error: Unknown source")


class LlmUsageStreamTests(unittest.IsolatedAsyncioTestCase):
    async def test_a_chat_turn_runs_the_tool_and_answers_from_it(self) -> None:
        usage = MagicMock(prompt_tokens=1, completion_tokens=1, total_tokens=2)
        call = MagicMock(id="call-1")
        call.function.name = TOOL_NAME
        call.function.arguments = json.dumps({"time_range": "24h", "source": "dashboard_chat"})
        first = MagicMock(
            choices=[MagicMock(message=MagicMock(content="", tool_calls=[call]))], usage=usage
        )
        final = MagicMock(
            choices=[MagicMock(message=MagicMock(content="$34.69.", tool_calls=None))], usage=usage
        )
        client = MagicMock()
        client.chat.completions.create.side_effect = [first, final]
        tool = AsyncMock(
            return_value={
                "time_range": "24h",
                "total_calls": 589,
                "total_tokens": 1000,
                "total_cost_usd": 34.69,
            }
        )
        user = SimpleNamespace(id=uuid.uuid4())
        db = AsyncMock()

        with (
            patch.object(ai_assistant, "call_llm_usage_tool", tool),
            patch.object(ai_assistant, "record_llm_trace"),
            patch.object(ai_assistant, "record_run_history"),
        ):
            events = [
                json.loads(chunk.removeprefix("data: ").strip())
                async for chunk in ai_assistant.stream_dashboard_chat(
                    client,
                    "gpt-4o-mini",
                    "system",
                    [{"role": "user", "content": "How much did Chat cost today?"}],
                    db,
                    user,
                    "OpenAI",
                    "http://localhost",
                )
                if chunk.startswith("data: {")
            ]

        tool.assert_awaited_once_with(db, user, {"time_range": "24h", "source": "dashboard_chat"})
        end = next(event for event in events if event.get("type") == "tool_end")
        self.assertEqual(end["status"], "success")
        self.assertIn("$34.69", end["response_summary"])
        sent = client.chat.completions.create.call_args_list[1].kwargs["messages"]
        answer = next(m for m in sent if isinstance(m, dict) and m.get("role") == "tool")
        self.assertIn("34.69", answer["content"])


if __name__ == "__main__":
    unittest.main()
