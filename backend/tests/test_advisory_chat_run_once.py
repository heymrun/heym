"""Chat does a one-time job only after the user agreed, and never twice, on a real PostgreSQL.

The negative cases are the point: without an answer nothing runs, a step that already sent
something is not repeated by a later attempt or a later turn, a run that was cut off is asked about
again, and the temporary workflow is gone in every case while its run stays in the user's History.
"""

import json
import tempfile
import threading
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from fastapi import HTTPException
from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.api import ai_assistant, chat_build, chat_run_once
from app.api.chat_leftovers import LEFTOVER_NOT_FOUND
from app.api.chat_run_once import (
    ALREADY_RUN,
    ATTEMPTS_SPENT,
    CHOSE_OTHERWISE,
    MAYBE_DONE,
    OFFER_REFUSED,
)
from app.api.mcp import get_all_user_workflows, toggle_workflow_mcp
from app.api.traces import list_traces
from app.api.workflows import get_execution_history_entry, list_all_execution_history
from app.config import settings
from app.db import session as db_session
from app.db.models import (
    ActiveWorkflowExecution,
    Credential,
    CredentialType,
    DashboardConversation,
    DashboardMessage,
    DataTable,
    ExecutionHistory,
    GeneratedFile,
    GlobalVariable,
    HITLRequest,
    LLMPricingOverride,
    LLMTrace,
    RunHistory,
    User,
    Workflow,
)
from app.models.schemas import MCPToggleRequest
from app.services import temporary_workflows, workflow_executor
from app.services.active_execution_overview import collect_active_executions_for_user
from app.services.chat_build_mode import BuildRequest
from app.services.chat_cleanup import AskedReply
from app.services.chat_run_once import (
    MAX_ATTEMPTS,
    RUN_ONCE_TOOL,
    Agreement,
    Consent,
    may_offer_to_send,
    read_agreement,
)
from app.services.chat_turns import ACTION_INTERRUPTED, TurnProgress
from app.services.credential_catalog import CredentialPromptMode
from app.services.data_retention import apply_retention
from app.services.encryption import encrypt_config
from app.services.file_origin import SESSION_KEY
from app.services.node_execution import registry
from app.services.one_time_run_record import ONE_TIME_RUN, TEMPORARY_WORKFLOW_KIND
from app.services.review_list import waiting_reviews
from app.services.run_history_list import run_history_rows

QUESTION = (
    "I will post the text to Slack.\n\n```heym-clarify\n"
    + json.dumps(
        {
            "questions": [
                {
                    "id": "run_once",
                    "text": "Send it once?",
                    "type": "single",
                    "options": ["Run it once", "Build a workflow I can keep"],
                }
            ]
        }
    )
    + "\n```"
)
YES = "[Plan answers]\n- Send it once? → Run it once"


