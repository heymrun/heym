"""Unit tests for the Slack webhook endpoint."""

import hashlib
import hmac
import json
import time
import unittest
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException
from starlette.datastructures import Headers

from app.db.models import ExecutionHistory
from app.services.workflow_executor import ExecutionResult


def _make_signature(signing_secret: str, timestamp: str, body: str) -> str:
    """Helper: compute a valid Slack HMAC-SHA256 signature."""
    base = f"v0:{timestamp}:{body}"
    return "v0=" + hmac.new(signing_secret.encode(), base.encode(), hashlib.sha256).hexdigest()


def _make_request(body_bytes: bytes, headers: dict) -> MagicMock:
    """Build a minimal mock Request with the given body and headers."""
    from starlette.requests import Request

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/slack/webhook/test",
        "headers": Headers(headers).raw,
        "query_string": b"",
    }

    async def receive() -> dict:
        return {"type": "http.request", "body": body_bytes, "more_body": False}

    return Request(scope, receive)


class TestSlackNodeWebhookRedelivery(unittest.IsolatedAsyncioTestCase):
    """A Slack retry (same event_id) on the node webhook URL starts the workflow once."""

    async def test_a_retry_starts_nothing(self) -> None:
        from app.api import slack as slack_api

        node_id = str(uuid.uuid4())
        secret = "test_secret_abc"
        workflow = MagicMock()
        workflow.nodes = [
            {"id": node_id, "type": "slackTrigger", "data": {"credentialId": str(uuid.uuid4())}}
        ]
        body = json.dumps(
            {
                "type": "event_callback",
                "event_id": "Ev" + uuid.uuid4().hex[:10],
                "event": {"type": "message", "text": "hello", "user": "U1"},
            }
        )
        claimed: set[str] = set()

        async def claim(event_id: object, scope: str) -> bool:
            key = f"{scope}:{event_id}"
            first = key not in claimed
            claimed.add(key)
            return first

        with (
            patch.object(slack_api, "_find_workflow_by_node_id", AsyncMock(return_value=workflow)),
            patch.object(slack_api, "_get_signing_secret", AsyncMock(return_value=secret)),
            patch.object(slack_api, "claim_slack_event", side_effect=claim),
            patch.object(slack_api, "_execute_workflow_background", new=AsyncMock()) as run,
        ):
            for retry in (None, "1"):
                timestamp = str(int(time.time()))
                headers = {
                    "x-slack-request-timestamp": timestamp,
                    "x-slack-signature": _make_signature(secret, timestamp, body),
                    "content-type": "application/json",
                }
                if retry:
                    headers["x-slack-retry-num"] = retry
                response = await slack_api.slack_webhook(
                    node_id, _make_request(body.encode(), headers)
                )
                self.assertEqual(response, {"ok": True})

        run.assert_called_once()


class TestSlackUrlVerification(unittest.IsolatedAsyncioTestCase):
    """Slack sends url_verification; endpoint must echo challenge, no workflow execution."""

    async def test_url_verification_returns_challenge(self) -> None:
        from app.api.slack import slack_webhook

        body_dict = {"type": "url_verification", "challenge": "abc123xyz"}
        raw_body = json.dumps(body_dict).encode()
        request = _make_request(raw_body, {"content-type": "application/json"})

        with patch("app.api.slack._find_workflow_by_node_id", new=AsyncMock()) as mock_find:
            response = await slack_webhook("some-node-id", request)

        self.assertEqual(response, {"challenge": "abc123xyz"})
        mock_find.assert_not_called()


