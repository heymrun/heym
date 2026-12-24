"""A request nobody answers: people are reminded, it ends with its run, and can be asked again."""

import asyncio
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import DEFAULT, AsyncMock, MagicMock, patch

from fastapi import BackgroundTasks
from sqlalchemy import and_, update

from app.api.hitl import ask_approval_again
from app.db.models import (
    Board,
    BoardCard,
    BoardCardRun,
    BoardColumn,
    ExecutionHistory,
    HITLRequest,
    Workflow,
)
from app.db.session import async_session_maker
from app.models.review_schemas import ApprovalItem
from app.services import review_deadlines
from app.services import slack_service as slack
from app.services.cron_scheduler import CronScheduler
from app.services.pending_review_cancel import cancel_pending_review_execution
from app.services.review_deadlines import announce_again, end_request, run_review_deadlines
from app.services.run_history_encryption import open_run_payload
from app.services.slack_interactions import close_slack_message
from tests.approval_fixtures import SLACK_APPROVAL, SLACK_FORM, PausingFlowCase, SlackFlowCase
from tests.scripted_model import ScriptedModel
from tests.test_advisory_approval_list import ApprovalListCase
from tests.test_agent_request_changes import EDGES, ask, flow

WEEK = timedelta(days=7, minutes=1)


class DeadlineCase(PausingFlowCase, ApprovalListCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        # The suites run side by side on one database, and others leave requests that ran out.
        mine = and_(review_deadlines._WAITS, HITLRequest.workflow_id == self.workflow_id)
        scope = patch.object(review_deadlines, "_WAITS", mine)
        scope.start()
        self.addCleanup(scope.stop)

    async def let_pass(self, request_id: uuid.UUID, time: timedelta) -> None:
        """Move the request into the past."""
        async with async_session_maker() as db:
            await db.execute(
                update(HITLRequest)
                .where(HITLRequest.id == request_id)
                .values(
                    created_at=HITLRequest.created_at - time,
                    asked_at=HITLRequest.asked_at - time,
                    remind_at=HITLRequest.remind_at - time,
                    expires_at=HITLRequest.expires_at - time,
                )
            )
            await db.commit()

    async def run_of(self, request_id: uuid.UUID) -> ExecutionHistory:
        async with async_session_maker() as db:
            request = await db.get(HITLRequest, request_id)
            return await db.get(ExecutionHistory, request.execution_history_id)

    async def again(self, user_id: uuid.UUID, request_id: uuid.UUID) -> ApprovalItem:
        """Ask again through the endpoint, with what it does in the background."""
        background = MagicMock(spec=BackgroundTasks)
        async with async_session_maker() as db:
            item = await ask_approval_again(request_id, background, await self.user(user_id), db)
        background.add_task.assert_called_once_with(announce_again, request_id)
        await announce_again(request_id)
        return item

    async def on_a_board(self, request_id: uuid.UUID) -> uuid.UUID:
        """The card of a board whose run waits with this request."""
        run = await self.run_of(request_id)
        board, column, card = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        await self.add(
            Board(id=board, owner_id=self.user_id, name="Claims"),
            BoardColumn(id=column, board_id=board, name="Review", position=0),
            BoardCard(
                id=card, board_id=board, column_id=column, title="Claim 12", run_status="pending"
            ),
            BoardCardRun(
                card_id=card,
                column_id=column,
                workflow_id=self.workflow_id,
                workflow_name="Contract check",
                status="pending",
                execution_history_id=run.id,
            ),
        )
        self.addAsyncCleanup(self.remove_board, board)
        return card


class EndTests(DeadlineCase):
    async def test_a_request_and_its_run_end_when_nobody_answered(self) -> None:
        with ScriptedModel(ask("Dear Sir")):
            request = await self.run_flow(flow(), EDGES)
        await self.let_pass(request.id, WEEK)

        await run_review_deadlines()

        self.assertEqual((await self.request(request.id)).status, "expired")
        run = await self.history()
        self.assertEqual(run.status, "cancelled")
        self.assertEqual(run.outputs, {"error": "Nobody answered within 7 days, so the run ended."})
        self.assertNotIn("pending", [row["status"] for row in run.node_results])
        self.assertEqual((await self.one(self.user_id, request.id)).status, "expired")
        await self.refused(410, self.decide(request.id, self.user_id, action="accept"))

    async def test_only_what_ran_out_lately_ends(self) -> None:
        waiting = await self.ask()
        old = await self.ask()
        await self.let_pass(waiting, WEEK - timedelta(minutes=2))
        await self.let_pass(old, 2 * WEEK)
        await run_review_deadlines()
        for request_id in (waiting, old):
            self.assertEqual((await self.request(request_id)).status, "pending")
            self.assertEqual((await self.run_of(request_id)).status, "pending")
        self.assertFalse(await end_request(waiting))

    async def test_an_answer_stays(self) -> None:
        request_id = await self.ask()
        await self.decide(request_id, self.user_id, action="accept")
        await self.let_pass(request_id, WEEK)
        self.assertFalse(await end_request(request_id))
        self.assertEqual((await self.request(request_id)).status, "resolved")
        self.assertEqual((await self.run_of(request_id)).status, "pending")

    async def test_a_board_card_does_not_wait_forever(self) -> None:
        request_id = await self.ask()
        card_id = await self.on_a_board(request_id)
        await self.let_pass(request_id, WEEK)
        await run_review_deadlines()
        async with async_session_maker() as db:
            card = await db.get(BoardCard, card_id)
            self.assertEqual(card.run_status, "failed")

    async def test_the_reason_names_the_time_it_waited(self) -> None:
        for waited, words in (
            (timedelta(minutes=1), "1 minute"),
            (timedelta(minutes=90), "90 minutes"),
            (timedelta(hours=12), "12 hours"),
            (timedelta(days=1), "1 day"),
            (timedelta(days=7, minutes=9), "7 days"),
        ):
            with self.subTest(words):
                self.assertEqual(review_deadlines._in_words(waited), words)

    async def test_one_that_fails_does_not_keep_the_others_waiting(self) -> None:
        request_ids = [await self.ask() for _ in range(2)]
        for request_id in request_ids:
            await self.let_pass(request_id, WEEK)
        failing_once = AsyncMock(
            wraps=review_deadlines.end_waiting_history,
            side_effect=[RuntimeError("no connection"), DEFAULT],
        )
        with patch.object(review_deadlines, "end_waiting_history", failing_once):
            with self.assertLogs("app.services.review_deadlines", "ERROR"):
                await run_review_deadlines()
        statuses = [(await self.request(request_id)).status for request_id in request_ids]
        self.assertEqual(sorted(statuses), ["expired", "pending"])


class SchedulerTests(DeadlineCase):
    async def test_a_slow_pass_holds_up_nothing_and_never_runs_twice(self) -> None:
        started = asyncio.Event()

        async def slow() -> int:
            started.set()
            await asyncio.sleep(60)
            return 0

        scheduler = CronScheduler()
        with patch("app.services.cron_scheduler.run_review_deadlines", slow):
            scheduler._start_review_deadlines()
            running = scheduler._review_deadlines
            await started.wait()
            scheduler._start_review_deadlines()
            self.assertIs(scheduler._review_deadlines, running)
            await scheduler.stop()
        self.assertTrue(running.cancelled())


class RemindTests(DeadlineCase):
    """The step's notify branch tells people, and tells them once more."""

    async def start(self) -> HITLRequest:
        nodes = flow()
        tell = next(node for node in nodes if node["id"] == "tell")
        tell["data"]["mappings"].append({"key": "again", "value": "$Writer.reminder"})
        request = await self.run_flow(nodes, EDGES)
        async with async_session_maker() as db:
            await db.execute(
                update(HITLRequest)
                .where(HITLRequest.id == request.id)
                .values(remind_at=HITLRequest.asked_at + timedelta(days=2))
            )
            await db.commit()
        return request

    async def test_people_are_told_once_more_and_the_run_goes_on_afterwards(self) -> None:
        with ScriptedModel(ask("Dear Sir"), "Sent."):
            request = await self.start()
            await run_review_deadlines()
            self.assertEqual(len(await self.outputs_of("tell")), 1)

            await self.let_pass(request.id, timedelta(days=2, minutes=1))
            await run_review_deadlines()
            await run_review_deadlines()
            first, second = await self.outputs_of("tell")
            self.assertEqual(second["link"], first["link"])
            self.assertIs(second["again"], True)
            self.assertEqual((await self.request(request.id)).status, "pending")

            await self.answer(request, action="accept")
        run = await self.history()
        self.assertEqual(run.status, "success")
        self.assertEqual(len(await self.outputs_of("tell")), 2)
        self.assertEqual(len(await self.outputs_of("done")), 1)

    async def test_an_answer_given_meanwhile_is_not_overwritten(self) -> None:
        with ScriptedModel(ask("Dear Sir"), "Sent."):
            request = await self.start()
            await self.let_pass(request.id, timedelta(days=2, minutes=1))
            before = (await self.request(request.id)).execution_snapshot
            notify = review_deadlines.execute_hitl_notification_branch
            loop = asyncio.get_running_loop()

            def answered_meanwhile(**values: object) -> dict:
                deciding = self.answer(request, action="accept")
                asyncio.run_coroutine_threadsafe(deciding, loop).result()
                return notify(**values)

            with patch.object(
                review_deadlines, "execute_hitl_notification_branch", answered_meanwhile
            ):
                await run_review_deadlines()
        stored = await self.request(request.id)
        self.assertEqual((stored.status, stored.decision), ("resolved", "accept"))
        self.assertEqual(stored.execution_snapshot, before)
        self.assertEqual((await self.history()).status, "success")
        self.assertEqual(len(await self.outputs_of("tell")), 1)

    async def test_an_encrypted_run_stays_encrypted(self) -> None:
        async with async_session_maker() as db:
            await db.execute(
                update(Workflow)
                .where(Workflow.id == self.workflow_id)
                .values(encrypt_run_history=True)
            )
            await db.commit()
        with ScriptedModel(ask("Dear Sir")):
            request = await self.start()
        await self.let_pass(request.id, timedelta(days=2, minutes=1))
        await run_review_deadlines()
        run = await self.history()
        self.assertTrue(run.encrypted)
        self.assertEqual({str(row["output"]) for row in run.node_results}, {"{}"})
        async with async_session_maker() as db:
            opened = await open_run_payload(db, await db.get(ExecutionHistory, run.id))
        told = [row for row in opened.node_results if row["node_id"] == "tell"]
        self.assertEqual([row["output"]["again"] for row in told], [None, True])


class AskAgainTests(DeadlineCase):
    async def test_it_waits_as_long_as_before_and_the_run_goes_on(self) -> None:
        with ScriptedModel(ask("Dear Sir"), "Sent."):
            request = await self.run_flow(flow(), EDGES)
            await self.let_pass(request.id, WEEK)
            await run_review_deadlines()
            self.assertTrue((await self.one(self.colleague_id, request.id)).can_ask_again)

            item = await self.again(self.colleague_id, request.id)

            self.assertEqual((item.status, item.can_ask_again), ("waiting", False))
            self.assertTrue(item.can_decide)
            self.assertEqual(item.expires_at - item.asked_at, timedelta(days=7))
            self.assertLess(datetime.now(timezone.utc) - item.asked_at, timedelta(minutes=1))
            run = await self.history()
            self.assertEqual(run.status, "pending")
            self.assertEqual(run.outputs["Writer"]["requestId"], str(request.id))
            self.assertEqual(run.outputs["Writer"]["expiresAt"], item.expires_at.isoformat())
            self.assertEqual(len(await self.outputs_of("tell")), 2)

            await self.answer(request, action="accept")
        self.assertEqual((await self.history()).status, "success")
        self.assertEqual(len(await self.outputs_of("done")), 1)

    async def test_also_before_a_pass_has_closed_it(self) -> None:
        request_id = await self.ask()
        await self.let_pass(request_id, 3 * WEEK)
        self.assertEqual((await self.again(self.user_id, request_id)).status, "waiting")
        self.assertEqual((await self.run_of(request_id)).status, "pending")

    async def test_only_people_who_can_open_the_flow_ask_again(self) -> None:
        request_id = await self.ask(deciders=(self.stranger_id,))
        await self.let_pass(request_id, WEEK)
        await run_review_deadlines()
        self.assertFalse((await self.one(self.stranger_id, request_id)).can_ask_again)
        await self.refused(409, self.again(self.stranger_id, request_id))
        nobodys = await self.ask()
        await self.let_pass(nobodys, WEEK)
        await self.refused(404, self.again(self.stranger_id, nobodys))
        self.assertEqual((await self.request(request_id)).status, "expired")
        # Whoever the step named still decides, and nobody else.
        await self.again(self.colleague_id, request_id)
        self.assertEqual(await self.ids(self.stranger_id), [request_id])
        await self.refused(403, self.decide(request_id, self.colleague_id, action="accept"))

    async def test_nothing_else_can_be_asked_again(self) -> None:
        waiting = await self.ask()
        answered = await self.ask()
        await self.decide(answered, self.user_id, action="refuse")
        cancelled = await self.ask()
        async with async_session_maker() as db:
            run = (await self.run_of(cancelled)).id
            await cancel_pending_review_execution(
                db, workflow_id=self.workflow_id, execution_id=run
            )
        on_a_board = await self.ask()
        await self.on_a_board(on_a_board)
        await self.let_pass(on_a_board, WEEK)
        await run_review_deadlines()
        for name, request_id in {
            "waiting": waiting,
            "answered": answered,
            "cancelled": cancelled,
            "board": on_a_board,
        }.items():
            with self.subTest(name):
                self.assertFalse((await self.one(self.user_id, request_id)).can_ask_again)
                await self.refused(409, self.again(self.user_id, request_id))


class SlackTests(SlackFlowCase, DeadlineCase):
    """The message in Slack says what became of the question."""

    async def in_slack(self, output: dict, **step: object) -> uuid.UUID:
        kept = {**output["_slack"], "credentialId": str(self.credential_id), **step}
        return await self.ask(original_agent_output={**output, "_slack": kept})

    async def test_it_loses_its_buttons_when_the_time_is_up(self) -> None:
        request_id = await self.in_slack(SLACK_APPROVAL)
        await self.let_pass(request_id, WEEK)
        await run_review_deadlines()
        ((method, payload),) = self.calls
        self.assertEqual((method, payload["ts"]), ("chat.update", "1.2"))
        self.assertEqual([block["type"] for block in payload["blocks"]], ["section", "context"])
        self.assertIn("Nobody answered in time", str(payload["blocks"][-1]))

    async def test_a_reminder_goes_to_the_people_who_may_answer(self) -> None:
        request_id = await self.in_slack(SLACK_APPROVAL, allowedUsers=["U1", "U2"])
        async with async_session_maker() as db:
            await db.execute(
                update(HITLRequest)
                .where(HITLRequest.id == request_id)
                .values(remind_at=datetime.now(timezone.utc))
            )
            await db.commit()
        await run_review_deadlines()
        ((method, payload),) = self.calls
        self.assertEqual((method, payload["thread_ts"]), ("chat.postMessage", "1.2"))
        self.assertIn("<@U1> <@U2>", payload["text"])

    async def test_asked_again_it_is_a_new_message_with_the_same_question(self) -> None:
        request_id = await self.in_slack(SLACK_FORM, formTitle="Incident")
        await self.let_pass(request_id, WEEK)
        await run_review_deadlines()
        self.calls.clear()
        await self.again(self.user_id, request_id)
        ((method, payload),) = self.calls
        self.assertEqual(method, "chat.postMessage")
        self.assertNotIn("thread_ts", payload)
        (button,) = payload["blocks"][-1]["elements"]
        self.assertEqual((button["value"], button["text"]["text"]), ("slack-key", "Open Incident"))
        stored = (await self.request(request_id)).original_agent_output
        self.assertEqual((stored["ts"], stored["_slack"]["key"]), ("9.1", "slack-key"))

        # An answer in Heym now closes the new message.
        self.calls.clear()
        await self.decide(request_id, self.user_id, action="refuse")
        await close_slack_message(request_id)
        self.assertEqual([payload["ts"] for _method, payload in self.calls], ["9.1"])

    async def test_an_answer_while_it_is_posted_closes_the_new_message(self) -> None:
        request_id = await self.in_slack(SLACK_APPROVAL)
        await self.let_pass(request_id, WEEK)
        await run_review_deadlines()
        self.calls.clear()
        loop = asyncio.get_running_loop()
        post = slack.post_message

        def answered_meanwhile(*args: object, **kwargs: object) -> dict:
            deciding = self.decide(request_id, self.user_id, action="accept")
            asyncio.run_coroutine_threadsafe(deciding, loop).result()
            return post(*args, **kwargs)

        with patch.object(slack, "post_message", answered_meanwhile):
            await self.again(self.user_id, request_id)
        self.assertEqual(
            [(method, payload.get("ts")) for method, payload in self.calls],
            [("chat.postMessage", None), ("chat.update", "9.1")],
        )