class RunOnceTestCase(unittest.IsolatedAsyncioTestCase):
    """A conversation of one user, with a Slack node that only writes down what it was told."""

    async def asyncSetUp(self) -> None:
        self.engine = create_async_engine(settings.database_url, poolclass=NullPool)
        try:
            async with self.engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
        except Exception:
            await self.engine.dispose()
            self.skipTest("PostgreSQL database is not reachable")
        self.storage = tempfile.TemporaryDirectory()
        self.db = AsyncSession(self.engine, expire_on_commit=False)
        self.owner = User(email=f"o-{uuid.uuid4()}@example.com", hashed_password="x", name="Owner")
        self.other = User(email=f"p-{uuid.uuid4()}@example.com", hashed_password="x", name="Other")
        self.db.add_all([self.owner, self.other])
        await self.db.flush()
        self.conversation = DashboardConversation(user_id=self.owner.id, title="Chat")
        self.db.add(self.conversation)
        await self.db.flush()
        self.slack = await self.credential("Team Slack")
        self.owner_ids = [self.owner.id, self.other.id]
        self.sent: list[str] = []
        self.broken: set[str] = set()
        self.error = "channel_not_found"
        self.audits: list[dict[str, Any]] = []
        maker = async_sessionmaker(self.engine, expire_on_commit=False)
        self.patches = [
            patch.object(settings, "file_storage_dir", self.storage.name),
            patch.object(db_session, "async_session_maker", maker),
            patch.object(ai_assistant, "async_session_maker", maker, create=True),
            patch.object(workflow_executor, "async_session_maker", maker, create=True),
            patch.object(chat_run_once, "audit", lambda **kw: self.audits.append(kw)),
            patch.dict(registry._HANDLER_CACHE, {"slack": self._post}),
        ]
        for p in self.patches:
            p.start()

    async def asyncTearDown(self) -> None:
        for p in self.patches:
            p.stop()
        await self.db.close()
        async with AsyncSession(self.engine) as db:
            await db.execute(
                delete(ActiveWorkflowExecution).where(
                    ActiveWorkflowExecution.workflow_id.in_(
                        select(Workflow.id).where(Workflow.owner_id.in_(self.owner_ids))
                    )
                )
            )
            for model in (GeneratedFile, Credential, DataTable, GlobalVariable, Workflow):
                await db.execute(delete(model).where(model.owner_id.in_(self.owner_ids)))
            for model in (RunHistory, DashboardConversation):
                await db.execute(delete(model).where(model.user_id.in_(self.owner_ids)))
            await db.execute(delete(User).where(User.id.in_(self.owner_ids)))
            await db.commit()
        await self.engine.dispose()
        self.storage.cleanup()

    def _post(self, ctx: Any) -> dict[str, Any]:
        label = ctx.node_data["label"]
        if label in self.broken:
            raise ValueError(self.error)
        self.sent.append(label)
        return {"ok": True, "ts": "1.2"}

    async def credential(
        self, name: str, *, owner: User | None = None, created_at: datetime | None = None
    ) -> Credential:
        row = Credential(
            name=name,
            type=CredentialType.slack,
            owner_id=(owner or self.owner).id,
            encrypted_config=encrypt_config({"webhook_url": "https://hooks.example.com/x"}),
            **({"created_at": created_at} if created_at else {}),
        )
        self.db.add(row)
        await self.db.commit()
        return row

    def job(self, *labels: str, **extra: Any) -> dict[str, Any]:
        """A call that posts to Slack, one step after the other."""
        nodes = [
            {
                "id": "start",
                "type": "textInput",
                "position": {"x": 0, "y": 0},
                "data": {"label": "start", "inputFields": [{"key": "text"}]},
            }
        ]
        edges = []
        for index, label in enumerate(labels or ("post",)):
            node_id = f"s{index}-{label}"
            edges.append({"id": f"e{index}", "source": nodes[-1]["id"], "target": node_id})
            nodes.append(
                {
                    "id": node_id,
                    "type": "slack",
                    "position": {"x": 300 * (index + 1), "y": 0},
                    "data": {
                        "label": label,
                        "credentialId": str(self.slack.id),
                        "slackOperation": "sendMessage",
                        "message": "$start.text",
                    },
                }
            )
        return {
            "workflow": {"name": "Post to Slack", "nodes": nodes, "edges": edges},
            "inputs": {"text": "Hello"},
            "expect": "Posts the text",
            "credential_choices": [
                {"node_id": n["id"], "credential_id": str(self.slack.id)} for n in nodes[1:]
            ],
            **extra,
        }

    def turn(
        self,
        agreement: Agreement | None = None,
        *,
        user: User | None = None,
        asked: AskedReply | None = None,
        offer: bool = True,
        may_offer: bool = True,
        request: BuildRequest | None = None,
    ) -> chat_build.ChatBuildSession:
        user = user or self.owner
        return chat_build.ChatBuildSession(
            db=self.db,
            user=user,
            request=request or BuildRequest(),
            selected_credential=SimpleNamespace(id=uuid.uuid4(), owner_id=user.id, type="openai"),
            model="gpt-5.5",
            credential_mode=CredentialPromptMode.ASK_AND_CREATE,
            public_base_url="http://localhost",
            cancel_event=None,
            llm_session_id=str(self.conversation.id),
            conversation_id=self.conversation.id,
            asked=asked,
            offer_cleanup=offer,
            agreement=agreement,
            may_offer_to_send=may_offer,
        )

    @staticmethod
    def agreed(since: datetime | None = None) -> Agreement:
        since = since or datetime.now(timezone.utc) - timedelta(seconds=5)
        return Agreement(Consent.AGREED, since)

    async def count(self, model: type, *where: Any) -> int:
        async with AsyncSession(self.engine) as db:
            return int(await db.scalar(select(func.count()).select_from(model).where(*where)) or 0)

    async def temporary(self) -> int:
        return await self.count(
            Workflow, Workflow.owner_id.in_(self.owner_ids), Workflow.kind != "workflow"
        )

    async def runs(self) -> list[RunHistory]:
        async with AsyncSession(self.engine) as db:
            rows = await db.scalars(
                select(RunHistory)
                .where(RunHistory.user_id == self.owner.id)
                .order_by(RunHistory.started_at)
            )
            return list(rows.all())

    async def history(self, user: User | None = None) -> list[Any]:
        """What the run history of a user lists."""
        response = await list_all_execution_history(
            limit=50,
            offset=0,
            execution_status=None,
            trigger_source=None,
            workflow_id=None,
            instance_id=None,
            current_user=user or self.owner,
            db=self.db,
        )
        return response.items


