"""A team conversation's instructions, written by the caller's model and kept in Traces."""

import unittest
import uuid
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException

from app.api.chats import draft_conversation_instructions
from app.db.models import CredentialType
from app.models.chat_schemas import InstructionsDraftRequest
from app.services.chat_instructions_draft import DRAFT_SOURCE, clean_draft, draft_prompt
from tests.route_requests import json_request

SERVICE = "app.services.chat_instructions_draft"


def _credential(kind: CredentialType = CredentialType.openai) -> SimpleNamespace:
    return SimpleNamespace(id=uuid.uuid4(), name="Team key", type=kind, encrypted_config="x")


def _request(**extra: Any) -> InstructionsDraftRequest:
    return InstructionsDraftRequest(
        credential_id=uuid.uuid4(),
        model="gpt-4.1",
        title="Launch room",
        description="Plan the spring launch",
        team_name="Growth",
        **extra,
    )


class PromptTests(unittest.TestCase):
    def test_the_prompt_names_only_what_is_given(self) -> None:
        self.assertEqual(
            draft_prompt("Launch room", " Plan it ", "", ""),
            "Name: Launch room\nPurpose: Plan it",
        )
        self.assertIn("Current instructions:\nBe brief.", draft_prompt("A", "", "T", "Be brief."))

    def test_a_fenced_answer_is_unwrapped_and_a_long_one_cut_at_a_line_end(self) -> None:
        self.assertEqual(clean_draft("```text\nOne.\nTwo.\n```", 100), "One.\nTwo.")
        self.assertEqual(clean_draft("First line.\nSecond line.", 15), "First line.")


class DraftRouteTests(unittest.IsolatedAsyncioTestCase):
    async def _draft(
        self, body: InstructionsDraftRequest, answer: Any = "Help the team.\nReply briefly."
    ) -> tuple[Any, AsyncMock]:
        trace_id = uuid.uuid4()

        async def call(**kwargs: Any) -> dict[str, str]:
            if isinstance(answer, Exception):
                raise answer
            kwargs["trace_context"].trace_ids.append(trace_id)
            return {"text": answer}

        model_call = AsyncMock(side_effect=call)
        with (
            patch("app.api.chats.get_accessible_credential", AsyncMock(return_value=_credential())),
            patch(f"{SERVICE}.decrypt_config", return_value={"api_key": "k"}),
            patch(f"{SERVICE}.execute_llm", model_call),
        ):
            result = await draft_conversation_instructions(
                body, json_request(), SimpleNamespace(id=uuid.uuid4()), AsyncMock()
            )
        self.assertEqual(result.trace_id, trace_id)
        return result, model_call

    async def test_the_draft_comes_back_with_its_trace(self) -> None:
        result, model_call = await self._draft(_request())
        self.assertEqual(result.instructions, "Help the team.\nReply briefly.")
        call = model_call.await_args.kwargs
        self.assertEqual(call["trace_context"].source, DRAFT_SOURCE)
        self.assertIn("Team: Growth", call["user_message"])

    async def test_one_dialog_keeps_its_session_and_each_new_one_gets_its_own(self) -> None:
        session = uuid.uuid4()
        sessions = []
        for body in (_request(session_id=session), _request(session_id=session)):
            _, model_call = await self._draft(body)
            sessions.append(model_call.await_args.kwargs["trace_context"].session_id)
        self.assertEqual(sessions, [str(session), str(session)])
        fallback = []
        for _ in range(2):
            _, model_call = await self._draft(_request())
            fallback.append(model_call.await_args.kwargs["trace_context"].session_id)
        self.assertTrue(all(fallback))
        self.assertNotEqual(fallback[0], fallback[1])

    async def test_a_credential_the_caller_cannot_use_is_refused_before_any_model_call(
        self,
    ) -> None:
        model_call = AsyncMock()
        for credential, code in ((None, 404), (_credential(CredentialType.slack), 400)):
            with (
                patch(
                    "app.api.chats.get_accessible_credential",
                    AsyncMock(return_value=credential),
                ),
                patch(f"{SERVICE}.execute_llm", model_call),
                self.assertRaises(HTTPException) as raised,
            ):
                await draft_conversation_instructions(
                    _request(), json_request(), SimpleNamespace(id=uuid.uuid4()), AsyncMock()
                )
            self.assertEqual(raised.exception.status_code, code)
        model_call.assert_not_awaited()

    async def test_a_failed_or_empty_answer_says_so(self) -> None:
        for answer, code in ((RuntimeError("rate limited"), 502), ("  ", 422)):
            with self.assertRaises(HTTPException) as raised:
                await self._draft(_request(), answer)
            self.assertEqual(raised.exception.status_code, code)