class TestSlackValidSignature(unittest.IsolatedAsyncioTestCase):
    """Valid signature + known node_id → 200 ok, background task scheduled."""

    async def test_valid_event_triggers_workflow(self) -> None:
        from app.api.slack import slack_webhook

        node_id = str(uuid.uuid4())
        signing_secret = "test_secret_abc"
        timestamp = str(int(time.time()))
        body_dict = {"type": "message", "event": {"type": "message", "text": "hello"}}
        raw_body = json.dumps(body_dict).encode()
        signature = _make_signature(signing_secret, timestamp, raw_body.decode())

        mock_workflow = MagicMock()
        mock_workflow.id = uuid.uuid4()
        mock_workflow.owner_id = uuid.uuid4()
        mock_workflow.nodes = [
            {
                "id": node_id,
                "type": "slackTrigger",
                "data": {"label": "slackTrigger", "credentialId": str(uuid.uuid4())},
            }
        ]
        mock_workflow.edges = []

        request = _make_request(
            raw_body,
            {
                "x-slack-request-timestamp": timestamp,
                "x-slack-signature": signature,
                "content-type": "application/json",
            },
        )

        with (
            patch(
                "app.api.slack._find_workflow_by_node_id",
                new=AsyncMock(return_value=mock_workflow),
            ),
            patch(
                "app.api.slack._get_signing_secret",
                new=AsyncMock(return_value=signing_secret),
            ),
            patch(
                "app.api.slack._execute_workflow_background",
                new=AsyncMock(),
            ) as mock_bg,
        ):
            response = await slack_webhook(node_id, request)

        self.assertEqual(response, {"ok": True})
        mock_bg.assert_called_once()

    async def test_background_execution_persists_trigger_input_fields(self) -> None:
        from app.api.slack import _execute_workflow_background

        owner_id = uuid.uuid4()
        workflow_id = uuid.uuid4()
        workflow = SimpleNamespace(
            id=workflow_id,
            owner_id=owner_id,
            name="Slack workflow",
            nodes=[],
            edges=[],
            concurrency_limit=None,
        )
        added_rows: list[object] = []
        db = SimpleNamespace(
            execute=AsyncMock(return_value=SimpleNamespace(scalar_one_or_none=lambda: workflow)),
            add=added_rows.append,
            commit=AsyncMock(),
        )
        execution_result = ExecutionResult(
            workflow_id=workflow_id,
            status="success",
            outputs={"ok": True},
            execution_time_ms=12.3,
            node_results=[],
            sub_workflow_executions=[],
        )

        with (
            patch("app.api.slack.async_session_maker") as mock_session_maker,
            patch("app.api.slack.collect_referenced_workflows", AsyncMock(return_value={})),
            patch("app.api.slack.get_credentials_context", AsyncMock(return_value={})),
            patch("app.api.slack.get_global_variables_context", AsyncMock(return_value={})),
            patch("app.api.slack.dispatch_workflow", AsyncMock(return_value=execution_result)),
            patch("app.api.slack.upsert_workflow_analytics_snapshot", AsyncMock()),
            patch("app.api.slack._persist_global_variables_from_execution", AsyncMock()),
        ):
            mock_session = AsyncMock()
            mock_session.__aenter__.return_value = db
            mock_session.__aexit__.return_value = None
            mock_session_maker.return_value = mock_session

            await _execute_workflow_background(
                workflow,
                "slack-node",
                {"event": {"type": "message", "text": "hello"}},
                {"x-slack-request-timestamp": "123"},
            )

        history = next(row for row in added_rows if isinstance(row, ExecutionHistory))
        self.assertEqual(history.trigger_source, "Slack")
        self.assertEqual(history.inputs["triggered_by"], "Slack")
        self.assertEqual(history.inputs["trigger_node_id"], "slack-node")
        self.assertEqual(history.inputs["event"]["event"]["text"], "hello")

    async def test_a_paused_run_mints_its_review_request(self) -> None:
        """A Slack-started run that pauses must get a review link, not a dead row."""
        from app.api.slack import _execute_workflow_background

        owner_id = uuid.uuid4()
        workflow_id = uuid.uuid4()
        workflow = SimpleNamespace(
            id=workflow_id,
            owner_id=owner_id,
            name="Slack workflow",
            nodes=[],
            edges=[],
            concurrency_limit=None,
        )
        added_rows: list[object] = []
        db = SimpleNamespace(
            execute=AsyncMock(return_value=SimpleNamespace(scalar_one_or_none=lambda: workflow)),
            add=added_rows.append,
            commit=AsyncMock(),
        )
        execution_result = ExecutionResult(
            workflow_id=workflow_id,
            status="pending",
            outputs={"Agent": {"text": "draft"}},
            execution_time_ms=12.3,
            node_results=[],
            sub_workflow_executions=[],
            pending_review={"summary": "Approve", "draft_text": "draft"},
            resume_snapshot={"paused_node_id": "agent", "paused_node_label": "Agent"},
        )
        mint = AsyncMock(return_value=(SimpleNamespace(id=uuid.uuid4()), SimpleNamespace()))
        globals_writer = AsyncMock()

        with (
            patch("app.api.slack.async_session_maker") as mock_session_maker,
            patch("app.api.slack.collect_referenced_workflows", AsyncMock(return_value={})),
            patch("app.api.slack.get_credentials_context", AsyncMock(return_value={})),
            patch("app.api.slack.get_global_variables_context", AsyncMock(return_value={})),
            patch("app.api.slack.dispatch_workflow", AsyncMock(return_value=execution_result)),
            patch("app.api.slack.upsert_workflow_analytics_snapshot", AsyncMock()),
            patch("app.api.slack._persist_global_variables_from_execution", globals_writer),
            patch("app.api.slack.persist_pending_execution", mint),
        ):
            mock_session = AsyncMock()
            mock_session.__aenter__.return_value = db
            mock_session.__aexit__.return_value = None
            mock_session_maker.return_value = mock_session

            await _execute_workflow_background(
                workflow,
                "slack-node",
                {"event": {"type": "message", "text": "hello"}},
                {"x-slack-request-timestamp": "123"},
            )

        mint.assert_awaited_once()
        kwargs = mint.await_args.kwargs
        self.assertEqual(kwargs["trigger_source"], "Slack")
        self.assertEqual(kwargs["credentials_owner_id"], owner_id)
        self.assertEqual(kwargs["execution_result"], execution_result)
        # The pause writes its own row through the persister, never a bare one here.
        self.assertEqual([row for row in added_rows if isinstance(row, ExecutionHistory)], [])
        globals_writer.assert_not_awaited()
        db.commit.assert_awaited()