class RunOnceTests(RunOnceTestCase):
    async def test_nothing_runs_before_the_user_was_asked(self) -> None:
        turn = self.turn()
        for _ in range(2):
            outcome = await turn.call(RUN_ONCE_TOOL, self.job())
            self.assertEqual(outcome.status, "pending")
        declined = await self.turn(Agreement(Consent.DECLINED)).call(RUN_ONCE_TOOL, self.job())
        self.assertIn(CHOSE_OTHERWISE, declined.result)
        cut_off = await self.turn(Agreement(Consent.UNKNOWN_RUN)).call(RUN_ONCE_TOOL, self.job())
        self.assertEqual(cut_off.status, "pending")
        self.assertEqual(self.sent, [])
        self.assertEqual((await self.temporary(), await self.runs()), (0, []))
        self.assertEqual(self.audits, [])

    async def test_an_agreed_job_runs_once_and_leaves_only_its_history(self) -> None:
        turn = self.turn(self.agreed())

        outcome = await turn.call(RUN_ONCE_TOOL, self.job())
        again = await turn.call(RUN_ONCE_TOOL, self.job("another"))

        report = json.loads(outcome.result)
        self.assertEqual((outcome.status, report["outcome"]), ("success", "done"))
        self.assertEqual(report["attempts_left"], 0)
        self.assertIn(ALREADY_RUN, again.result)
        self.assertEqual(self.sent, ["post"])
        self.assertEqual(await self.temporary(), 0)
        (run,) = await self.runs()
        self.assertEqual((run.run_type, run.status), (ONE_TIME_RUN, "success"))
        self.assertEqual(run.inputs["workflow_name"], "Post to Slack")
        self.assertEqual(run.inputs["body"], {"text": "Hello"})
        self.assertEqual([step["node_label"] for step in run.steps], ["start", "post"])
        self.assertEqual(
            [(a["action"], a["run"], a["target_name"]) for a in self.audits],
            [("chat.run_once", "done", "Post to Slack")],
        )

    async def test_a_step_that_was_sent_is_not_sent_again_by_any_later_attempt(self) -> None:
        self.broken = {"second"}
        agreement = self.agreed()
        turn = self.turn(agreement)

        failed = await turn.call(RUN_ONCE_TOOL, self.job("first", "second"))

        report = json.loads(failed.result)
        self.assertEqual((failed.status, report["outcome"]), ("error", "failed"))
        self.assertEqual(report["already_done"], ["first"])
        self.assertEqual(await self.temporary(), 0)
        self.broken = set()
        # In the same turn, and in the next one, which knows it only from the database.
        for later in (turn, self.turn(agreement)):
            refused = await later.call(RUN_ONCE_TOOL, self.job("first", "second"))
            self.assertIn('already did \\"first\\"', refused.result)
        self.assertEqual(self.sent, ["first"])

        rest = await self.turn(agreement).call(RUN_ONCE_TOOL, self.job("second"))
        self.assertEqual(rest.status, "success")
        self.assertEqual(self.sent, ["first", "second"])

    async def test_a_new_job_may_use_the_same_step_again(self) -> None:
        await self.turn(self.agreed()).call(RUN_ONCE_TOOL, self.job())
        later = self.agreed(datetime.now(timezone.utc))
        outcome = await self.turn(later).call(RUN_ONCE_TOOL, self.job())
        self.assertEqual(outcome.status, "success")
        self.assertEqual(self.sent, ["post", "post"])

    async def test_a_step_that_may_have_been_sent_needs_a_new_yes(self) -> None:
        self.broken, self.error = {"second"}, "The read operation timed out"
        agreement = self.agreed()
        turn = self.turn(agreement)

        failed = await turn.call(RUN_ONCE_TOOL, self.job("first", "second"))

        report = json.loads(failed.result)
        self.assertEqual(report["already_done"], ["first"])
        self.assertEqual(report["maybe_done"], ["second"])
        self.broken = set()
        # In the same turn, after a restart, and in a later turn without a new question.
        restarted = self.turn(agreement)
        restarted.once.take_up(turn.once.state.state(), TurnProgress())
        told = Agreement(Consent.AGREED, agreement.since, agreement.since)
        for later in (turn, restarted, self.turn(told)):
            asked = await later.call(RUN_ONCE_TOOL, self.job("second"))
            self.assertEqual(asked.status, "pending")
            self.assertIn(json.dumps(MAYBE_DONE)[1:-1], asked.result)
        self.assertEqual(self.sent, ["first"])

        # After the new yes it runs, and what was sent before the question stays sent.
        again = Agreement(Consent.AGREED, agreement.since, datetime.now(timezone.utc))
        refused = await self.turn(again).call(RUN_ONCE_TOOL, self.job("first", "second"))
        self.assertIn('already did \\"first\\"', refused.result)
        rest = await self.turn(again).call(RUN_ONCE_TOOL, self.job("second"))
        self.assertEqual(rest.status, "success")
        self.assertEqual(self.sent, ["first", "second"])

    async def test_a_step_with_an_error_branch_is_not_reported_as_sent(self) -> None:
        self.broken = {"post"}
        job = self.job()
        job["workflow"]["nodes"][1]["data"].update(
            onErrorEnabled=True, retryEnabled=True, retryMaxAttempts=3, retryWaitSeconds=0
        )
        outcome = await self.turn(self.agreed()).call(RUN_ONCE_TOOL, job)

        report = json.loads(outcome.result)
        self.assertEqual((outcome.status, report["outcome"]), ("error", "failed"))
        self.assertNotIn("already_done", report)
        (run,) = await self.runs()
        # One try only: Heym does not repeat a step that acts by itself.
        self.assertEqual(
            [(s["node_label"], s["status"]) for s in run.steps],
            [("start", "success"), ("post", "error")],
        )

    async def test_what_an_earlier_finished_job_sent_does_not_count(self) -> None:
        since = self.agreed().since
        await self.turn(self.agreed(since)).call(RUN_ONCE_TOOL, self.job())
        outcome = await self.turn(self.agreed(since)).call(RUN_ONCE_TOOL, self.job())
        self.assertEqual(outcome.status, "success")
        self.assertEqual(self.sent, ["post", "post"])

    async def test_attempts_are_limited(self) -> None:
        self.broken = {"post"}
        turn = self.turn(self.agreed())
        for _ in range(MAX_ATTEMPTS):
            self.assertEqual((await turn.call(RUN_ONCE_TOOL, self.job())).status, "error")
        self.assertIn(ATTEMPTS_SPENT, (await turn.call(RUN_ONCE_TOOL, self.job())).result)
        self.assertEqual(len(await self.runs()), MAX_ATTEMPTS)
        self.assertEqual(await self.temporary(), 0)

    async def test_a_workflow_with_a_trigger_or_a_foreign_credential_does_not_run(self) -> None:
        foreign = await self.credential("Their Slack", owner=self.other)
        scheduled = self.job()
        scheduled["workflow"]["nodes"][0]["type"] = "cron"
        theirs = self.job()
        theirs["workflow"]["nodes"][1]["data"]["credentialId"] = str(foreign.id)
        theirs["credential_choices"][0]["credential_id"] = str(foreign.id)
        turn = self.turn(self.agreed())

        self.assertIn("instead of: cron", (await turn.call(RUN_ONCE_TOOL, scheduled)).result)
        outcome = await turn.call(RUN_ONCE_TOOL, theirs)

        self.assertNotIn(str(foreign.id), outcome.result)
        self.assertEqual(self.sent, [])
        self.assertEqual(await self.temporary(), 0)

    async def test_a_failure_while_running_leaves_the_rest_to_the_cleanup_job(self) -> None:
        with patch.object(
            chat_run_once, "delete_temporary_workflow", side_effect=RuntimeError("gone")
        ):
            outcome = await self.turn(self.agreed()).call(RUN_ONCE_TOOL, self.job())
        self.assertEqual(outcome.status, "success")
        self.assertEqual(await self.temporary(), 1)

        now = datetime.now(timezone.utc)
        self.assertEqual(await temporary_workflows.clean_up_temporary_workflows(self.db), 0)
        later = now + timedelta(hours=2)
        self.assertEqual(
            await temporary_workflows.clean_up_temporary_workflows(self.db, now=later), 1
        )
        self.assertEqual(await self.temporary(), 0)
        (run,) = await self.runs()
        self.assertEqual((run.run_type, run.status), (ONE_TIME_RUN, "success"))
        self.assertEqual(run.inputs["workflow_name"], "Post to Slack")

    async def test_a_turn_that_was_cut_off_asks_before_it_runs_again(self) -> None:
        turn = self.turn(self.agreed())
        call = {"id": "c1", "function": {"name": RUN_ONCE_TOOL, "arguments": "{}"}}
        progress = SimpleNamespace(
            messages=[
                {"role": "assistant", "tool_calls": [call]},
                {"role": "tool", "tool_call_id": "c1", "content": ACTION_INTERRUPTED},
            ]
        )
        turn.once.take_up({"attempts": 1, "closed": False, "offer": None}, progress)
        outcome = await turn.call(RUN_ONCE_TOOL, self.job())
        self.assertEqual(outcome.status, "pending")
        self.assertEqual(self.sent, [])

        done = self.turn(self.agreed())
        done.once.take_up({"attempts": 1, "closed": True, "offer": None}, TurnProgress())
        self.assertIn(ALREADY_RUN, (await done.call(RUN_ONCE_TOOL, self.job())).result)

    async def test_an_agent_that_talks_to_chat_is_not_asked(self) -> None:
        turn = self.turn(offer=False)
        names = [tool["function"]["name"] for tool in turn.tools([])]
        self.assertIn(RUN_ONCE_TOOL, names)
        self.assertNotIn("offer_to_send", names)
        self.assertEqual((await turn.call(RUN_ONCE_TOOL, self.job())).status, "success")
        self.assertEqual((await self.turn(offer=False).call("offer_to_send", {})).status, "error")

    async def test_a_turn_about_a_workflow_or_a_skill_has_no_one_time_tools(self) -> None:
        for request in (
            BuildRequest(skill_only=True),
            BuildRequest(target_workflow_id=uuid.uuid4()),
        ):
            turn = self.turn(request=request)
            self.assertFalse(turn.handles(RUN_ONCE_TOOL))
            self.assertNotIn(RUN_ONCE_TOOL, [tool["function"]["name"] for tool in turn.tools([])])


