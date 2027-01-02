"""Detail page checklists: a tick on a page opened with a record is saved for that record only.

The ticks live on the widget workflow's Chart Output node under ``recordData``. Only the
markdown-task endpoints write it; every other save keeps the stored value, and the workflow
snapshots sent to a model leave it out.
"""

import datetime
import json
import unittest
import uuid
from datetime import timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException

from app.api import dashboards as dash_api
from app.api.ai_assistant import (
    AIAssistantRequest,
    AnalyzeWorkflowRequest,
    _build_saved_workflow_payload,
    _build_workflow_full_dsl,
)
from app.api.workflows import update_workflow
from app.db.models import WorkflowVersion
from app.models.dashboard_schemas import (
    MarkdownTaskToggleRequest,
    MarkdownTaskUpdateRequest,
    WidgetDataResponse,
)
from app.models.schemas import WebhookBodyMode, WorkflowAuthType, WorkflowUpdate
from app.services.page_params import page_inputs
from app.services.widget_record_data import (
    keep_stored_record_data,
    stored_record_text,
    with_record_text,
    without_record_data,
)
from app.services.workflow_dsl_prompt import build_assistant_prompt
from app.services.workflow_executor import execute_workflow

CHECKLIST = "- [ ] Call\n- [ ] Invoice"


def _chart(data: dict) -> dict:
    return {"id": "chart", "type": "chartOutput", "data": {"label": "notes", **data}}


def _record_data(**texts: str) -> dict:
    return {record: {"text": text} for record, text in texts.items()}


class WidgetRecordDataTests(unittest.TestCase):
    def test_a_record_text_is_stored_without_touching_the_rest(self) -> None:
        nodes = [
            {"id": "src", "type": "set", "data": {"label": "src"}},
            _chart(
                {
                    "chartType": "text",
                    "valueField": "notes",
                    "recordData": {"GLOBEX-2": {"text": "- [x] Call", "seen": True}},
                }
            ),
        ]

        updated = with_record_text(nodes, "ACME-1", "- [x] Invoice")
        updated = with_record_text(updated, "GLOBEX-2", "- [ ] Call")

        data = updated[1]["data"]
        self.assertEqual(data["valueField"], "notes")
        self.assertNotIn("text", data)
        self.assertEqual(
            data["recordData"],
            {
                "ACME-1": {"text": "- [x] Invoice"},
                # The entry's other keys stay: an object per record leaves room for more.
                "GLOBEX-2": {"text": "- [ ] Call", "seen": True},
            },
        )
        self.assertNotIn("recordData", nodes[1]["data"]["recordData"]["GLOBEX-2"])
        self.assertEqual(nodes[1]["data"]["recordData"]["GLOBEX-2"]["text"], "- [x] Call")
        self.assertEqual(stored_record_text(updated, "ACME-1"), "- [x] Invoice")
        self.assertIsNone(stored_record_text(updated, "INITECH-3"))

    def test_a_save_keeps_the_stored_value(self) -> None:
        stored = [_chart({"chartType": "text", "recordData": _record_data(A="- [x] Call")})]
        cases = {
            "a canvas opened before the tick": [_chart({"chartType": "text", "title": "New"})],
            "a graph that brings its own": [
                _chart({"chartType": "text", "recordData": _record_data(A="forged")})
            ],
        }
        for name, incoming in cases.items():
            with self.subTest(name):
                saved = keep_stored_record_data(incoming, stored)
                self.assertEqual(saved[0]["data"]["recordData"], _record_data(A="- [x] Call"))

    def test_a_save_without_a_stored_value_cannot_add_one(self) -> None:
        incoming = [
            _chart({"chartType": "text", "recordData": _record_data(A="forged")}),
            {"id": "copy", "type": "chartOutput", "data": {"recordData": {}}},
        ]

        saved = keep_stored_record_data(incoming, [_chart({"chartType": "text"})])

        self.assertEqual(
            saved,
            [_chart({"chartType": "text"}), {"id": "copy", "type": "chartOutput", "data": {}}],
        )
        self.assertIn("recordData", incoming[0]["data"])

    def test_the_stored_value_stays_on_the_first_chart_output(self) -> None:
        stored = [_chart({"chartType": "text", "recordData": _record_data(A="- [x] Call")})]
        incoming = [
            {"id": "src", "type": "set", "data": {}},
            {"id": "new-chart", "type": "chartOutput", "data": {"chartType": "text"}},
            {"id": "other", "type": "chartOutput", "data": {"recordData": _record_data(A="x")}},
        ]

        saved = keep_stored_record_data(incoming, stored)

        self.assertEqual(saved[1]["data"]["recordData"], _record_data(A="- [x] Call"))
        self.assertNotIn("recordData", saved[2]["data"])
        self.assertEqual(saved[0], incoming[0])

    def test_an_unchanged_save_stays_equal(self) -> None:
        stored = [_chart({"chartType": "text", "recordData": _record_data(A="- [x] Call")})]

        self.assertEqual(keep_stored_record_data(json.loads(json.dumps(stored)), stored), stored)
        self.assertIsNone(keep_stored_record_data(None, stored))

    def test_a_model_snapshot_leaves_it_out(self) -> None:
        nodes = [
            _chart({"chartType": "text", "text": CHECKLIST, "recordData": _record_data(A="x")})
        ]

        self.assertEqual(
            without_record_data(nodes), [_chart({"chartType": "text", "text": CHECKLIST})]
        )
        self.assertIn("recordData", nodes[0]["data"])
        self.assertIsNone(without_record_data(None))


