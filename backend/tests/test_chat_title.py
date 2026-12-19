"""A conversation's title: what the first message asks for, in that message's language."""

import unittest
import uuid
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch

from app.db.models import CredentialType
from app.services.chat_title import (
    DEFAULT_CONVERSATION_TITLE,
    INTENT_TITLE_MAX_CHARS,
    TITLE_SOURCE,
    TITLE_TEMPERATURE,
    clean_intent_title,
    fallback_title,
    generate_intent_title,
    strip_mode_prefixes,
    title_source_text,
    visible_text,
)

SERVICE = "app.services.chat_title"


def _credential() -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid.uuid4(), name="Key", type=CredentialType.openai, encrypted_config="x"
    )


class SourceTextTests(unittest.TestCase):
    def test_markers_context_and_attachments_are_not_part_of_the_request(self) -> None:
        content = (
            "Summarize the run <!-- heym-workflow-id:1 heym-workflow-name:A -->"
            "\n\n[HEYM CONTEXT]\nworkflow: 1"
        )
        self.assertEqual(visible_text(content), "Summarize the run")
        self.assertEqual(
            visible_text("Read this\n\n[ATTACHED FILE: a.txt]\nsecret body"), "Read this"
        )
        self.assertEqual(
            visible_text('Plan it\n\n<heym-work-page-context>\n{"version": 1}'), "Plan it"
        )

    def test_annotated_passages_are_not_part_of_the_request(self) -> None:
        annotations = '[HEYM ANNOTATIONS]\n- Quote: "Step 2 retries" Note: "Why three?"'
        self.assertEqual(visible_text(f"Shorter please\n\n{annotations}"), "Shorter please")
        self.assertEqual(visible_text(annotations), "")
        self.assertEqual(
            visible_text(f"Why?\n\n{annotations}\n\n[HEYM CONTEXT]\n- Workflow: A"), "Why?"
        )

    def test_technical_prefixes_go_and_a_real_request_to_debug_stays(self) -> None:
        self.assertEqual(strip_mode_prefixes("READ ONLY: list my workflows"), "list my workflows")
        self.assertEqual(strip_mode_prefixes("[DEBUG] [READ-ONLY] why"), "why")
        self.assertEqual(strip_mode_prefixes("DEBUG why did it fail"), "why did it fail")
        self.assertEqual(strip_mode_prefixes("read only - show runs"), "show runs")
        self.assertEqual(strip_mode_prefixes("DRY RUN MODE | send it"), "send it")
        self.assertEqual(strip_mode_prefixes("Debug why my run fails"), "Debug why my run fails")
        self.assertEqual(strip_mode_prefixes("Dry-run the migration"), "Dry-run the migration")
        self.assertEqual(strip_mode_prefixes("DEBUG"), "DEBUG")

    def test_the_source_text_is_one_line(self) -> None:
        self.assertEqual(title_source_text("READ ONLY:\n  list\n my  runs"), "list my runs")


class FallbackTitleTests(unittest.TestCase):
    def test_the_provisional_title_is_the_start_of_the_request(self) -> None:
        self.assertEqual(fallback_title("Hello there!"), "Hello there...")
        self.assertEqual(fallback_title("READ ONLY: show runs"), "show runs...")
        self.assertEqual(fallback_title("   "), DEFAULT_CONVERSATION_TITLE)
        long = "word " * 30
        self.assertLessEqual(len(fallback_title(long)), 60)

    def test_a_long_unbroken_word_is_cut_at_the_limit(self) -> None:
        self.assertEqual(fallback_title("x" * 400), "x" * 50 + "...")