class _Model(BaseHTTPRequestHandler):
    """A chat model that always writes the same text and reports what it used."""

    def do_POST(self) -> None:  # noqa: N802
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        message = {"role": "assistant", "content": "Hello from the agent"}
        body = json.dumps(
            {
                "id": "c1",
                "object": "chat.completion",
                "created": 1,
                "model": "one-time-model",
                "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 1000, "completion_tokens": 500, "total_tokens": 1500},
            }
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args: Any) -> None:
        return


class CostTests(RunOnceTestCase):
    async def test_what_an_agent_spent_stays_in_the_traces(self) -> None:
        server = HTTPServer(("127.0.0.1", 0), _Model)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}/v1"
        model = Credential(
            name="Model",
            type=CredentialType.custom,
            owner_id=self.owner.id,
            encrypted_config=encrypt_config({"base_url": url, "api_key": "test"}),
        )
        price = LLMPricingOverride(
            user_id=self.owner.id,
            model="one-time-model",
            input_per_1m_usd=Decimal("2"),
            output_per_1m_usd=Decimal("4"),
        )
        self.db.add_all([model, price])
        await self.db.commit()
        job = self.job()
        start, post = job["workflow"]["nodes"]
        agent = {
            "id": "writer",
            "type": "agent",
            "position": {"x": 150, "y": 0},
            "data": {
                "label": "writer",
                "credentialId": str(model.id),
                "model": "one-time-model",
                "systemInstruction": "Write it nicely.",
                "userMessage": "$start.text",
            },
        }
        job["workflow"]["nodes"] = [start, agent, post]
        job["workflow"]["edges"] = [
            {"id": "a", "source": "start", "target": "writer"},
            {"id": "b", "source": "writer", "target": post["id"]},
        ]
        job["credential_choices"].append({"node_id": "writer", "credential_id": str(model.id)})

        with patch.object(settings, "http_allow_private_urls", True):
            outcome = await self.turn(self.agreed()).call(RUN_ONCE_TOOL, job)

        self.assertEqual(outcome.status, "success", outcome.result)
        self.assertEqual(await self.temporary(), 0)
        listed = await list_traces(
            limit=50,
            offset=0,
            credential_id=None,
            workflow_id=None,
            source=None,
            status_filter=None,
            search=None,
            model=None,
            order="desc",
            range=None,
            current_user=self.owner,
            db=self.db,
        )
        (trace,) = listed.items
        self.assertEqual((trace.node_label, trace.total_tokens), ("writer", 1500))
        # 1000 tokens at 2 USD and 500 at 4 USD per million.
        self.assertEqual(Decimal(str(trace.cost_usd)), Decimal("0.004"))
        # The conversation's spend counts it too.
        session = await self.db.scalar(select(LLMTrace.session_id).where(LLMTrace.id == trace.id))
        self.assertEqual(session, str(self.conversation.id))


