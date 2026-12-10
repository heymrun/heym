"""Slack's legacy verification token stays out of everything a Slack-started run persists.

Slack still sends its deprecated verification `token` in every Events API body. Heym
verifies requests with the signing secret and never reads the token, but the whole body
used to become the run's `event` input, so the token was written to execution history,
the active execution registry, a paused run's row, the run queue and the slackTrigger
node's output.
"""

import hashlib
import hmac
import json
import threading
import time
import unittest
import uuid
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException
from starlette.datastructures import Headers
from starlette.requests import Request

from app.api import slack as slack_api
from app.db.models import ExecutionHistory
from app.services.cluster.run_secrets import REDACTED
from app.services.workflow_executor import ExecutionResult, WorkflowExecutor

_TOKEN = "legacy-verification-token-value"
_SECRET = "signing-secret-for-tests"


def _envelope() -> dict[str, Any]:
    return {
        "token": _TOKEN,
        "team_id": "T0123ABCD",
        "api_app_id": "A0123ABCD",
        "type": "event_callback",
        "event_id": "Ev0123ABCD",
        "event": {
            "type": "message",
            "channel": "C0123ABCD",
            "user": "U0123ABCD",
            "text": "hello",
            "ts": "1765399999.000100",
        },
    }


def _request(path: str, raw_body: bytes, headers: dict[str, str]) -> Request:
    scope = {
        "type": "http",
        "method": "POST",
        "path": path,
        "headers": Headers(headers).raw,
        "query_string": b"",
    }

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": raw_body, "more_body": False}

    return Request(scope, receive)


class _Run:
    """What one `_execute_workflow_background` call handed to each writer."""

    def __init__(self) -> None:
        self.dispatched: dict[str, Any] = {}
        self.registered: dict[str, Any] = {}
        self.pending: dict[str, Any] = {}
        self.rows: list[object] = []


async def _run_background(body: dict[str, Any], *, status: str = "success") -> _Run:
    run = _Run()
    workflow = SimpleNamespace(
        id=uuid.uuid4(),
        owner_id=uuid.uuid4(),
        name="Slack workflow",
        nodes=[],
        edges=[],
        concurrency_limit=None,
    )
    db = SimpleNamespace(
        execute=AsyncMock(return_value=SimpleNamespace(scalar_one_or_none=lambda: workflow)),
        add=run.rows.append,
        commit=AsyncMock(),
    )
    paused = status == "pending"
    result = ExecutionResult(
        workflow_id=workflow.id,
        status=status,
        outputs={},
        execution_time_ms=1.0,
        node_results=[],
        sub_workflow_executions=[],
        pending_review={"summary": "Approve"} if paused else None,
        resume_snapshot={"paused_node_id": "agent"} if paused else None,
    )

    async def dispatch(**kwargs: Any) -> ExecutionResult:
        run.dispatched = kwargs
        return result

    def register(**kwargs: Any) -> threading.Event:
        run.registered = kwargs
        return threading.Event()

    async def mint(**kwargs: Any) -> tuple[object, object]:
        run.pending = kwargs
        return SimpleNamespace(id=uuid.uuid4()), SimpleNamespace()

    session = AsyncMock()
    session.__aenter__.return_value = db
    session.__aexit__.return_value = None
    with (
        patch.object(slack_api, "async_session_maker", return_value=session),
        patch.object(slack_api, "collect_referenced_workflows", AsyncMock(return_value={})),
        patch.object(slack_api, "get_credentials_context", AsyncMock(return_value={})),
        patch.object(slack_api, "get_global_variables_context", AsyncMock(return_value={})),
        patch.object(slack_api, "dispatch_workflow", side_effect=dispatch),
        patch.object(slack_api, "upsert_workflow_analytics_snapshot", AsyncMock()),
        patch.object(slack_api, "_persist_global_variables_from_execution", AsyncMock()),
        patch.object(slack_api, "persist_pending_execution", side_effect=mint),
        patch("app.services.execution_cancellation.register_execution", side_effect=register),
        patch("app.services.execution_cancellation.clear_execution", MagicMock()),
    ):
        await slack_api._execute_workflow_background(
            workflow, "slack-node", body, {"x-slack-request-timestamp": "123"}
        )
    return run


class SlackVerificationTokenRunInputsTests(unittest.IsolatedAsyncioTestCase):
    async def test_the_token_reaches_no_run_input(self) -> None:
        run = await _run_background(_envelope())

        history = next(row for row in run.rows if isinstance(row, ExecutionHistory))
        for where, inputs in (
            ("dispatch / run queue", run.dispatched["inputs"]),
            ("active execution registry", run.registered["inputs"]),
            ("execution history", history.inputs),
        ):
            with self.subTest(where=where):
                self.assertEqual(inputs["event"]["token"], REDACTED)
                self.assertNotIn(_TOKEN, json.dumps(inputs))

    async def test_a_paused_run_row_holds_no_token(self) -> None:
        run = await _run_background(_envelope(), status="pending")

        self.assertEqual(run.pending["enriched_inputs"]["event"]["token"], REDACTED)
        self.assertNotIn(_TOKEN, json.dumps(run.pending["enriched_inputs"]))

    async def test_every_other_field_is_kept(self) -> None:
        body = _envelope()

        run = await _run_background(body)

        expected = {**body, "token": REDACTED}
        self.assertEqual(run.dispatched["inputs"]["event"], expected)

    async def test_the_callers_body_is_left_as_it_is(self) -> None:
        body = _envelope()

        await _run_background(body)

        self.assertEqual(body["token"], _TOKEN)

    async def test_a_body_without_a_token_is_passed_unchanged(self) -> None:
        body = {k: v for k, v in _envelope().items() if k != "token"}

        run = await _run_background(body)

        self.assertEqual(run.dispatched["inputs"]["event"], body)
        self.assertNotIn("token", run.dispatched["inputs"]["event"])


