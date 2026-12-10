"""Predictive prompt: the next request the composer offers as grey text after a reply."""

import asyncio
import uuid
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException

from app.api import chats
from app.models.chat_schemas import NextPromptRequest
from app.services import chat_next_prompt
from app.services.chat_next_prompt import (
    CONTEXT_MESSAGES,
    NEXT_PROMPT_MAX_CHARS,
    NEXT_PROMPT_TEMPERATURE,
    clean_suggestion,
    generate_next_prompt,
    suggestion_context,
)
from app.services.encryption import encrypt_config


def _message(role: str, content: str, next_prompt: str | None = None) -> SimpleNamespace:
    return SimpleNamespace(id=uuid.uuid4(), role=role, content=content, next_prompt=next_prompt)


class SuggestionContextTests(TestCase):
    def test_a_finished_answer_gets_the_latest_exchange(self) -> None:
        context = suggestion_context(
            [
                _message("user", "READ ONLY: hangi iş akışlarım başarısız oldu?"),
                _message(
                    "assistant",
                    "İki iş akışı başarısız oldu.\n<!-- heym-workflow-id:1 heym-workflow-name:A -->",
                ),
            ]
        )

        self.assertEqual(
            context,
            "User:\nhangi iş akışlarım başarısız oldu?\n\nAssistant:\nİki iş akışı başarısız oldu.",
        )

    def test_attachments_and_context_envelopes_stay_out(self) -> None:
        context = suggestion_context(
            [
                _message("user", "Read this\n\n[ATTACHED FILE: notes.txt]\nsecret notes"),
                _message("assistant", "It lists three tasks."),
            ]
        )

        self.assertNotIn("secret notes", context or "")

    def test_no_suggestion_without_a_finished_answer(self) -> None:
        clarify = "Which one?\n```heym-clarify\n{}\n```"
        cases = (
            [],
            [_message("user", "Hi")],
            [_message("user", "Hi"), _message("assistant", clarify)],
            [_message("user", "Hi"), _message("assistant", "<!-- heym-workflow-id:1 -->")],
            [_message("assistant", "Welcome to Heym.")],
        )
        for messages in cases:
            self.assertIsNone(suggestion_context(messages))

    def test_only_the_latest_messages_and_a_long_answer_cut_in_the_middle(self) -> None:
        messages = [_message("user", f"question {index}") for index in range(10)]
        long_answer = "start " + "x" * 5000 + " the end"
        messages.append(_message("assistant", long_answer))

        context = suggestion_context(messages) or ""

        self.assertNotIn("question 4", context)
        self.assertIn(f"question {10 - CONTEXT_MESSAGES + 1}", context)
        self.assertIn("start", context)
        self.assertIn("[...]", context)
        self.assertTrue(context.endswith("the end"))


class CleanSuggestionTests(TestCase):
    def test_one_unquoted_line(self) -> None:
        self.assertEqual(
            clean_suggestion('Next message: "Bu iş akışını her pazartesi çalıştır"\nextra'),
            "Bu iş akışını her pazartesi çalıştır",
        )
        self.assertEqual(clean_suggestion("**Run it again tomorrow**"), "Run it again tomorrow")

    def test_the_tagged_message_is_taken_and_notes_about_the_chat_are_not(self) -> None:
        self.assertEqual(
            clean_suggestion(
                "Sure.\n<next_message>HTML widget'ın önizlemesini göster</next_message>"
            ),
            "HTML widget'ın önizlemesini göster",
        )
        self.assertIsNone(clean_suggestion("<next_message>NONE</next_message>"))
        for notes in (
            "The user writes in Turkish mixed with English. The likely next message: asking to",
            "User's next message would be to ask for the HTML",
            "The likely next message is a request for the HTML.",
        ):
            self.assertIsNone(clean_suggestion(notes), notes)

    def test_none_and_empty_answers_offer_nothing(self) -> None:
        for answer in ("NONE", "none.", "", "   \n  ", '""'):
            self.assertIsNone(clean_suggestion(answer), answer)

    def test_a_long_suggestion_is_cut_at_a_word(self) -> None:
        cleaned = clean_suggestion("word " * 60) or ""

        self.assertLessEqual(len(cleaned), NEXT_PROMPT_MAX_CHARS)
        self.assertTrue(cleaned.endswith("word"))

    def test_reasoning_blocks_are_stripped_before_finding_next_message_tag(self) -> None:
        self.assertEqual(
            clean_suggestion(
                "<think>\nI should reply with <next_message>example</next_message>.\n</think>\n"
                "<next_message>Show the failed runs</next_message>"
            ),
            "Show the failed runs",
        )
        self.assertEqual(
            clean_suggestion(
                "Drafting <next_message>ignored example</next_message>\n</think>\n\n"
                "<next_message>Export the report as CSV</next_message>"
            ),
            "Export the report as CSV",
        )