class WaitingRunTests(RunOnceTestCase):
    async def test_the_live_list_leaves_a_running_job_to_its_chat(self) -> None:
        for kind in (TEMPORARY_WORKFLOW_KIND, "workflow"):
            workflow = Workflow(
                id=uuid.uuid4(), name=kind, owner_id=self.owner.id, nodes=[], edges=[], kind=kind
            )
            self.db.add(workflow)
            await self.db.flush()
            now = datetime.now(timezone.utc)
            self.db.add(
                ActiveWorkflowExecution(
                    execution_id=uuid.uuid4(),
                    workflow_id=workflow.id,
                    worker_id="test",
                    started_at=now,
                    heartbeat_at=now,
                )
            )
        await self.db.commit()
        listed = await collect_active_executions_for_user(self.db, self.owner.id)
        self.assertEqual([item.workflow_name for item in listed], ["workflow"])

    async def test_a_run_that_waits_keeps_its_workflow_until_it_was_answered(self) -> None:
        job = self.job()
        job["workflow"]["nodes"].insert(
            1,
            {
                "id": "ask",
                "type": "approval",
                "position": {"x": 100, "y": 0},
                "data": {"label": "ask", "message": "Send it?"},
            },
        )
        job["workflow"]["edges"] = [
            {"id": "a", "source": "start", "target": "ask"},
            {"id": "b", "source": "ask", "target": "s0-post", "sourceHandle": "output"},
        ]
        turn = self.turn(self.agreed())

        outcome = await turn.call(RUN_ONCE_TOOL, job)

        self.assertEqual(json.loads(outcome.result)["outcome"], "waiting_for_review")
        self.assertIn(ALREADY_RUN, (await turn.call(RUN_ONCE_TOOL, self.job())).result)
        self.assertEqual(self.sent, [])
        later = datetime.now(timezone.utc) + timedelta(hours=2)
        clean_up = temporary_workflows.clean_up_temporary_workflows
        self.assertEqual(await clean_up(self.db, now=later), 0)
        listed = await self.history()
        self.assertEqual(
            [(i.run_type, i.workflow_name) for i in listed], [(ONE_TIME_RUN, "Post to Slack")]
        )
        # The live list and the approvals show it, without a way to its canvas.
        (live,) = await collect_active_executions_for_user(self.db, self.owner.id)
        self.assertEqual((live.status, live.one_time), ("pending", True))
        self.assertIn("reviewUrl", json.dumps(live.node_results))
        total, (review,) = await waiting_reviews(self.db, self.owner.id)
        self.assertEqual((total, review.workflow_name), (1, "Post to Slack"))
        self.assertIsNone(review.workflow_id)
        self.assertEqual(await collect_active_executions_for_user(self.db, self.other.id), [])
        self.assertEqual(await waiting_reviews(self.db, self.other.id), (0, []))
        # Nobody can offer it as an MCP tool meanwhile.
        self.assertEqual(await get_all_user_workflows(self.db, self.owner.id), [])
        temporary_id = await self.db.scalar(
            select(Workflow.id).where(
                Workflow.kind == TEMPORARY_WORKFLOW_KIND, Workflow.owner_id == self.owner.id
            )
        )
        with self.assertRaises(HTTPException) as refused:
            await toggle_workflow_mcp(
                temporary_id, MCPToggleRequest(mcp_enabled=True), self.owner, self.db
            )
        self.assertEqual(refused.exception.status_code, 404)

        async with AsyncSession(self.engine) as db:
            workflow = await db.scalar(
                select(Workflow).where(
                    Workflow.kind == TEMPORARY_WORKFLOW_KIND, Workflow.owner_id == self.owner.id
                )
            )
            await db.execute(delete(HITLRequest).where(HITLRequest.workflow_id == workflow.id))
            run = await db.scalar(
                select(ExecutionHistory).where(ExecutionHistory.workflow_id == workflow.id)
            )
            run.status = "success"
            await db.commit()
        self.assertEqual(await clean_up(self.db, now=later), 1)
        self.assertEqual(await self.temporary(), 0)
        self.assertEqual([i.run_type for i in await self.history()], [ONE_TIME_RUN])