class SlackVerificationTokenNodeOutputTests(unittest.IsolatedAsyncioTestCase):
    async def test_the_trigger_output_holds_no_token_and_keeps_its_paths(self) -> None:
        run = await _run_background(_envelope())
        nodes = [
            {
                "id": "trigger",
                "type": "slackTrigger",
                "position": {"x": 0, "y": 0},
                "data": {"label": "slackEvent"},
            },
            {
                "id": "probe",
                "type": "set",
                "position": {"x": 300, "y": 0},
                "data": {
                    "label": "probe",
                    "mappings": [
                        {"key": "text", "value": "$slackEvent.event.event.text"},
                        {"key": "team", "value": "$slackEvent.event.team_id"},
                        {"key": "token", "value": "$slackEvent.event.token"},
                    ],
                },
            },
        ]
        edges = [{"id": "e1", "source": "trigger", "target": "probe"}]

        result = WorkflowExecutor(nodes=nodes, edges=edges, actor_user_id=uuid.uuid4()).execute(
            workflow_id=uuid.uuid4(), initial_inputs=run.dispatched["inputs"]
        )

        self.assertEqual(result.status, "success")
        self.assertNotIn(_TOKEN, json.dumps(result.node_results, default=str))
        probe = next(r for r in result.node_results if r["node_id"] == "probe")["output"]
        self.assertEqual(probe, {"text": "hello", "team": "T0123ABCD", "token": REDACTED})


class SlackVerificationTokenIsNoCredentialTests(unittest.IsolatedAsyncioTestCase):
    """Negative case: the legacy token never authenticates a request to Heym."""

    def _token_only_headers(self) -> dict[str, str]:
        return {
            "x-slack-request-timestamp": str(int(time.time())),
            "x-slack-signature": "v0=" + "0" * 64,
            "content-type": "application/json",
        }

    async def test_events_url_rejects_the_token_without_a_valid_signature(self) -> None:
        raw = json.dumps(_envelope()).encode()
        credential_id = str(uuid.uuid4())

        with (
            patch.object(slack_api, "_get_signing_secret", AsyncMock(return_value=_SECRET)),
            patch.object(slack_api, "spawn_background_task") as spawn,
        ):
            with self.assertRaises(HTTPException) as raised:
                await slack_api.slack_events(
                    credential_id,
                    _request(f"/api/slack/events/{credential_id}", raw, self._token_only_headers()),
                )

        self.assertEqual(raised.exception.status_code, 403)
        spawn.assert_not_called()

    async def test_node_webhook_rejects_the_token_without_a_valid_signature(self) -> None:
        raw = json.dumps(_envelope()).encode()
        node_id = str(uuid.uuid4())
        workflow = MagicMock()
        workflow.nodes = [
            {"id": node_id, "type": "slackTrigger", "data": {"credentialId": str(uuid.uuid4())}}
        ]

        with (
            patch.object(slack_api, "_find_workflow_by_node_id", AsyncMock(return_value=workflow)),
            patch.object(slack_api, "_get_signing_secret", AsyncMock(return_value=_SECRET)),
            patch.object(slack_api, "spawn_background_task") as spawn,
        ):
            with self.assertRaises(HTTPException) as raised:
                await slack_api.slack_webhook(
                    node_id,
                    _request(f"/api/slack/webhook/{node_id}", raw, self._token_only_headers()),
                )

        self.assertEqual(raised.exception.status_code, 403)
        spawn.assert_not_called()

    async def test_a_signed_request_still_starts_the_run(self) -> None:
        """Control for the two cases above: only the signature decides."""
        raw = json.dumps(_envelope()).encode()
        timestamp = str(int(time.time()))
        signature = (
            "v0="
            + hmac.new(
                _SECRET.encode(), f"v0:{timestamp}:{raw.decode()}".encode(), hashlib.sha256
            ).hexdigest()
        )
        node_id = str(uuid.uuid4())
        workflow = MagicMock()
        workflow.nodes = [
            {"id": node_id, "type": "slackTrigger", "data": {"credentialId": str(uuid.uuid4())}}
        ]
        headers = {
            "x-slack-request-timestamp": timestamp,
            "x-slack-signature": signature,
            "content-type": "application/json",
        }

        with (
            patch.object(slack_api, "_find_workflow_by_node_id", AsyncMock(return_value=workflow)),
            patch.object(slack_api, "_get_signing_secret", AsyncMock(return_value=_SECRET)),
            patch.object(slack_api, "claim_slack_event", AsyncMock(return_value=True)),
            patch.object(slack_api, "spawn_background_task") as spawn,
            patch.object(slack_api, "_execute_workflow_background", MagicMock()),
        ):
            response = await slack_api.slack_webhook(
                node_id, _request(f"/api/slack/webhook/{node_id}", raw, headers)
            )

        self.assertEqual(response, {"ok": True})
        spawn.assert_called_once()


if __name__ == "__main__":
    unittest.main()