class GenerateNextPromptTests(IsolatedAsyncioTestCase):
    def _credential(self) -> SimpleNamespace:
        return SimpleNamespace(
            id=uuid.uuid4(),
            name="OpenCode",
            type=SimpleNamespace(value="openai"),
            encrypted_config=encrypt_config(
                {"api_key": "sk-test", "base_url": "https://opencode.ai/zen/v1"}
            ),
        )

    async def test_one_low_temperature_call_under_the_conversation_session(self) -> None:
        execute = AsyncMock(return_value={"text": "Show me the failed runs"})
        with (
            patch.object(chat_next_prompt, "execute_llm", execute),
            patch.object(chat_next_prompt, "build_router_for_credential", return_value=None),
        ):
            suggestion = await generate_next_prompt(
                self._credential(), uuid.uuid4(), "gpt-4o", "User:\nhi", session_id="conv-1"
            )

        self.assertEqual(suggestion, "Show me the failed runs")
        kwargs = execute.call_args.kwargs
        self.assertEqual(kwargs["temperature"], NEXT_PROMPT_TEMPERATURE)
        self.assertEqual(kwargs["trace_context"].session_id, "conv-1")
        self.assertEqual(kwargs["trace_context"].source, "chat_next_prompt")
        self.assertIn("language of the user's own messages", kwargs["system_instruction"])
        self.assertIn("User:\nhi", kwargs["user_message"])

    async def test_reasoning_models_get_no_temperature_and_failures_offer_nothing(self) -> None:
        execute = AsyncMock(side_effect=RuntimeError("provider down"))
        with (
            patch.object(chat_next_prompt, "execute_llm", execute),
            patch.object(chat_next_prompt, "build_router_for_credential", return_value=None),
        ):
            suggestion = await generate_next_prompt(
                self._credential(), uuid.uuid4(), "o3", "User:\nhi", session_id="conv-1"
            )

        self.assertIsNone(suggestion)
        self.assertIsNone(execute.call_args.kwargs["temperature"])

    async def test_no_likely_follow_up_is_an_empty_answer_kept_apart_from_a_failure(self) -> None:
        execute = AsyncMock(return_value={"text": "NONE"})
        with (
            patch.object(chat_next_prompt, "execute_llm", execute),
            patch.object(chat_next_prompt, "build_router_for_credential", return_value=None),
        ):
            suggestion = await generate_next_prompt(
                self._credential(), uuid.uuid4(), "gpt-4o", "User:\nhi", session_id="conv-1"
            )

        self.assertEqual(suggestion, "")


