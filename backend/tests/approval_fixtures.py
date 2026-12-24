"""A PostgreSQL database with one workflow, the people around it, and requests that wait."""

import asyncio
import json
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch
from urllib.parse import urlencode

from fastapi import BackgroundTasks, HTTPException, Response
from sqlalchemy import delete, select

from app.api.hitl import submit_owned_hitl_decision
from app.api.slack_bot import slack_interactions
from app.db.models import (
    Credential,
    CredentialType,
    ExecutionHistory,
    HITLRequest,
    HITLRequestDecider,
    Team,
    TeamMember,
    User,
    Workflow,
    WorkflowTeamShare,
)
from app.db.session import async_session_maker
from app.models.schemas import HITLDecisionRequest
from app.services import slack_service as slack
from app.services.encryption import encrypt_config
from app.services.hitl_service import (
    build_default_public_base_url,
    persist_pending_hitl_execution,
    resume_hitl_request_in_background,
)
from app.services.workflow_executor import execute_workflow
from tests.test_slack_bot import _signed_request
from tests.workflow_concurrency_fixtures import ConcurrencyPostgresCase

SLACK_BUTTONS = {
    "channel": "C1",
    "ts": "1.2",
    "text": "Which court?",
    "_slack": {
        "kind": "buttons",
        "key": "slack-key",
        "credentialId": str(uuid.uuid4()),
        "allowedUsers": [],
        "message": "Which court?",
        "channelName": "#litigation",
        "buttons": [
            {"label": "Berlin", "value": "berlin", "style": "primary"},
            {"label": "Munich", "value": "munich", "style": ""},
        ],
    },
}
SLACK_FORM = {
    "channel": "C1",
    "ts": "1.2",
    "_slack": {
        "kind": "form",
        "key": "slack-key",
        "credentialId": str(uuid.uuid4()),
        "allowedUsers": [],
        "message": "Missing details",
        "fields": [
            {"name": "count", "label": "People affected", "type": "number", "required": True},
            {"name": "remark", "label": "Remark", "type": "text", "required": False},
        ],
    },
}
SLACK_APPROVAL = {
    "channel": "C1",
    "ts": "1.2",
    "_slack": {
        "kind": "approval",
        "key": "slack-key",
        "credentialId": str(uuid.uuid4()),
        "allowedUsers": [],
        "message": "Send it?",
    },
}


class ApprovalPostgresCase(ConcurrencyPostgresCase):
    """`self.user_id` owns the workflow. A colleague shares it through a team; a stranger does not."""

    limit = None

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.colleague_id, self.stranger_id, self.team_id = (uuid.uuid4() for _ in range(3))
        self.addAsyncCleanup(self._remove_people)
        async with async_session_maker() as db:
            for user_id, name in (
                (self.colleague_id, "Alex Morgan"),
                (self.stranger_id, "Robin Lee"),
            ):
                db.add(
                    User(
                        id=user_id,
                        email=f"{user_id.hex}@example.com",
                        hashed_password="test-only",
                        name=name,
                    )
                )
            await db.flush()
            db.add(Team(id=self.team_id, name="Contracts", creator_id=self.user_id))
            await db.flush()
            db.add(TeamMember(team_id=self.team_id, user_id=self.colleague_id))
            db.add(WorkflowTeamShare(workflow_id=self.workflow_id, team_id=self.team_id))
            await db.commit()

    async def _remove_people(self) -> None:
        async with async_session_maker() as db:
            await db.execute(delete(Team).where(Team.id == self.team_id))
            await db.execute(delete(User).where(User.id.in_([self.colleague_id, self.stranger_id])))
            await db.commit()

    async def user(self, user_id: uuid.UUID) -> User:
        async with async_session_maker() as db:
            found = await db.get(User, user_id)
            assert found is not None
            return found

    async def ask(self, *, deciders: tuple[uuid.UUID, ...] = (), **values: object) -> uuid.UUID:
        """Leave one request waiting; naming ``deciders`` closes it to everybody else."""
        now = datetime.now(timezone.utc)
        async with async_session_maker() as db:
            history = ExecutionHistory(
                workflow_id=values.get("workflow_id", self.workflow_id),
                inputs={},
                outputs={},
                node_results=[],
                status="pending",
                execution_time_ms=1,
                trigger_source="API",
                started_at=now,
            )
            db.add(history)
            await db.flush()
            fields: dict[str, object] = {
                "workflow_id": self.workflow_id,
                "public_token": f"token-{uuid.uuid4().hex}",
                "workflow_name": "Contract check",
                "agent_node_id": "a1",
                "agent_label": "Reviewer",
                "summary": "Send the contract back",
                "original_draft_text": "Dear buyer",
                "original_agent_output": {"text": "Dear buyer"},
                "resolved_output": {},
                "execution_snapshot": {"seeded_review": True},
                "status": "pending",
                "expires_at": now + timedelta(hours=168),
                "deciders_only": bool(deciders),
                **values,
            }
            request = HITLRequest(execution_history_id=history.id, **fields)
            db.add(request)
            await db.flush()
            for user_id in deciders:
                db.add(HITLRequestDecider(request_id=request.id, user_id=user_id))
            await db.commit()
            return request.id

    async def request(self, request_id: uuid.UUID) -> HITLRequest:
        async with async_session_maker() as db:
            return (
                await db.execute(select(HITLRequest).where(HITLRequest.id == request_id))
            ).scalar_one()