class ChartOutputRecordTextTests(unittest.TestCase):
    """A run for a record with an entry shows that text instead of the computed markdown."""

    def _payload(self, chart: dict, record: str | None) -> dict:
        nodes = [
            {
                "id": "src",
                "type": "set",
                "data": {
                    "label": "src",
                    "mappings": [{"key": "notes", "value": "- [ ] Upstream call"}],
                },
            },
            _chart(chart),
        ]
        result = execute_workflow(
            workflow_id=uuid.uuid4(),
            nodes=nodes,
            edges=[{"id": "e1", "source": "src", "target": "chart"}],
            inputs=page_inputs(record),
            test_run=True,
        )
        for node_result in result.node_results:
            row = node_result if isinstance(node_result, dict) else vars(node_result)
            if row["node_type"] == "chartOutput":
                return row["output"]
        raise AssertionError("no chart output")

    def test_the_record_entry_replaces_static_text_and_value_field_alike(self) -> None:
        record_data = _record_data(**{"ACME-1": "- [x] Call"})
        for chart in (
            {"chartType": "text", "text": CHECKLIST, "recordData": record_data},
            {"chartType": "text", "valueField": "notes", "recordData": record_data},
        ):
            with self.subTest(chart=chart):
                payload = self._payload(chart, "ACME-1")
                self.assertEqual(payload["text"], "- [x] Call")
                self.assertTrue(payload["text_interactive"])

    def test_a_record_without_an_entry_shows_what_it_shows_today(self) -> None:
        record_data = _record_data(**{"ACME-1": "- [x] Call"})

        static = self._payload(
            {"chartType": "text", "text": CHECKLIST, "recordData": record_data}, "GLOBEX-2"
        )
        upstream = self._payload(
            {"chartType": "text", "valueField": "notes", "recordData": record_data}, "GLOBEX-2"
        )
        dashboard = self._payload(
            {"chartType": "text", "text": CHECKLIST, "recordData": record_data}, None
        )

        self.assertEqual(static["text"], CHECKLIST)
        self.assertEqual(upstream["text"], "- [ ] Upstream call")
        self.assertEqual(dashboard["text"], CHECKLIST)

    def test_other_chart_types_ignore_it(self) -> None:
        payload = self._payload(
            {
                "chartType": "numeric",
                "valueField": "notes",
                "recordData": _record_data(**{"ACME-1": "- [x] Call"}),
            },
            "ACME-1",
        )

        self.assertNotIn("text", payload)