class SuggestionEndpointTests(IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.body = NextPromptRequest(credential_id=str(uuid.uuid4()), model="gpt-5")
        self.user = SimpleNamespace(id=uuid.uuid4())
        self.db = AsyncMock()

    async def _call(
        self, conversation: SimpleNamespace, messages: list, generated: str | None = "Run it"
    ) -> tuple[object, MagicMock]:
        async def answer() -> str | None:
            return generated

        generate = MagicMock(side_effect=lambda *args, **kwargs: asyncio.ensure_future(answer()))
        with (
            patch.object(chats, "_get_conversation_or_404", AsyncMock(return_value=conversation)),
            patch.object(chats, "_ordered_messages", AsyncMock(return_value=messages)),
            patch.object(chats, "_chat_credential", AsyncMock(return_value=MagicMock())),
            patch.object(chats, "_start_next_prompt", generate),
        ):
            result = await chats.suggest_next_prompt(conversation.id, self.body, self.user, self.db)
        return result, generate

    async def test_a_finished_reply_gets_a_suggestion_for_that_reply(self) -> None:
        conversation = SimpleNamespace(id=uuid.uuid4(), is_running=False)
        reply = _message("assistant", "Two runs failed.")

        result, generate = await self._call(conversation, [_message("user", "Runs?"), reply])

        self.assertEqual((result.suggestion, result.message_id), ("Run it", reply.id))
        self.assertEqual(generate.call_args.args[:2], (str(conversation.id), reply.id))
        # The connection goes back to the pool before the model call.
        self.db.commit.assert_awaited_once()

    async def test_a_kept_suggestion_comes_back_without_asking_the_model(self) -> None:
        conversation = SimpleNamespace(id=uuid.uuid4(), is_running=False)
        kept = _message("assistant", "Two runs failed.", next_prompt="Show the failed runs")
        none_kept = _message("assistant", "Done.", next_prompt="")

        result, generate = await self._call(conversation, [_message("user", "Runs?"), kept])
        empty, generate_empty = await self._call(conversation, [_message("user", "Hi"), none_kept])

        self.assertEqual((result.suggestion, result.message_id), ("Show the failed runs", kept.id))
        self.assertEqual((empty.suggestion, empty.message_id), (None, none_kept.id))
        generate.assert_not_called()
        generate_empty.assert_not_called()

    async def test_no_model_call_while_running_or_without_a_finished_answer(self) -> None:
        running = SimpleNamespace(id=uuid.uuid4(), is_running=True)
        idle = SimpleNamespace(id=uuid.uuid4(), is_running=False)
        clarify = _message("assistant", "Which?\n```heym-clarify\n{}\n```")
        for conversation, messages in (
            (running, [_message("user", "Hi"), _message("assistant", "Hello")]),
            (idle, [_message("user", "Hi"), clarify]),
            (idle, [_message("user", "Hi")]),
        ):
            result, generate = await self._call(conversation, messages)
            self.assertIsNone(result.suggestion)
            generate.assert_not_called()

    async def test_a_credential_the_user_cannot_use_is_refused(self) -> None:
        conversation = SimpleNamespace(id=uuid.uuid4(), is_running=False)
        refused = AsyncMock(
            side_effect=HTTPException(status_code=404, detail="Credential not found")
        )
        with (
            patch.object(chats, "_get_conversation_or_404", AsyncMock(return_value=conversation)),
            patch.object(
                chats,
                "_ordered_messages",
                AsyncMock(return_value=[_message("user", "Hi"), _message("assistant", "Hello")]),
            ),
            patch.object(chats, "_chat_credential", refused),
            self.assertRaises(HTTPException) as caught,
        ):
            await chats.suggest_next_prompt(conversation.id, self.body, self.user, self.db)
        self.assertEqual(caught.exception.status_code, 404)


class SuggestAfterWorkerTests(TestCase):
    def _turn(self) -> chats.ChatTurn:
        return chats.ChatTurn(
            content="hi", credential_id=uuid.uuid4(), model="gpt-4o", attachments=[]
        )

    def test_a_finished_run_asks_for_its_last_reply_in_chat_conversations_only(self) -> None:
        turn = self._turn()
        result = chats.ChatTurnResult(False, uuid.uuid4())
        user_id = uuid.uuid4()
        with patch.object(chats, "_start_next_prompt") as start:
            chats._suggest_after_worker("conv-1", turn, result, user_id)

        start.assert_called_once_with(
            "conv-1",
            result.assistant_message_id,
            user_id,
            turn.credential_id,
            "gpt-4o",
            chat_only=True,
        )

    def test_nothing_after_a_questions_card_a_stop_or_no_turn(self) -> None:
        turn = self._turn()
        with patch.object(chats, "_start_next_prompt") as start:
            paused = chats.ChatTurnResult(True, uuid.uuid4())
            stopped = chats.ChatTurnResult(False, uuid.uuid4(), stop_worker=True)
            chats._suggest_after_worker("c", turn, paused, uuid.uuid4())
            chats._suggest_after_worker("c", turn, stopped, uuid.uuid4())
            chats._suggest_after_worker("c", None, None, uuid.uuid4())

        start.assert_not_called()