class HistoryTests(RunOnceTestCase):
    async def test_only_the_person_it_ran_for_sees_the_run(self) -> None:
        await self.turn(self.agreed()).call(RUN_ONCE_TOOL, self.job())

        (item,) = await self.history()
        self.assertEqual((item.run_type, item.workflow_name), (ONE_TIME_RUN, "Post to Slack"))
        self.assertIsNone(item.workflow_id)
        detail = await get_execution_history_entry(item.id, current_user=self.owner, db=self.db)
        self.assertEqual(detail.run_type, ONE_TIME_RUN)
        self.assertEqual([n.node_label for n in detail.node_results], ["start", "post"])
        self.assertEqual(detail.inputs["body"], {"text": "Hello"})

        self.assertEqual(await self.history(self.other), [])
        with self.assertRaises(HTTPException) as refused:
            await get_execution_history_entry(item.id, current_user=self.other, db=self.db)
        self.assertEqual(refused.exception.status_code, 404)

    async def test_heym_work_lists_it_without_the_columns_it_may_not_read(self) -> None:
        sql = str(run_history_rows(self.owner.id, is_admin=False).select().compile())
        for column in ("inputs", "outputs", "steps"):
            self.assertNotIn(f"run_history.{column}", sql)
        await self.turn(self.agreed()).call(RUN_ONCE_TOOL, self.job())
        rows = await self.db.execute(run_history_rows(self.owner.id, is_admin=False).select())
        self.assertEqual([r.workflow_name for r in rows], ["One-time run"])

    async def test_retention_covers_it_and_leaves_chat_runs(self) -> None:
        old = datetime.now(timezone.utc) - timedelta(days=90)
        for run_type in (ONE_TIME_RUN, "dashboard_chat"):
            self.db.add(
                RunHistory(
                    id=uuid.uuid4(),
                    user_id=self.owner.id,
                    run_type=run_type,
                    inputs={},
                    outputs={},
                    steps=[],
                    status="success",
                    execution_time_ms=1,
                    started_at=old,
                )
            )
        await self.db.commit()
        with patch.object(settings, "data_retention_days", 30):
            await apply_retention(sessions=async_sessionmaker(self.engine))
        self.assertEqual([run.run_type for run in await self.runs()], ["dashboard_chat"])