class _User:
    def __init__(self) -> None:
        self.id = uuid.uuid4()


def _response(widget_id: uuid.UUID, text: str) -> WidgetDataResponse:
    return WidgetDataResponse(
        widget_id=widget_id,
        payload={"type": "text", "text": text, "text_interactive": True},
        cached=False,
        computed_at=None,
    )


class RecordChecklistEndpointTests(unittest.IsolatedAsyncioTestCase):
    def _setup(self, chart_data: dict, shown: str, *, record_format: str = "id") -> None:
        self.user = _User()
        self.workflow = MagicMock(id=uuid.uuid4())
        self.workflow.nodes = [{"id": "src", "type": "set", "data": {}}, _chart(chart_data)]
        self.widget = MagicMock(id=uuid.uuid4(), workflow_id=self.workflow.id)
        self.widget.cached_payload = {"type": "text", "text": "dashboard"}
        dashboard = MagicMock(id=uuid.uuid4(), owner_id=self.user.id, record_format=record_format)
        self.db = MagicMock()
        self.db.execute = AsyncMock(
            side_effect=[
                MagicMock(one_or_none=MagicMock(return_value=(self.widget, dashboard))),
                MagicMock(scalar_one_or_none=MagicMock(return_value=self.workflow)),
            ]
        )
        self.db.commit = AsyncMock()
        self.db.refresh = AsyncMock()
        self.compute = AsyncMock(
            side_effect=[_response(self.widget.id, shown), _response(self.widget.id, "after")]
        )

    @property
    def chart_data(self) -> dict:
        return self.workflow.nodes[1]["data"]

    async def _toggle(self, line_index: int, record: str | None) -> WidgetDataResponse:
        with patch.object(dash_api, "compute_widget_data", self.compute):
            return await dash_api.toggle_markdown_task(
                widget_id=self.widget.id,
                body=MarkdownTaskToggleRequest(line_index=line_index, record=record),
                current_user=self.user,
                db=self.db,
            )

    async def _update(self, line_index: int, text: str, record: str | None) -> WidgetDataResponse:
        with patch.object(dash_api, "compute_widget_data", self.compute):
            return await dash_api.update_markdown_task(
                widget_id=self.widget.id,
                body=MarkdownTaskUpdateRequest(line_index=line_index, text=text, record=record),
                current_user=self.user,
                db=self.db,
            )

    async def test_a_tick_on_a_record_page_is_saved_for_that_record(self) -> None:
        # Ticks already saved in `text` carry over to the record's first tick.
        self._setup(
            {"chartType": "text", "text": "- [x] Call\n- [ ] Invoice"}, "- [x] Call\n- [ ] Invoice"
        )

        response = await self._toggle(1, "ACME-1")

        self.assertEqual(self.chart_data["text"], "- [x] Call\n- [ ] Invoice")
        self.assertEqual(
            self.chart_data["recordData"], _record_data(**{"ACME-1": "- [x] Call\n- [x] Invoice"})
        )
        self.assertEqual(response.payload["text"], "after")
        self.assertEqual(
            self.compute.await_args_list[0].kwargs, {"force": False, "record": "ACME-1"}
        )
        self.assertEqual(
            self.compute.await_args_list[1].kwargs, {"force": True, "record": "ACME-1"}
        )
        # The dashboard's own chart is not the record's.
        self.assertEqual(self.widget.cached_payload, {"type": "text", "text": "dashboard"})
        self.db.commit.assert_awaited_once()

    async def test_markdown_from_value_field_keeps_its_field(self) -> None:
        self._setup({"chartType": "text", "valueField": "notes"}, "- [ ] ACME call")

        await self._toggle(0, "ACME-1")

        self.assertEqual(self.chart_data["valueField"], "notes")
        self.assertNotIn("text", self.chart_data)
        self.assertEqual(
            self.chart_data["recordData"], _record_data(**{"ACME-1": "- [x] ACME call"})
        )

    async def test_a_record_with_an_entry_starts_from_its_saved_checklist(self) -> None:
        # The chart computed before the lock can be older than what another instance saved.
        saved = _record_data(**{"ACME-1": "- [x] Call\n- [ ] Invoice", "GLOBEX-2": "- [x] Call"})
        self._setup({"chartType": "text", "text": CHECKLIST, "recordData": saved}, CHECKLIST)

        await self._toggle(1, "ACME-1")

        self.assertEqual(
            self.chart_data["recordData"],
            _record_data(**{"ACME-1": "- [x] Call\n- [x] Invoice", "GLOBEX-2": "- [x] Call"}),
        )
        self.assertEqual(self.chart_data["text"], CHECKLIST)

    async def test_an_edit_on_a_record_page_is_saved_for_that_record(self) -> None:
        self._setup({"chartType": "text", "text": CHECKLIST}, CHECKLIST)

        await self._update(0, "Call back", "ACME-1")

        self.assertEqual(self.chart_data["text"], CHECKLIST)
        self.assertEqual(
            self.chart_data["recordData"],
            _record_data(**{"ACME-1": "- [ ] Call back\n- [ ] Invoice"}),
        )

    async def test_the_workflow_row_is_locked_while_writing(self) -> None:
        self._setup({"chartType": "text", "text": CHECKLIST}, CHECKLIST)

        await self._toggle(0, "ACME-1")

        statement = self.db.execute.await_args_list[1].args[0]
        self.assertIsNotNone(statement._for_update_arg)
        self.assertTrue(statement.get_execution_options().get("populate_existing"))

    async def test_a_record_the_page_does_not_accept_is_rejected_before_any_run(self) -> None:
        for endpoint in ("toggle", "update"):
            with self.subTest(endpoint):
                self._setup(
                    {"chartType": "text", "text": CHECKLIST}, CHECKLIST, record_format="number"
                )
                with self.assertRaises(HTTPException) as caught:
                    if endpoint == "toggle":
                        await self._toggle(0, "ACME-1")
                    else:
                        await self._update(0, "x", "ACME-1")
                self.assertEqual(caught.exception.status_code, 422)
                self.compute.assert_not_awaited()
                self.assertNotIn("recordData", self.chart_data)

    async def test_a_line_that_is_not_a_task_on_the_record_page_is_refused(self) -> None:
        self._setup({"chartType": "text", "valueField": "notes"}, "Intro\n- [ ] ACME call")

        with self.assertRaises(HTTPException) as caught:
            await self._toggle(0, "ACME-1")

        self.assertEqual(caught.exception.status_code, 400)
        self.assertNotIn("recordData", self.chart_data)
        self.db.commit.assert_not_awaited()

    async def test_the_dashboard_without_a_record_keeps_todays_toggle(self) -> None:
        saved = _record_data(**{"ACME-1": "- [x] Call"})
        self._setup({"chartType": "text", "valueField": "notes", "recordData": saved}, CHECKLIST)

        await self._toggle(0, None)

        self.assertEqual(self.chart_data["text"], "- [x] Call\n- [ ] Invoice")
        self.assertNotIn("valueField", self.chart_data)
        self.assertEqual(self.chart_data["recordData"], saved)
        self.assertIsNone(self.widget.cached_payload)
        self.assertEqual(self.compute.await_args_list[1].kwargs, {"force": True})