class TestSlackInvalidSignature(unittest.IsolatedAsyncioTestCase):
    """Wrong HMAC → 403, workflow not executed."""

    async def test_invalid_signature_returns_403(self) -> None:
        from app.api.slack import slack_webhook

        node_id = str(uuid.uuid4())
        timestamp = str(int(time.time()))
        body_dict = {"type": "message", "event": {}}
        raw_body = json.dumps(body_dict).encode()

        mock_workflow = MagicMock()
        mock_workflow.id = uuid.uuid4()
        mock_workflow.nodes = [
            {"id": node_id, "type": "slackTrigger", "data": {"credentialId": "cred-1"}}
        ]

        request = _make_request(
            raw_body,
            {
                "x-slack-request-timestamp": timestamp,
                "x-slack-signature": "v0=badhash",
                "content-type": "application/json",
            },
        )

        with (
            patch(
                "app.api.slack._find_workflow_by_node_id",
                new=AsyncMock(return_value=mock_workflow),
            ),
            patch(
                "app.api.slack._get_signing_secret",
                new=AsyncMock(return_value="real_secret"),
            ),
        ):
            with self.assertRaises(HTTPException) as ctx:
                await slack_webhook(node_id, request)

        self.assertEqual(ctx.exception.status_code, 403)


class TestSlackReplayAttack(unittest.IsolatedAsyncioTestCase):
    """Timestamp > 5 min old → 403 regardless of otherwise valid signature."""

    async def test_old_timestamp_returns_403(self) -> None:
        from app.api.slack import slack_webhook

        node_id = str(uuid.uuid4())
        signing_secret = "secret"
        old_timestamp = str(int(time.time()) - 400)  # 400 seconds ago, beyond 300s tolerance
        body_dict = {"type": "message", "event": {}}
        raw_body = json.dumps(body_dict).encode()
        signature = _make_signature(signing_secret, old_timestamp, raw_body.decode())

        mock_workflow = MagicMock()
        mock_workflow.id = uuid.uuid4()
        mock_workflow.nodes = [
            {"id": node_id, "type": "slackTrigger", "data": {"credentialId": "cred-1"}}
        ]

        request = _make_request(
            raw_body,
            {
                "x-slack-request-timestamp": old_timestamp,
                "x-slack-signature": signature,
                "content-type": "application/json",
            },
        )

        with (
            patch(
                "app.api.slack._find_workflow_by_node_id",
                new=AsyncMock(return_value=mock_workflow),
            ),
            patch(
                "app.api.slack._get_signing_secret",
                new=AsyncMock(return_value=signing_secret),
            ),
        ):
            with self.assertRaises(HTTPException) as ctx:
                await slack_webhook(node_id, request)

        self.assertEqual(ctx.exception.status_code, 403)