class DecisionCase(ApprovalPostgresCase):
    async def decide(self, request_id: uuid.UUID, user_id: uuid.UUID, **body: object) -> MagicMock:
        background = MagicMock(spec=BackgroundTasks)
        async with async_session_maker() as db:
            await submit_owned_hitl_decision(
                request_id,
                HITLDecisionRequest(**body),
                background,
                await self.user(user_id),
                db,
            )
        return background

    async def refused(self, status_code: int, awaitable: object) -> str:
        with self.assertRaises(HTTPException) as caught:
            await awaitable
        self.assertEqual(caught.exception.status_code, status_code)
        return str(caught.exception.detail)


def step(node_id: str, node_type: str = "set", **data: object) -> dict:
    """A step whose label is its id with a capital letter. A bare ``set`` step just runs."""
    if node_type == "set":
        data.setdefault("mappings", [{"key": "ran", "value": "yes"}])
    return {"id": node_id, "type": node_type, "data": {"label": node_id.capitalize(), **data}}


START = step("start", "textInput", inputFields=[{"key": "text"}])


def link(source: str, target: str) -> dict:
    """An edge written as ``step`` or ``step:handle``."""
    source_id, _, source_handle = source.partition(":")
    target_id, _, target_handle = target.partition(":")
    return {
        "id": f"{source}-{target}",
        "source": source_id,
        "target": target_id,
        **({"sourceHandle": source_handle} if source_handle else {}),
        **({"targetHandle": target_handle} if target_handle else {}),
    }


class PausingFlowCase(DecisionCase):
    """Runs a flow the whole way: pause, decision, background resume, next request."""

    async def run_flow(
        self, nodes: list[dict], edges: list[dict], text: str = "Order 42 shipped."
    ) -> HITLRequest:
        """Run the flow until it asks."""
        inputs = {"headers": {}, "query": {}, "body": {"text": text}}
        async with async_session_maker() as db:
            workflow = await db.get(Workflow, self.workflow_id)
            workflow.nodes, workflow.edges = nodes, edges
            await db.commit()
            result = await asyncio.to_thread(
                execute_workflow,
                workflow_id=self.workflow_id,
                nodes=nodes,
                edges=edges,
                inputs=inputs,
                actor_user_id=self.user_id,
            )
            self.assertEqual(result.status, "pending", result.outputs)
            _history, request = await persist_pending_hitl_execution(
                db=db,
                workflow=workflow,
                enriched_inputs=inputs,
                execution_result=result,
                trigger_source="API",
                credentials_owner_id=self.user_id,
                trace_user_id=None,
                public_base_url=build_default_public_base_url(),
            )
            await db.commit()
            return request

    async def answer(
        self, request: HITLRequest, user_id: uuid.UUID | None = None, **body: object
    ) -> None:
        await self.decide(request.id, user_id or self.user_id, **body)
        await resume_hitl_request_in_background(request.id)

    async def waiting(self) -> HITLRequest:
        """The one request that waits now."""
        async with async_session_maker() as db:
            rows = await db.execute(
                select(HITLRequest).where(
                    HITLRequest.workflow_id == self.workflow_id, HITLRequest.status == "pending"
                )
            )
            return rows.scalar_one()

    async def history(self) -> ExecutionHistory:
        async with async_session_maker() as db:
            rows = await db.execute(
                select(ExecutionHistory).where(ExecutionHistory.workflow_id == self.workflow_id)
            )
            return rows.scalar_one()

    async def history_of(self, request: HITLRequest) -> ExecutionHistory:
        """The run of one request, for a test that runs its flow more than once."""
        async with async_session_maker() as db:
            history = await db.get(ExecutionHistory, request.execution_history_id)
            assert history is not None
            return history

    def ran_in(self, history: ExecutionHistory) -> set[str]:
        """The steps that did something, without the one that waits."""
        return {
            row["node_id"]
            for row in history.node_results
            if row["status"] == "success"
            and row["metadata"].get("hitl_phase") != "pre_review"
            and not row["output"].get("hitlWait")
        }

    async def ran(self) -> set[str]:
        """The steps of the one run that did something, without the one that waits."""
        return self.ran_in(await self.history())

    async def outputs_of(self, node_id: str) -> list[dict]:
        """What a step returned, once for every time it ran."""
        return [
            row["output"]
            for row in (await self.history()).node_results
            if row["node_id"] == node_id and row["status"] == "success"
        ]