def _plain_workflow(nodes: list[dict]) -> SimpleNamespace:
    owner_id = uuid.uuid4()
    return SimpleNamespace(
        id=uuid.uuid4(),
        name="Notes",
        description=None,
        nodes=nodes,
        edges=[],
        auth_type=WorkflowAuthType.anonymous,
        auth_header_key=None,
        auth_header_value=None,
        webhook_body_mode=WebhookBodyMode.generic,
        cache_ttl_seconds=None,
        rate_limit_requests=None,
        rate_limit_window_seconds=None,
        sse_enabled=False,
        sse_node_config=None,
        allow_anonymous=True,
        owner_id=owner_id,
        folder_id=None,
        created_at=datetime.datetime.now(timezone.utc),
        updated_at=datetime.datetime.now(timezone.utc),
    )


class RecordDataSaveTests(unittest.IsolatedAsyncioTestCase):
    """Saves other than the markdown-task endpoints keep the stored value."""

    STORED = _record_data(**{"ACME-1": "- [x] Call"})

    async def _canvas_save(self, nodes: list[dict]) -> tuple[SimpleNamespace, AsyncMock]:
        workflow = _plain_workflow(
            [_chart({"chartType": "text", "text": CHECKLIST, "recordData": self.STORED})]
        )
        db = AsyncMock()
        db.execute = AsyncMock(return_value=SimpleNamespace(scalar=lambda: 0))
        db.add = MagicMock()
        db.commit = AsyncMock()
        db.refresh = AsyncMock()
        with (
            patch("app.api.workflows.get_workflow_for_user", AsyncMock(return_value=workflow)),
            patch("app.api.workflows._build_workflow_response", return_value={}),
            patch("app.services.websocket_trigger_service.websocket_trigger_manager.request_sync"),
        ):
            await update_workflow(
                workflow_id=workflow.id,
                workflow_data=WorkflowUpdate(nodes=nodes, edges=[]),
                current_user=SimpleNamespace(id=workflow.owner_id),
                db=db,
            )
        return workflow, db.add

    async def test_a_canvas_save_keeps_the_stored_value(self) -> None:
        workflow, add = await self._canvas_save(
            [_chart({"chartType": "text", "text": CHECKLIST, "title": "Calls"})]
        )

        self.assertEqual(workflow.nodes[0]["data"]["recordData"], self.STORED)
        self.assertEqual(workflow.nodes[0]["data"]["title"], "Calls")
        stored = [call.args[0] for call in add.call_args_list]
        self.assertEqual([type(row) for row in stored].count(WorkflowVersion), 1)

    async def test_a_canvas_save_cannot_write_its_own_value(self) -> None:
        workflow, add = await self._canvas_save(
            [
                _chart(
                    {
                        "chartType": "text",
                        "text": CHECKLIST,
                        "recordData": _record_data(**{"ACME-1": "forged"}),
                    }
                )
            ]
        )

        self.assertEqual(workflow.nodes[0]["data"]["recordData"], self.STORED)
        # Only recordData differed, so nothing changed and Edit History gets no version.
        add.assert_not_called()

    async def test_an_ai_fine_tune_keeps_the_stored_value(self) -> None:
        workflow = MagicMock()
        workflow.nodes = [
            _chart({"chartType": "text", "text": CHECKLIST, "recordData": self.STORED})
        ]
        workflow.edges = []
        widget = MagicMock()
        db = MagicMock(commit=AsyncMock(), refresh=AsyncMock())
        new_nodes = [_chart({"chartType": "text", "text": "- [ ] Rewritten"})]

        with (
            patch.object(dash_api, "checked_widget_chart", AsyncMock(return_value=new_nodes[0])),
            patch.object(dash_api, "_record_chat_workflow_edit_version", AsyncMock(return_value=4)),
        ):
            await dash_api.apply_refined_widget(
                db, widget, workflow, _User(), {"nodes": new_nodes, "edges": []}
            )

        self.assertEqual(workflow.nodes[0]["data"]["text"], "- [ ] Rewritten")
        self.assertEqual(workflow.nodes[0]["data"]["recordData"], self.STORED)

    async def test_a_widget_revert_keeps_the_stored_value(self) -> None:
        user = _User()
        workflow = MagicMock(id=uuid.uuid4())
        workflow.nodes = [
            _chart({"chartType": "text", "text": CHECKLIST, "recordData": self.STORED})
        ]
        workflow.edges = []
        widget = MagicMock(id=uuid.uuid4(), workflow_id=workflow.id, chart_type="text")
        version = MagicMock(
            version_number=3,
            nodes=[_chart({"chartType": "text", "text": "- [ ] Old", "recordData": {}})],
            edges=[],
        )
        dashboard = MagicMock(id=uuid.uuid4(), owner_id=user.id)
        db = MagicMock(commit=AsyncMock(), refresh=AsyncMock())
        db.execute = AsyncMock(
            side_effect=[
                MagicMock(one_or_none=MagicMock(return_value=(widget, dashboard))),
                MagicMock(scalar_one_or_none=MagicMock(return_value=workflow)),
                MagicMock(scalar_one_or_none=MagicMock(return_value=version)),
                MagicMock(scalar=MagicMock(return_value=3)),
            ]
        )

        with (
            patch.object(dash_api, "add_workflow_version", AsyncMock()),
            patch.object(dash_api, "audit"),
            patch.object(dash_api, "_widget_to_response", MagicMock()),
        ):
            await dash_api.revert_widget(
                widget_id=widget.id,
                body=dash_api.WidgetRevertRequest(version_number=3),
                current_user=user,
                db=db,
            )

        self.assertEqual(workflow.nodes[0]["data"]["text"], "- [ ] Old")
        self.assertEqual(workflow.nodes[0]["data"]["recordData"], self.STORED)