class TestSlackUnknownNode(unittest.IsolatedAsyncioTestCase):
    """node_id not found in any workflow → 404."""

    async def test_unknown_node_id_returns_404(self) -> None:
        from app.api.slack import slack_webhook

        node_id = str(uuid.uuid4())
        body_dict = {"type": "message", "event": {}}
        raw_body = json.dumps(body_dict).encode()
        request = _make_request(raw_body, {"content-type": "application/json"})

        with patch(
            "app.api.slack._find_workflow_by_node_id",
            new=AsyncMock(return_value=None),
        ):
            with self.assertRaises(HTTPException) as ctx:
                await slack_webhook(node_id, request)

        self.assertEqual(ctx.exception.status_code, 404)


class TestSlackFailClosedNoCredential(unittest.IsolatedAsyncioTestCase):
    """Regression for GHSA-pm6h-x3h5-j38h finding H1.

    Slack webhook must reject with 400 when the trigger node has no credentialId.
    Previously this case fell through and triggered the workflow with the owner's
    credentials. Client-facing message is the generic
    "invalid webhook credential configuration" so probing the webhook URL doesn't
    reveal which nodes are misconfigured.
    """

    async def test_no_credential_id_returns_400(self) -> None:
        from app.api.slack import slack_webhook

        node_id = str(uuid.uuid4())
        raw_body = json.dumps({"type": "message", "event": {}}).encode()
        request = _make_request(raw_body, {"content-type": "application/json"})

        mock_workflow = MagicMock()
        mock_workflow.id = uuid.uuid4()
        mock_workflow.nodes = [
            {
                "id": node_id,
                "type": "slackTrigger",
                "data": {},  # no credentialId
            }
        ]

        with (
            patch(
                "app.api.slack._find_workflow_by_node_id",
                new=AsyncMock(return_value=mock_workflow),
            ),
            patch(
                "app.api.slack._execute_workflow_background",
                new=AsyncMock(return_value=None),
            ) as mock_execute_background,
        ):
            with self.assertRaises(HTTPException) as ctx:
                await slack_webhook(node_id, request)

        self.assertEqual(ctx.exception.status_code, 400)
        self.assertEqual(ctx.exception.detail, "invalid webhook credential configuration")
        mock_execute_background.assert_not_awaited()


class TestSlackFailClosedEmptySecret(unittest.IsolatedAsyncioTestCase):
    """Slack webhook must reject with 400 when the credential exists but has an
    empty signing_secret. Previously this case fell through and triggered the
    workflow with the owner's credentials.
    """

    async def test_empty_signing_secret_returns_400(self) -> None:
        from app.api.slack import slack_webhook

        node_id = str(uuid.uuid4())
        credential_id = str(uuid.uuid4())
        raw_body = json.dumps({"type": "message", "event": {}}).encode()
        request = _make_request(raw_body, {"content-type": "application/json"})

        mock_workflow = MagicMock()
        mock_workflow.id = uuid.uuid4()
        mock_workflow.nodes = [
            {
                "id": node_id,
                "type": "slackTrigger",
                "data": {"credentialId": credential_id},
            }
        ]

        with (
            patch(
                "app.api.slack._find_workflow_by_node_id",
                new=AsyncMock(return_value=mock_workflow),
            ),
            patch(
                "app.api.slack._get_signing_secret",
                new=AsyncMock(return_value=""),  # empty secret
            ),
            patch(
                "app.api.slack._execute_workflow_background",
                new=AsyncMock(return_value=None),
            ) as mock_execute_background,
        ):
            with self.assertRaises(HTTPException) as ctx:
                await slack_webhook(node_id, request)

        self.assertEqual(ctx.exception.status_code, 400)
        self.assertEqual(ctx.exception.detail, "invalid webhook credential configuration")
        mock_execute_background.assert_not_awaited()