class SlackFlowCase(PausingFlowCase):
    """The owner's Slack app. ``calls`` is what Heym asked of Slack, ``members`` who is in it."""

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.credential_id = uuid.uuid4()
        self.members: dict[str, str] = {}
        self.calls: list[tuple[str, dict]] = []
        self.told: list[str] = []
        secret = {"bot_token": "xoxb-test", "signing_secret": "s"}
        async with async_session_maker() as db:
            db.add(
                Credential(
                    id=self.credential_id,
                    owner_id=self.user_id,
                    name="Slack",
                    type=CredentialType.slack_bot,
                    encrypted_config=encrypt_config(secret),
                )
            )
            await db.commit()
        for method, stand_in in (
            ("call_slack", self._slack),
            ("post_response_url", lambda _url, body: self.told.append(body["text"])),
        ):
            faked = patch.object(slack, method, side_effect=stand_in)
            faked.start()
            self.addCleanup(faked.stop)

    def _slack(self, _token: str, method: str, payload: dict | None = None, **_: object) -> dict:
        asked = payload or {}
        self.calls.append((method, asked))
        if method == "users.lookupByEmail" and asked["email"] not in self.members:
            raise slack.SlackApiError(f"Slack API error ({method}): users_not_found")
        return {
            "ok": True,
            "channel": {"name": "contracts"} if method == "conversations.info" else "C1",
            "ts": f"9.{len(self.calls)}",
            "message": {"thread_ts": asked["thread_ts"]} if "thread_ts" in asked else {},
            "user": {"id": self.members.get(asked.get("email", ""))},
        }

    def sent(self, method: str = "chat.postMessage") -> list[dict]:
        """What one kind of call carried, oldest first."""
        return [payload for name, payload in self.calls if name == method]

    def buttons(self, message: dict | None = None) -> list[str]:
        """The words on the buttons of a message, of the last question by default."""
        blocks = (message or self.sent()[-1])["blocks"]
        rows = [block["elements"] for block in blocks if block["type"] == "actions"]
        return [button["text"]["text"] for row in rows for button in row]

    async def press(self, action_id: str, user: str = "U1", *, key: str | None = None) -> None:
        """Press a button of the last question."""
        if key is None:
            key = self.sent()[-1]["blocks"][-1]["elements"][0]["value"]
        await self._from_slack(
            {
                "type": "block_actions",
                "user": {"id": user, "username": f"name-of-{user}"},
                "trigger_id": "t1",
                "response_url": "https://hooks.slack.com/actions/x",
                "actions": [{"action_id": action_id, "value": key}],
            }
        )

    async def submit(self, values: dict[str, str], user: str = "U1") -> Response:
        """Fill in the window a button opened, and send it."""
        opened = self.sent("views.open")[-1]["view"]
        state = {name: {slack.FIELD_ACTION: {"value": text}} for name, text in values.items()}
        return await self._from_slack(
            {
                "type": "view_submission",
                "user": {"id": user, "username": f"name-of-{user}"},
                "view": {**opened, "state": {"values": state}},
            }
        )

    async def _from_slack(self, payload: dict) -> Response:
        """A signed request from Slack, and what Heym does after it answered."""
        body = urlencode({"payload": json.dumps(payload)}).encode()
        background = BackgroundTasks()
        async with async_session_maker() as db:
            response = await slack_interactions(
                str(self.credential_id), _signed_request(body, "s"), background, db
            )
        await background()
        return response