class ModelSnapshotTests(unittest.TestCase):
    """Workflow snapshots sent to a model leave per-record checklists out."""

    NODES = [
        _chart(
            {
                "chartType": "text",
                "text": CHECKLIST,
                "recordData": _record_data(**{"ACME-1": "- [x] Private note for ACME"}),
            }
        )
    ]

    def _assert_left_out(self, value: object) -> None:
        dumped = json.dumps(value, default=str)
        self.assertNotIn("recordData", dumped)
        self.assertNotIn("Private note for ACME", dumped)
        self.assertIn("Invoice", dumped)

    def test_the_widget_fine_tune_snapshot(self) -> None:
        workflow = SimpleNamespace(name="Notes", description="", nodes=self.NODES, edges=[])

        self._assert_left_out(dash_api.widget_workflow_snapshot(workflow))

    def test_the_ai_builder_prompt(self) -> None:
        prompt = build_assistant_prompt(
            {"name": "Notes", "nodes": self.NODES, "edges": []}, include_reference=False
        )

        self._assert_left_out(prompt)

    def test_the_canvas_assistant_requests(self) -> None:
        current = {"id": str(uuid.uuid4()), "nodes": self.NODES, "edges": []}
        for request in (
            AIAssistantRequest(
                credential_id=uuid.uuid4(), model="m", message="hi", current_workflow=current
            ),
            AnalyzeWorkflowRequest(credential_id=uuid.uuid4(), model="m", current_workflow=current),
        ):
            with self.subTest(type(request).__name__):
                self._assert_left_out(request.current_workflow)
        self.assertIn("recordData", self.NODES[0]["data"])

    def test_the_chat_workflow_reads(self) -> None:
        workflow = SimpleNamespace(
            id=uuid.uuid4(), name="Notes", description="", nodes=self.NODES, edges=[]
        )

        self._assert_left_out(_build_workflow_full_dsl(workflow))
        self._assert_left_out(
            json.loads(
                _build_saved_workflow_payload(
                    workflow, self.NODES, [], [], {}, status_value="saved"
                )
            )["workflow_preview"]
        )


if __name__ == "__main__":
    unittest.main()
