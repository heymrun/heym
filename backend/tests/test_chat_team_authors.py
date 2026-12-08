"""Each queued message runs as its author, whoever started the worker or pressed Send now."""

import unittest
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

from app.api import chats


def _turn(author: uuid.UUID | None) -> chats.ChatTurn:
    return chats.ChatTurn(
        content="x",
        credential_id=uuid.uuid4(),
        model="m",
        attachments=[],
        author_id=author,
    )


class TurnPrincipalTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.conv_id = str(uuid.uuid4())
        self.starter = uuid.uuid4()
        self.ceren, self.burak = uuid.uuid4(), uuid.uuid4()
        patch.object(chats.registry, "has_task", AsyncMock(return_value=True)).start()
        patch.object(chats.registry, "finish", AsyncMock()).start()
        patch.object(chats, "_finish_worker_state", AsyncMock()).start()
        self.suggest = patch.object(chats, "_suggest_after_worker").start()
        self.addCleanup(patch.stopall)

    async def test_queue_worker_runs_each_item_as_its_author(self) -> None:
        dequeue = AsyncMock(side_effect=[_turn(self.ceren), _turn(self.burak), None])
        run = AsyncMock(return_value=chats.ChatTurnResult(False, uuid.uuid4()))
        with (
            patch.object(chats, "_dequeue_next_turn", dequeue),
            patch.object(chats, "_run_chat_turn", run),
        ):
            await chats._process_chat_queue(self.conv_id, self.starter, "https://heym.test")
        self.assertEqual([call.args[1] for call in run.await_args_list], [self.ceren, self.burak])

    async def test_an_item_without_author_runs_as_the_worker_user(self) -> None:
        dequeue = AsyncMock(side_effect=[_turn(None), None])
        run = AsyncMock(return_value=chats.ChatTurnResult(False, uuid.uuid4()))
        with (
            patch.object(chats, "_dequeue_next_turn", dequeue),
            patch.object(chats, "_run_chat_turn", run),
        ):
            await chats._process_chat_queue(self.conv_id, self.starter, "https://heym.test")
        self.assertEqual(run.await_args_list[0].args[1], self.starter)

    async def test_first_turn_then_queue_in_process_chat(self) -> None:
        dequeue = AsyncMock(side_effect=[_turn(self.burak), None])
        run = AsyncMock(return_value=chats.ChatTurnResult(False, uuid.uuid4()))
        with (
            patch.object(chats, "_dequeue_next_turn", dequeue),
            patch.object(chats, "_run_chat_turn", run),
        ):
            await chats._process_chat(
                self.conv_id, self.ceren, "hi", uuid.uuid4(), "m", [], "https://heym.test", False
            )
        self.assertEqual([call.args[1] for call in run.await_args_list], [self.ceren, self.burak])
        # The next message is suggested once, after the run's last reply, as its author.
        self.suggest.assert_called_once()
        conv_id, last_turn, _result, user_id = self.suggest.call_args.args
        self.assertEqual(
            (conv_id, last_turn.author_id, user_id), (self.conv_id, self.burak, self.ceren)
        )


class QueuedTextEditTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_the_author_changes_a_queued_text(self) -> None:
        item = MagicMock(author_user_id=uuid.uuid4())
        with (
            patch.object(chats, "_get_conversation_or_404", AsyncMock()),
            patch.object(chats, "_get_queue_item_or_404", AsyncMock(return_value=item)),
        ):
            with self.assertRaises(chats.HTTPException) as raised:
                await chats.update_queued_message(
                    uuid.uuid4(),
                    uuid.uuid4(),
                    chats.QueuedMessageUpdate(content="mine now"),
                    MagicMock(id=uuid.uuid4()),
                    AsyncMock(),
                )
        self.assertEqual(raised.exception.status_code, 403)


class InstructionsPromptTests(unittest.IsolatedAsyncioTestCase):
    async def test_conversation_instructions_follow_the_user_rules(self) -> None:
        user = MagicMock(id=uuid.uuid4(), user_rules="Use metric units.")
        with (
            patch.object(chats, "get_workflows_for_user_with_inputs", AsyncMock(return_value=[])),
            patch.object(chats, "knowledge_bases_prompt_block", AsyncMock(return_value="")),
            patch.object(chats, "build_credentials_prompt", AsyncMock(return_value="")),
        ):
            parts = await chats._assemble_system_prompt_parts(
                user,
                AsyncMock(),
                include_attachment_instructions=False,
                conversation_instructions="You are in the Sales Space.",
            )
        prompt = parts.full_system_prompt
        self.assertLess(prompt.index("Use metric units."), prompt.index("Sales Space"))
        self.assertIn("You are in the Sales Space.", parts.user_rules)