class LeftoverTests(RunOnceTestCase):
    async def ask(
        self, *ids: Any, turn: chat_build.ChatBuildSession | None = None
    ) -> tuple[AskedReply, dict[str, Any]]:
        turn = turn or self.turn()
        args = {"item_ids": [str(i) for i in ids], "suggested": True}
        outcome = await turn.call("delete_leftovers", args)
        reply = "Sent." + await turn.closing_question("Sent.")
        shown = turn.display_args("delete_leftovers", args)
        call = {"name": "delete_leftovers", "args": shown, "status": outcome.status}
        return AskedReply.of(reply, [call]), json.loads(outcome.result)

    async def confirm(self, asked: AskedReply | None, *ids: Any, user: User | None = None) -> Any:
        args = {"item_ids": [str(i) for i in ids], "confirmed": True}
        return await self.turn(asked=asked, user=user).call("delete_leftovers", args)

    async def credentials(self) -> int:
        return await self.count(Credential, Credential.owner_id.in_(self.owner_ids))

    async def test_what_was_set_up_for_the_job_is_asked_about_and_then_deleted(self) -> None:
        turn = self.turn(self.agreed())
        report = json.loads((await turn.call(RUN_ONCE_TOOL, self.job())).result)
        self.assertEqual(
            report["leftovers"],
            [{"id": str(self.slack.id), "kind": "credential", "name": "Team Slack"}],
        )

        asked, first = await self.ask(self.slack.id, turn=turn)
        self.assertEqual(first["status"], "pending")
        self.assertEqual(await self.credentials(), 1)

        outcome = await self.confirm(asked, self.slack.id)
        self.assertEqual(outcome.status, "success", outcome.result)
        self.assertEqual(await self.credentials(), 0)

    async def test_nothing_older_than_the_conversation_can_be_deleted(self) -> None:
        old = await self.credential(
            "Company Slack", created_at=self.conversation.created_at - timedelta(days=1)
        )
        foreign = await self.credential("Their Slack", owner=self.other)
        self.slack = old
        turn = self.turn(self.agreed())
        report = json.loads((await turn.call(RUN_ONCE_TOOL, self.job())).result)
        self.assertEqual(report["leftovers"], [])

        for row in (old, foreign):
            _, result = await self.ask(row.id)
            self.assertEqual([item["reason"] for item in result["refused"]], [LEFTOVER_NOT_FOUND])
            self.assertEqual((await self.confirm(None, row.id)).status, "error")
        with patch.object(settings, "admin_emails", self.owner.email):
            self.assertEqual((await self.confirm(None, foreign.id)).status, "error")
        self.assertEqual(await self.credentials(), 3)

    async def test_a_deletion_needs_the_question_and_the_same_user(self) -> None:
        self.assertEqual((await self.confirm(None, self.slack.id)).status, "pending")
        asked, _ = await self.ask(self.slack.id)
        self.assertEqual(
            (await self.confirm(asked, self.slack.id, user=self.other)).status, "error"
        )
        second = await self.credential("Second")
        outcome = await self.confirm(asked, second.id)
        self.assertEqual(outcome.status, "pending")
        self.assertEqual(await self.credentials(), 2)

    async def test_tables_variables_and_files_go_too(self) -> None:
        table = DataTable(name="Once", owner_id=self.owner.id, columns=[])
        variable = GlobalVariable(name="once", owner_id=self.owner.id, value="x")
        self.db.add_all([table, variable])
        await self.db.commit()
        made = await self.file("report.pdf", self.conversation.id)
        elsewhere = await self.file("other.pdf", uuid.uuid4())

        asked, _ = await self.ask(table.id, variable.id, made.id, elsewhere.id)
        outcome = await self.confirm(asked, table.id, variable.id, made.id, elsewhere.id)

        result = json.loads(outcome.result)
        self.assertEqual(
            {item["name"] for item in result["deleted"]}, {"Once", "once", "report.pdf"}
        )
        self.assertEqual(await self.count(DataTable, DataTable.owner_id == self.owner.id), 0)
        self.assertEqual(
            await self.count(GlobalVariable, GlobalVariable.owner_id == self.owner.id), 0
        )
        self.assertEqual(
            await self.count(GeneratedFile, GeneratedFile.owner_id == self.owner.id), 1
        )

    async def file(self, name: str, conversation_id: uuid.UUID) -> GeneratedFile:
        file_id = uuid.uuid4()
        path = Path(self.storage.name) / str(self.owner.id) / str(file_id) / name
        path.parent.mkdir(parents=True)
        path.write_text("x")
        row = GeneratedFile(
            id=file_id,
            owner_id=self.owner.id,
            filename=name,
            storage_path=f"{self.owner.id}/{file_id}/{name}",
            mime_type="application/pdf",
            size_bytes=1,
            metadata_json={SESSION_KEY: str(conversation_id)},
        )
        self.db.add(row)
        await self.db.commit()
        return row