class TestSlackTriggerEventShape(unittest.TestCase):
    """slackTrigger unwraps Events API envelopes while preserving legacy paths."""

    @staticmethod
    def _events_api_body() -> dict:
        return {
            "type": "event_callback",
            "team_id": "T0123ABCD",
            "event_id": "Ev0123ABCD",
            "authorizations": [{"user_id": "U0BOT", "is_bot": True}],
            "event": {
                "type": "message",
                "text": "hello",
                "user": "U0123ABCD",
                "channel": "C0123ABCD",
                "ts": "1765399999.000100",
                "files": [
                    {"id": "F0FILE001", "name": "claim.pdf"},
                    {"id": "F0FILE002", "name": "notes.txt"},
                ],
            },
        }

    @staticmethod
    def _run_trigger_to_set(event_body: dict, mappings: list[dict[str, str]]) -> tuple[dict, dict]:
        from app.services.workflow_executor import WorkflowExecutor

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
                "data": {"label": "probe", "mappings": mappings},
            },
        ]
        edges = [{"id": "e1", "source": "trigger", "target": "probe"}]
        result = WorkflowExecutor(nodes=nodes, edges=edges, actor_user_id=uuid.uuid4()).execute(
            workflow_id=uuid.uuid4(),
            initial_inputs={"event": event_body, "headers": {"x-slack-request-timestamp": "123"}},
        )
        assert result.status == "success"
        trigger_out = next(r for r in result.node_results if r["node_id"] == "trigger")["output"]
        probe_out = next(r for r in result.node_results if r["node_id"] == "probe")["output"]
        return trigger_out, probe_out

    def test_events_api_body_resolves_documented_and_legacy_paths(self) -> None:
        body = self._events_api_body()
        trigger_out, probe_out = self._run_trigger_to_set(
            body,
            [
                {"key": "text", "value": "$slackEvent.event.text"},
                {"key": "user", "value": "$slackEvent.event.user"},
                {"key": "channel", "value": "$slackEvent.event.channel"},
                {"key": "ts", "value": "$slackEvent.event.ts"},
                {"key": "files", "value": "$slackEvent.event.files"},
                {"key": "type", "value": "$slackEvent.event.type"},
                {"key": "legacy_text", "value": "$slackEvent.event.event.text"},
                {"key": "team_id", "value": "$slackEvent.event.team_id"},
                {"key": "event_id", "value": "$slackEvent.event.event_id"},
                {"key": "authorizations", "value": "$slackEvent.event.authorizations"},
            ],
        )

        self.assertEqual(set(trigger_out), {"event", "headers"})
        self.assertEqual(probe_out["text"], "hello")
        self.assertEqual(probe_out["user"], "U0123ABCD")
        self.assertEqual(probe_out["channel"], "C0123ABCD")
        self.assertEqual(probe_out["ts"], "1765399999.000100")
        self.assertEqual(probe_out["files"], body["event"]["files"])
        self.assertEqual(probe_out["type"], "message")
        self.assertEqual(probe_out["legacy_text"], "hello")
        self.assertEqual(probe_out["team_id"], "T0123ABCD")
        self.assertEqual(probe_out["event_id"], "Ev0123ABCD")
        self.assertEqual(probe_out["authorizations"], body["authorizations"])

    def test_non_event_callback_body_passes_through_unchanged(self) -> None:
        body = {
            "type": "message",
            "team_id": "T0123ABCD",
            "event": {"type": "reaction_added", "text": "nested"},
        }
        trigger_out, probe_out = self._run_trigger_to_set(
            body,
            [
                {"key": "type", "value": "$slackEvent.event.type"},
                {"key": "nested_text", "value": "$slackEvent.event.event.text"},
                {"key": "top_text", "value": "$slackEvent.event.text"},
            ],
        )

        self.assertEqual(trigger_out["event"], body)
        self.assertEqual(probe_out["type"], "message")
        self.assertEqual(probe_out["nested_text"], "nested")
        self.assertIsNone(probe_out["top_text"])

    def test_slack_files_source_of_extracts_same_ids_for_both_shapes(self) -> None:
        from app.services import slack_files

        body = self._events_api_body()
        trigger_out, _ = self._run_trigger_to_set(body, [])

        raw_source = slack_files.source_of("xoxb-test", body)
        unwrapped_source = slack_files.source_of("xoxb-test", trigger_out["event"])

        self.assertEqual(raw_source.file_ids, ["F0FILE001", "F0FILE002"])
        self.assertEqual(unwrapped_source.file_ids, ["F0FILE001", "F0FILE002"])


if __name__ == "__main__":
    unittest.main()
