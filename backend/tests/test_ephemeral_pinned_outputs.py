"""Tests for ephemeral pinned outputs on editor streaming test runs."""

from __future__ import annotations

import json
import unittest
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import Request

from app.api.workflows import execute_workflow_stream, parse_execute_request
from app.db.models import WorkflowAuthType
from app.services.workflow_executor import WorkflowExecutor, execute_workflow_streaming


class _ScalarResult:
    def __init__(self, value: object) -> None:
        self._value = value

    def scalar_one_or_none(self) -> object:
        return self._value


def _request(
    *,
    method: str = "POST",
    query: bytes = b"",
    body: object = None,
    headers: list[tuple[bytes, bytes]] | None = None,
    path: str = "/api/workflows/x/execute/stream",
) -> Request:
    payload = json.dumps(body).encode() if body is not None else b""

    async def receive() -> dict[str, object]:
        return {"type": "http.request", "body": payload, "more_body": False}

    base_headers: list[tuple[bytes, bytes]] = [
        (b"host", b"heym.example"),
        (b"content-type", b"application/json"),
    ]
    if headers:
        base_headers.extend(headers)

    return Request(
        {
            "type": "http",
            "method": method,
            "scheme": "https",
            "server": ("heym.example", 443),
            "path": path,
            "headers": base_headers,
            "query_string": query,
        },
        receive,
    )