class OfferTests(RunOnceTestCase):
    OFFER = {"question": "Send report.pdf?", "options": ["By email"], "decline": "No"}

    async def test_the_offer_stands_below_the_reply_and_comes_once(self) -> None:
        turn = self.turn()
        self.assertEqual((await turn.call("offer_to_send", self.OFFER)).status, "success")
        question = await turn.closing_question("Here is the report.")
        self.assertIn('"id": "send_result"', question)
        self.assertEqual(await turn.closing_question(f"Hi{question}"), "")

        refused = await self.turn(may_offer=False).call("offer_to_send", self.OFFER)
        self.assertIn(OFFER_REFUSED, refused.result)

    async def test_an_offer_never_pauses_waiting_messages_or_hides_a_deletion(self) -> None:
        turn = self.turn()
        await turn.call("offer_to_send", self.OFFER)
        await turn.call("delete_leftovers", {"item_ids": [str(self.slack.id)]})
        self.assertIn("cleanup_leftovers", await turn.closing_question("Done."))
        self.assertNotIn("send_result", await turn.closing_question("Done."))

    async def test_the_stored_conversation_decides(self) -> None:
        """The same reading the chat does before a turn, on stored messages."""
        start = datetime.now(timezone.utc)
        for index, (role, content, author) in enumerate(
            (
                ("user", "Post hello to Slack, once", self.owner.id),
                ("assistant", QUESTION, None),
                ("user", YES, self.owner.id),
            )
        ):
            self.db.add(
                DashboardMessage(
                    conversation_id=self.conversation.id,
                    role=role,
                    content=content,
                    author_user_id=author,
                    created_at=start + timedelta(seconds=index),
                )
            )
        await self.db.commit()
        rows = await self.db.scalars(
            select(DashboardMessage)
            .where(DashboardMessage.conversation_id == self.conversation.id)
            .order_by(DashboardMessage.created_at)
        )
        messages = list(rows.all())
        self.assertEqual(read_agreement(messages[:1]).consent, Consent.NOT_ASKED)
        agreement = read_agreement(messages)
        self.assertEqual(agreement.consent, Consent.AGREED)
        self.assertTrue(may_offer_to_send(messages))
        self.assertEqual(
            (await self.turn(agreement).call(RUN_ONCE_TOOL, self.job())).status, "success"
        )


if __name__ == "__main__":
    unittest.main()