class CleanTitleTests(unittest.TestCase):
    def test_the_answer_is_one_unquoted_line(self) -> None:
        self.assertEqual(
            clean_intent_title('"Create a Berlin trip expense report."\nMore text'),
            "Create a Berlin trip expense report",
        )
        self.assertEqual(clean_intent_title("Title: **READ ONLY: Show runs**"), "Show runs")
        self.assertIsNone(clean_intent_title("  \n "))

    def test_a_long_answer_is_cut_at_a_word_within_the_limit(self) -> None:
        title = clean_intent_title("word " * 60)
        assert title is not None
        self.assertLessEqual(len(title), INTENT_TITLE_MAX_CHARS)
        self.assertFalse(title.endswith(" "))
        self.assertEqual(len(clean_intent_title("y" * 400) or ""), INTENT_TITLE_MAX_CHARS)

    def test_reasoning_think_blocks_are_stripped(self) -> None:
        self.assertEqual(
            clean_intent_title(
                "<think>\nThe user wants an expense report.\n</think>\n"
                "Create a Berlin trip expense report"
            ),
            "Create a Berlin trip expense report",
        )
        self.assertEqual(
            clean_intent_title("<THINK>brief reasoning</THINK>Show recent runs"),
            "Show recent runs",
        )
        self.assertIsNone(clean_intent_title("<think>\ntruncated reasoning without closing tag"))
        self.assertEqual(
            clean_intent_title(
                "The user wants an expense report.\n</think>\n\nCreate a Berlin trip expense report"
            ),
            "Create a Berlin trip expense report",
        )

    def test_titles_mentioning_think_tags_stay_unchanged(self) -> None:
        self.assertEqual(
            clean_intent_title("Strip <think> tags from agent replies"),
            "Strip <think> tags from agent replies",
        )
        self.assertEqual(
            clean_intent_title("Remove <think> and </think> tags from LLM output"),
            "Remove <think> and </think> tags from LLM output",
        )


class GenerateTitleTests(unittest.IsolatedAsyncioTestCase):
    async def _generate(
        self, text: str, *, model: str = "gpt-4.1", answer: Any = "Make a report"
    ) -> tuple[str | None, AsyncMock]:
        async def call(**_kwargs: Any) -> dict[str, str]:
            if isinstance(answer, Exception):
                raise answer
            return {"text": answer}

        model_call = AsyncMock(side_effect=call)
        with (
            patch(f"{SERVICE}.decrypt_config", return_value={"api_key": "k"}),
            patch(f"{SERVICE}.execute_llm", model_call),
        ):
            title = await generate_intent_title(
                _credential(), uuid.uuid4(), model, text, "conversation-1"
            )
        return title, model_call

    async def test_only_the_request_reaches_the_model_at_temperature_0_1(self) -> None:
        title, model_call = await self._generate(
            "READ ONLY: Şu fişlerden bir masraf tablosu çıkar\n\n[ATTACHED FILE: a.csv]\nx,y"
        )
        self.assertEqual(title, "Make a report")
        call = model_call.await_args.kwargs
        self.assertEqual(call["temperature"], TITLE_TEMPERATURE)
        self.assertEqual(
            call["user_message"], "Message:\nŞu fişlerden bir masraf tablosu çıkar\n\nTitle:"
        )
        self.assertIn("language the message is written in", call["system_instruction"])
        self.assertEqual(call["trace_context"].source, TITLE_SOURCE)
        # The conversation id is the OpenCode session and the Traces session.
        self.assertEqual(call["trace_context"].session_id, "conversation-1")

    async def test_reasoning_models_get_no_temperature(self) -> None:
        _, model_call = await self._generate("Plan my week", model="o3-mini")
        self.assertIsNone(model_call.await_args.kwargs["temperature"])

    async def test_a_failing_model_gives_no_title(self) -> None:
        title, _ = await self._generate("Plan my week", answer=RuntimeError("down"))
        self.assertIsNone(title)

    async def test_an_empty_request_makes_no_call(self) -> None:
        title, model_call = await self._generate("<!-- heym-workflow-id:1 -->")
        self.assertIsNone(title)
        model_call.assert_not_awaited()
