"""The Markdown record of a conversation: what the model reads, and the endpoint around it."""

import unittest
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException
from pydantic import ValidationError

from app.api.chats import summarize_conversation
from app.db.models import CredentialType
from app.models.chat_schemas import (
    CONVERSATION_INSTRUCTIONS_MAX,
    ConversationUpdate,
    InstructionsDraftRequest,
    ProgressSummaryRequest,
)
from app.services.chat_progress_summary import (
    SUMMARY_MAX_CHARS,
    SUMMARY_SOURCE,
    messages_after,
    summary_prompt,
)
from tests.route_requests import json_request

SERVICE = "app.services.chat_progress_summary"
START = datetime(2026, 12, 21, 9, 0, tzinfo=timezone.utc)
ADA = uuid.uuid4()


def _message(minute: int, role: str, content: str, **extra: Any) -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid.uuid4(),
        role=role,
        content=content,
        created_at=START + timedelta(minutes=minute),
        author_user_id=extra.get("author"),
        tool_calls=extra.get("tool_calls"),
    )


MESSAGES = [
    _message(0, "user", "Baue den Rechnungsablauf", author=ADA),
    _message(
        1,
        "assistant",
        "Fertig.<!-- HEYM_WORKFLOW hidden -->",
        tool_calls=[
            {"name": "save_workflow", "response_summary": 'Created "Rechnungen"'},
            {"name": "_context_compression", "status": "compressed"},
        ],
    ),
    _message(2, "user", "Ergänze die Slack-Nachricht", author=ADA),
]


class PromptTests(unittest.TestCase):
    def test_people_steps_and_times_reach_the_model_and_hidden_text_does_not(self) -> None:
        prompt = summary_prompt(MESSAGES, {ADA: "Ada"}, "")

        self.assertIn("### Ada (2026-12-21 09:00 UTC)\nBaue den Rechnungsablauf", prompt)
        self.assertIn('Steps:\n- save_workflow: Created "Rechnungen"', prompt)
        self.assertNotIn("HEYM_WORKFLOW", prompt)
        self.assertNotIn("_context_compression", prompt)
        self.assertIn("Write the summary", prompt)

    def test_an_update_carries_the_current_document_and_only_new_messages(self) -> None:
        new = messages_after(MESSAGES, START + timedelta(minutes=1))
        prompt = summary_prompt(new, {}, "# Rechnungen\n- [x] Ablauf")

        self.assertIn("<current_summary>\n# Rechnungen\n- [x] Ablauf\n</current_summary>", prompt)
        self.assertIn("Slack-Nachricht", prompt)
        self.assertNotIn("Baue den Rechnungsablauf", prompt)
        self.assertIn("### User", prompt)

    def test_a_very_long_conversation_stays_within_reach(self) -> None:
        many = [_message(n, "user", "x" * 10_000) for n in range(200)]

        self.assertLess(len(summary_prompt(many, {}, "")), 95_000)


class SummaryRouteTests(unittest.IsolatedAsyncioTestCase):
    async def _summarize(
        self,
        answer: Any = "# Rechnungen\n- [x] Ablauf gebaut\n- [ ] Slack-Nachricht",
        *,
        allowed: bool = True,
        **fields: Any,
    ) -> tuple[Any, AsyncMock]:
        async def call(**kwargs: Any) -> dict[str, str]:
            if isinstance(answer, Exception):
                raise answer
            return {"text": answer}

        model_call = AsyncMock(side_effect=call)
        credential = SimpleNamespace(
            id=uuid.uuid4(), name="Team key", type=CredentialType.openai, encrypted_config="x"
        )
        db = AsyncMock()
        db.execute.return_value = MagicMock(
            __iter__=lambda _self: iter([SimpleNamespace(id=ADA, name="Ada", email="a@b.c")])
        )
        found = (
            AsyncMock(return_value=SimpleNamespace())
            if allowed
            else AsyncMock(side_effect=HTTPException(404, "Conversation not found"))
        )
        self.conversation = uuid.uuid4()
        with (
            patch("app.api.chats._get_conversation_or_404", found),
            patch("app.api.chats._ordered_messages", AsyncMock(return_value=MESSAGES)),
            patch("app.api.chats._chat_credential", AsyncMock(return_value=credential)),
            patch(f"{SERVICE}.decrypt_config", return_value={"api_key": "k"}),
            patch(f"{SERVICE}.execute_llm", model_call),
        ):
            body = ProgressSummaryRequest(credential_id=uuid.uuid4(), model="gpt-5.5", **fields)
            result = await summarize_conversation(
                self.conversation, body, json_request(), SimpleNamespace(id=ADA), db
            )
        return result, model_call

    async def test_the_answer_says_how_far_it_reads(self) -> None:
        result, model_call = await self._summarize()

        self.assertTrue(result.markdown.startswith("# Rechnungen"))
        self.assertEqual(result.covered_until, MESSAGES[-1].created_at)
        self.assertEqual(result.messages, 3)
        sent = model_call.await_args.kwargs
        self.assertEqual(sent["trace_context"].source, SUMMARY_SOURCE)
        self.assertEqual(sent["trace_context"].session_id, str(self.conversation))
        self.assertIn("language the people write", sent["system_instruction"])

    async def test_nothing_new_asks_no_model(self) -> None:
        with self.assertRaises(HTTPException) as caught:
            await self._summarize(after=MESSAGES[-1].created_at)

        self.assertEqual(caught.exception.status_code, 409)

    async def test_someone_outside_the_conversation_gets_nothing(self) -> None:
        with self.assertRaises(HTTPException) as caught:
            await self._summarize(allowed=False)

        self.assertEqual(caught.exception.status_code, 404)

    async def test_a_fence_around_the_answer_goes_and_one_inside_stays(self) -> None:
        fenced, _ = await self._summarize("```markdown\n# A\n- [ ] B\n```")
        inside, _ = await self._summarize("# A\n```sh\nrun\n```")

        self.assertEqual(fenced.markdown, "# A\n- [ ] B")
        self.assertEqual(inside.markdown, "# A\n```sh\nrun\n```")

    async def test_a_long_answer_ends_at_a_whole_line(self) -> None:
        result, _ = await self._summarize("\n".join(["- [ ] item"] * 5000))

        self.assertLessEqual(len(result.markdown), SUMMARY_MAX_CHARS)
        self.assertTrue(result.markdown.endswith("- [ ] item"))

    async def test_failures_read_as_one_sentence(self) -> None:
        for answer, code in ((RuntimeError("no quota"), 502), ("  ", 422)):
            with self.subTest(code), self.assertRaises(HTTPException) as caught:
                await self._summarize(answer)
            self.assertEqual(caught.exception.status_code, code)


class LimitTests(unittest.TestCase):
    def test_a_conversation_holds_a_summary_in_its_instructions(self) -> None:
        self.assertGreaterEqual(CONVERSATION_INSTRUCTIONS_MAX, 8000 + SUMMARY_MAX_CHARS)
        ConversationUpdate(instructions="x" * CONVERSATION_INSTRUCTIONS_MAX)
        with self.assertRaises(ValidationError):
            ConversationUpdate(instructions="x" * (CONVERSATION_INSTRUCTIONS_MAX + 1))

    def test_a_drafted_instruction_keeps_its_own_limit(self) -> None:
        with self.assertRaises(ValidationError):
            InstructionsDraftRequest(
                credential_id=uuid.uuid4(), model="m", title="t", max_chars=8001
            )