def _workflow(**overrides: object) -> SimpleNamespace:
    values: dict[str, object] = {
        "id": uuid.uuid4(),
        "owner_id": uuid.uuid4(),
        "name": "Sample workflow",
        "kind": "workflow",
        "nodes": [
            {"id": "n1", "type": "set", "data": {"label": "step1", "value": "live-value"}},
            {
                "id": "n2",
                "type": "output",
                "data": {"label": "out", "message": "$step1.value"},
            },
        ],
        "edges": [{"id": "e1", "source": "n1", "target": "n2"}],
        "rate_limit_requests": None,
        "rate_limit_window_seconds": None,
        "cache_ttl_seconds": None,
        "sse_enabled": True,
        "sse_node_config": {},
        "http_method": "POST",
        "auth_type": WorkflowAuthType.anonymous,
        "auth_header_key": None,
        "concurrency_limit": None,
        "workflow_timeout_seconds": None,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


class ParseExecuteRequestTests(unittest.IsolatedAsyncioTestCase):
    async def test_envelope_header_unwraps_generic_list_body_and_pins(self) -> None:
        req = _request(
            query=b"test_run=true",
            body={
                "inputs": [{"id": 1}, {"id": 2}],
                "test_run": True,
                "pinned_outputs": {"n1": {"value": "pinned-from-history"}},
            },
            headers=[(b"x-heym-execute-envelope", b"1")],
        )
        parsed = await parse_execute_request(req)
        self.assertEqual(parsed.raw_body, [{"id": 1}, {"id": 2}])
        self.assertTrue(parsed.test_run)
        self.assertEqual(parsed.pinned_outputs, {"n1": {"value": "pinned-from-history"}})

    async def test_plain_generic_body_without_envelope_is_untouched(self) -> None:
        req = _request(
            query=b"test_run=true",
            body={"event": "order.created", "amount": 42},
        )
        parsed = await parse_execute_request(req)
        self.assertEqual(parsed.raw_body, {"event": "order.created", "amount": 42})
        self.assertIsNone(parsed.pinned_outputs)


class WorkflowExecutorEphemeralPinTests(unittest.TestCase):
    def test_ephemeral_pin_replays_output_in_test_mode_without_mutating_node(self) -> None:
        nodes = [
            {
                "id": "n1",
                "type": "throwError",
                "data": {"label": "step1", "errorMessage": "should not run"},
            },
            {
                "id": "n2",
                "type": "output",
                "data": {"label": "out", "message": "$step1.greeting"},
            },
        ]
        edges = [{"id": "e1", "source": "n1", "target": "n2"}]

        executor = WorkflowExecutor(
            nodes,
            edges,
            test_mode=True,
            ephemeral_pinned_outputs={"n1": {"greeting": "hello-from-history"}},
        )
        result = executor.execute(uuid.uuid4(), {})
        self.assertEqual(result.status, "success")
        self.assertEqual(result.outputs["out"]["result"], "hello-from-history")
        self.assertNotIn("pinnedData", nodes[0]["data"])

    def test_manual_pinned_data_takes_precedence_over_ephemeral_pin(self) -> None:
        nodes = [
            {
                "id": "n1",
                "type": "set",
                "data": {
                    "label": "step1",
                    "value": "live",
                    "pinnedData": {"value": "manual-pin"},
                },
            },
            {
                "id": "n2",
                "type": "output",
                "data": {"label": "out", "message": "$step1.value"},
            },
        ]
        edges = [{"id": "e1", "source": "n1", "target": "n2"}]

        executor = WorkflowExecutor(
            nodes,
            edges,
            test_mode=True,
            ephemeral_pinned_outputs={"n1": {"value": "ephemeral-pin"}},
        )
        result = executor.execute(uuid.uuid4(), {})
        self.assertEqual(result.status, "success")
        self.assertEqual(result.outputs["out"]["result"], "manual-pin")

    def test_ephemeral_pin_ignored_when_test_mode_is_false(self) -> None:
        nodes = [
            {
                "id": "n1",
                "type": "set",
                "data": {
                    "label": "step1",
                    "mappings": [{"key": "value", "value": "live-value"}],
                },
            },
            {
                "id": "n2",
                "type": "output",
                "data": {"label": "out", "message": "$step1.value"},
            },
        ]
        edges = [{"id": "e1", "source": "n1", "target": "n2"}]

        executor = WorkflowExecutor(
            nodes,
            edges,
            test_mode=False,
            ephemeral_pinned_outputs={"n1": {"value": "ephemeral-pin"}},
        )
        result = executor.execute(uuid.uuid4(), {})
        self.assertEqual(result.status, "success")
        self.assertEqual(result.outputs["out"]["result"], "live-value")

    def test_ephemeral_pin_on_condition_preserves_branch_skipping(self) -> None:
        nodes = [
            {
                "id": "cond",
                "type": "condition",
                "data": {"label": "check", "expression": "false"},
            },
            {
                "id": "yes_out",
                "type": "output",
                "data": {"label": "yesOut", "message": "took-true"},
            },
            {
                "id": "no_out",
                "type": "output",
                "data": {"label": "noOut", "message": "took-false"},
            },
        ]
        edges = [
            {"id": "e1", "source": "cond", "sourceHandle": "true", "target": "yes_out"},
            {"id": "e2", "source": "cond", "sourceHandle": "false", "target": "no_out"},
        ]

        events = list(
            execute_workflow_streaming(
                workflow_id=uuid.uuid4(),
                nodes=nodes,
                edges=edges,
                inputs={},
                test_run=True,
                ephemeral_pinned_outputs={"cond": {"branch": "true", "result": True}},
            )
        )
        complete = next(e for e in events if e.get("type") == "execution_complete")
        self.assertEqual(complete["status"], "success")
        self.assertIn("yesOut", complete["outputs"])
        self.assertNotIn("noOut", complete["outputs"])

    def test_ephemeral_pin_on_switch_skips_the_cases_it_did_not_take(self) -> None:
        nodes = [
            {
                "id": "sw",
                "type": "switch",
                "data": {"label": "route", "expression": "unused", "cases": ["a", "b"]},
            },
            {"id": "out_a", "type": "output", "data": {"label": "outA", "message": "took-a"}},
            {"id": "out_b", "type": "output", "data": {"label": "outB", "message": "took-b"}},
            {"id": "out_d", "type": "output", "data": {"label": "outD", "message": "took-default"}},
        ]
        edges = [
            {"id": "e1", "source": "sw", "sourceHandle": "case-0", "target": "out_a"},
            {"id": "e2", "source": "sw", "sourceHandle": "case-1", "target": "out_b"},
            {"id": "e3", "source": "sw", "sourceHandle": "default", "target": "out_d"},
        ]

        events = list(
            execute_workflow_streaming(
                workflow_id=uuid.uuid4(),
                nodes=nodes,
                edges=edges,
                inputs={},
                test_run=True,
                ephemeral_pinned_outputs={"sw": {"branch": "case-1"}},
            )
        )
        complete = next(e for e in events if e.get("type") == "execution_complete")
        self.assertEqual(complete["status"], "success")
        self.assertIn("outB", complete["outputs"])
        self.assertNotIn("outA", complete["outputs"])
        self.assertNotIn("outD", complete["outputs"])

    def test_ephemeral_error_pin_with_error_branch_replays_as_error_branch(self) -> None:
        nodes = [
            {
                "id": "fail1",
                "type": "set",
                "data": {
                    "label": "wouldSucceedIfExecuted",
                    "mappings": [{"key": "ok", "value": "should-not-run"}],
                    "onErrorEnabled": True,
                },
            },
        ]

        executor = WorkflowExecutor(
            nodes,
            [],
            test_mode=True,
            ephemeral_pinned_outputs={
                "fail1": {
                    "__ephemeral_pin_error__": True,
                    "error": "Random failure triggered",
                    "output": {"httpStatusCode": 500},
                },
            },
        )
        result = executor.execute(uuid.uuid4(), {})
        fail_row = next(r for r in result.node_results if r["node_id"] == "fail1")
        self.assertEqual(fail_row["status"], "success")
        self.assertEqual(fail_row["output"], {"httpStatusCode": 500, "_errorBranch": True})

    def test_ephemeral_error_pin_replays_error_without_running_handler(self) -> None:
        nodes = [
            {
                "id": "n1",
                "type": "set",
                "data": {"label": "step1", "mappings": [{"key": "ok", "value": "yes"}]},
            },
            {
                "id": "fail1",
                "type": "set",
                "data": {
                    "label": "wouldSucceedIfExecuted",
                    "mappings": [{"key": "ok", "value": "should-not-run"}],
                },
            },
        ]
        edges = [{"id": "e1", "source": "n1", "target": "fail1"}]

        events = list(
            execute_workflow_streaming(
                workflow_id=uuid.uuid4(),
                nodes=nodes,
                edges=edges,
                inputs={},
                test_run=True,
                ephemeral_pinned_outputs={
                    "n1": {"ok": "pinned"},
                    "fail1": {
                        "__ephemeral_pin_error__": True,
                        "error": "Random failure triggered",
                        "output": {"httpStatusCode": 500},
                    },
                },
            )
        )
        complete = next(e for e in events if e.get("type") == "execution_complete")
        self.assertEqual(complete["status"], "error")
        fail_row = next(r for r in complete["node_results"] if r["node_id"] == "fail1")
        self.assertEqual(fail_row["status"], "error")
        self.assertEqual(fail_row["error"], "Random failure triggered")
        self.assertEqual(fail_row["output"], {"httpStatusCode": 500})


class StreamEndpointEphemeralPinAuthTests(unittest.IsolatedAsyncioTestCase):
    async def _run_stream(
        self,
        *,
        session_user: SimpleNamespace | None,
        has_access: bool,
    ) -> dict[str, object]:
        workflow = _workflow()
        db = AsyncMock()
        db.execute = AsyncMock(return_value=_ScalarResult(workflow))
        req = _request(
            query=b"test_run=true",
            body={
                "inputs": {"text": "hello"},
                "test_run": True,
                "pinned_outputs": {"n1": {"value": "from-history"}},
            },
            headers=[(b"x-heym-execute-envelope", b"1")],
        )
        captured: dict[str, object] = {}

        def _fake_stream(**kwargs: object):
            captured.update(kwargs)
            yield {
                "type": "execution_complete",
                "workflow_id": str(workflow.id),
                "status": "success",
                "outputs": {},
                "execution_time_ms": 1.0,
                "node_results": [],
            }

        with (
            patch(
                "app.api.workflows.validate_workflow_auth",
                new=AsyncMock(return_value=session_user),
            ),
            patch(
                "app.api.workflows.user_has_workflow_access",
                new=AsyncMock(return_value=has_access),
            ),
            patch(
                "app.api.workflows.collect_referenced_workflows",
                new=AsyncMock(return_value={}),
            ),
            patch(
                "app.api.workflows.get_credentials_context",
                new=AsyncMock(return_value={}),
            ),
            patch(
                "app.api.workflows.get_global_variables_context",
                new=AsyncMock(return_value={}),
            ),
            patch(
                "app.api.workflows.execute_workflow_streaming",
                side_effect=_fake_stream,
            ),
            patch(
                "app.api.workflows.persist_stream_execution_result",
                new=AsyncMock(),
            ),
            patch(
                "app.api.workflows.register_execution",
                return_value=MagicMock(),
            ),
            patch("app.api.workflows.clear_active_execution"),
            patch("app.api.workflows.complete_active_execution"),
        ):
            response = await execute_workflow_stream(
                workflow_id=workflow.id,
                request=req,
                current_user=session_user,
                db=db,
            )
            async for _chunk in response.body_iterator:
                pass
        return captured

    async def test_unauthenticated_caller_cannot_inject_pinned_outputs(self) -> None:
        captured = await self._run_stream(session_user=None, has_access=False)
        self.assertFalse(captured["test_run"])
        self.assertIsNone(captured["ephemeral_pinned_outputs"])

    async def test_authenticated_editor_passes_ephemeral_pinned_outputs(self) -> None:
        editor = SimpleNamespace(id=uuid.uuid4(), email="editor@example.com", name="Editor")
        captured = await self._run_stream(session_user=editor, has_access=True)
        self.assertTrue(captured["test_run"])
        self.assertEqual(
            captured["ephemeral_pinned_outputs"],
            {"n1": {"value": "from-history"}},
        )

    def test_rerun_trigger_source_is_internal_stream_source(self) -> None:
        from app.api.workflows import _INTERNAL_STREAM_TRIGGER_SOURCES

        self.assertIn("RERUN", _INTERNAL_STREAM_TRIGGER_SOURCES)
