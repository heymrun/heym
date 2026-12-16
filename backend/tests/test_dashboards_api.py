import datetime
import unittest
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException

from app.api import dashboards as dash_api
from app.api import workflows as workflows_api
from app.models.dashboard_schemas import WidgetCreateRequest, WidgetLayout
from app.services.dashboard_widget_policy import DASHBOARD_WIDGET_BLOCKED_NODE_TYPES
from tests.route_requests import json_request


class _User:
    def __init__(self):
        self.id = uuid.uuid4()


def _dashboard(owner_id):
    return MagicMock(id=uuid.uuid4(), owner_id=owner_id, name="Dashboard")


def _widget_row(widget, owner_id):
    """The widget + dashboard row ``_load_widget_for_user`` looks up first."""
    return MagicMock(one_or_none=MagicMock(return_value=(widget, _dashboard(owner_id))))


def _wire_db_inserts(db):
    """Make a mocked DB assign PKs on flush and column defaults on refresh,
    emulating what PostgreSQL would do for newly added ORM objects."""

    def fake_flush():
        for call in db.add.call_args_list:
            obj = call.args[0]
            if getattr(obj, "id", None) is None:
                obj.id = uuid.uuid4()

    async def fake_flush_async():
        fake_flush()

    async def fake_refresh(obj):
        if getattr(obj, "id", None) is None:
            obj.id = uuid.uuid4()
        if getattr(obj, "position", None) is None:
            obj.position = 0
        obj.updated_at = datetime.datetime.now()

    db.flush = AsyncMock(side_effect=fake_flush_async)
    db.refresh = AsyncMock(side_effect=fake_refresh)


class TestWorkflowListExcludesWidgets(unittest.TestCase):
    def test_list_query_filters_kind_workflow(self):
        # Guard: the source enforces kind == "workflow" on listing queries so that
        # hidden dashboard-widget workflows never appear in the normal workflow lists.
        src = workflows_api.__file__
        with open(src, "r", encoding="utf-8") as fh:
            content = fh.read()
        self.assertIn('Workflow.kind == "workflow"', content)


class TestIsDashboardWidgetWorkflow(unittest.TestCase):
    def test_detects_by_chart_output_node(self):
        from app.services.workflow_dsl_prompt import is_dashboard_widget_workflow

        wf = {"nodes": [{"type": "set"}, {"type": "chartOutput"}]}
        self.assertTrue(is_dashboard_widget_workflow(wf))

    def test_detects_by_kind_flag(self):
        from app.services.workflow_dsl_prompt import is_dashboard_widget_workflow

        self.assertTrue(is_dashboard_widget_workflow({"kind": "dashboard_widget", "nodes": []}))

    def test_normal_workflow_is_false(self):
        from app.services.workflow_dsl_prompt import is_dashboard_widget_workflow

        self.assertFalse(is_dashboard_widget_workflow({"nodes": [{"type": "llm"}]}))
        self.assertFalse(is_dashboard_widget_workflow(None))


class TestSeedWidgetNodes(unittest.TestCase):
    def test_seed_has_no_trigger_or_input_and_ends_in_chart(self):
        nodes, edges = dash_api._seed_widget_nodes("pie")
        types = [n["type"] for n in nodes]
        # Dashboard widgets must not start with a trigger or input node.
        for trigger in DASHBOARD_WIDGET_BLOCKED_NODE_TYPES:
            self.assertNotIn(trigger, types)
        self.assertIn("set", types)
        self.assertIn("chartOutput", types)
        self.assertEqual(nodes[1]["data"]["chartType"], "pie")
        self.assertEqual(len(edges), 1)
        self.assertEqual(edges[0]["source"], nodes[0]["id"])
        self.assertEqual(edges[0]["target"], nodes[1]["id"])


class TestCloneWorkflowGraph(unittest.TestCase):
    def test_deep_copies_graph_and_remaps_connections(self):
        nodes = [
            {"id": "source", "type": "set", "data": {"nested": ["value"]}},
            {"id": "chart", "type": "chartOutput", "data": {}},
        ]
        edges = [{"id": "edge", "source": "source", "target": "chart", "data": {"x": 1}}]

        cloned_nodes, cloned_edges = dash_api._clone_workflow_graph(nodes, edges)

        self.assertNotEqual(cloned_nodes[0]["id"], "source")
        self.assertNotEqual(cloned_nodes[1]["id"], "chart")
        self.assertNotEqual(cloned_edges[0]["id"], "edge")
        self.assertEqual(cloned_edges[0]["source"], cloned_nodes[0]["id"])
        self.assertEqual(cloned_edges[0]["target"], cloned_nodes[1]["id"])
        cloned_nodes[0]["data"]["nested"].append("changed")
        self.assertEqual(nodes[0]["data"]["nested"], ["value"])

    def test_rejects_dangling_edge(self):
        with self.assertRaises(HTTPException) as context:
            dash_api._clone_workflow_graph(
                [{"id": "source", "type": "set"}],
                [{"id": "edge", "source": "source", "target": "missing"}],
            )

        self.assertEqual(context.exception.status_code, 422)


class TestGenerateWidgetDsl(unittest.IsolatedAsyncioTestCase):
    async def test_generate_widget_dsl_passes_trace_context_to_llm(self):
        user = _User()
        credential_id = uuid.uuid4()
        credential = MagicMock()
        credential.id = credential_id
        from app.db.models import CredentialType

        credential.type = CredentialType.openai
        credential.encrypted_config = "enc"
        content = (
            '```json\n{"name": "Signups", "description": "Monthly signups", "nodes": ['
            '{"id": "chart", "type": "chartOutput", "data": {"chartType": "bar"}}], '
            '"edges": []}\n```'
        )
        execute_llm = AsyncMock(return_value={"text": content})

        with (
            patch.object(dash_api, "decrypt_config", return_value={"api_key": "x"}),
            patch.object(dash_api, "execute_llm", execute_llm),
        ):
            result = await dash_api.generate_widget_dsl(
                "show signups",
                credential=credential,
                model="gpt-4o-mini",
                user=user,
                node_label="AI Widget Create",
            )

        self.assertEqual(result["name"], "Signups")
        execute_llm.assert_awaited_once()
        kwargs = execute_llm.await_args.kwargs
        trace_context = kwargs["trace_context"]
        self.assertEqual(kwargs["model"], "gpt-4o-mini")
        self.assertEqual(trace_context.user_id, user.id)
        self.assertEqual(trace_context.credential_id, credential_id)
        self.assertEqual(trace_context.source, "dashboard_widget_ai")
        self.assertEqual(trace_context.node_label, "AI Widget Create")
        self.assertIsNone(trace_context.workflow_id)

    async def test_generate_widget_dsl_links_fine_tune_trace_to_workflow(self):
        user = _User()
        workflow_id = uuid.uuid4()
        credential = MagicMock()
        credential.id = uuid.uuid4()
        from app.db.models import CredentialType

        credential.type = CredentialType.openai
        credential.encrypted_config = "enc"
        execute_llm = AsyncMock(
            return_value={
                "text": (
                    '```json\n{"nodes": ['
                    '{"id": "chart", "type": "chartOutput", "data": {"chartType": "line"}}], '
                    '"edges": []}\n```'
                )
            }
        )

        with (
            patch.object(dash_api, "decrypt_config", return_value={"api_key": "x"}),
            patch.object(dash_api, "execute_llm", execute_llm),
        ):
            await dash_api.generate_widget_dsl(
                "make it line",
                credential=credential,
                model="gpt-4o-mini",
                user=user,
                current_workflow={"nodes": [], "edges": []},
                workflow_id=workflow_id,
                node_label="AI Widget Fine-tune",
            )

        trace_context = execute_llm.await_args.kwargs["trace_context"]
        self.assertEqual(trace_context.node_label, "AI Widget Fine-tune")
        self.assertEqual(trace_context.workflow_id, workflow_id)


class TestCreateWidget(unittest.IsolatedAsyncioTestCase):
    async def test_create_widget_creates_hidden_workflow(self):
        user = _User()
        db = MagicMock()
        dashboard = _dashboard(user.id)
        db.execute = AsyncMock(
            return_value=MagicMock(scalar_one_or_none=MagicMock(return_value=dashboard))
        )
        db.add = MagicMock()
        db.commit = AsyncMock()
        _wire_db_inserts(db)

        body = WidgetCreateRequest(title="Sales", chart_type="bar", layout=WidgetLayout())
        resp = await dash_api.create_widget(
            dashboard_id=dashboard.id, body=body, current_user=user, db=db
        )

        self.assertEqual(resp.title, "Sales")
        self.assertEqual(resp.chart_type, "bar")
        added_kinds = [getattr(c.args[0], "kind", None) for c in db.add.call_args_list]
        self.assertIn("dashboard_widget", added_kinds)
        widget_workflow = db.add.call_args_list[0].args[0]
        self.assertEqual(widget_workflow.owner_id, user.id)


class TestDataTableWidgetNodes(unittest.TestCase):
    def test_reads_the_table_and_shows_the_chosen_columns(self):
        table_id = uuid.uuid4()
        nodes, edges = dash_api._data_table_widget_nodes(table_id, ["vendor_id", "vendor_name"])

        source, chart = nodes
        self.assertEqual(source["type"], "dataTable")
        self.assertEqual(source["data"]["dataTableId"], str(table_id))
        self.assertEqual(source["data"]["dataTableOperation"], "getAll")
        self.assertEqual(source["data"]["dataTableSort"], "created_at")
        self.assertEqual(source["data"]["dataTableLimit"], dash_api.TABLE_WIDGET_ROW_LIMIT)
        self.assertEqual(chart["type"], "chartOutput")
        self.assertEqual(chart["data"]["chartType"], "table")
        self.assertEqual(chart["data"]["dataPath"], "rows")
        self.assertEqual(chart["data"]["columns"], ["vendor_id", "vendor_name"])
        self.assertEqual(
            edges, [{"id": edges[0]["id"], "source": source["id"], "target": chart["id"]}]
        )
        for blocked in DASHBOARD_WIDGET_BLOCKED_NODE_TYPES:
            self.assertNotIn(blocked, [n["type"] for n in nodes])

    def test_the_chart_shows_the_columns_of_the_rows_the_table_returns(self):
        from app.services.chart_payload import build_chart_payload

        nodes, _ = dash_api._data_table_widget_nodes(uuid.uuid4(), ["vendor_id", "vendor_name"])
        get_all = {
            "success": True,
            "operation": "getAll",
            "rows": [
                {
                    "id": "r1",
                    "data": {"vendor_id": "V-1001", "vendor_name": "Acme", "country": "TR"},
                    "created_at": "2026-10-09 10:00:00",
                }
            ],
            "count": 1,
        }

        payload = build_chart_payload(nodes[1]["data"], get_all)

        self.assertEqual(payload["columns"], ["vendor_id", "vendor_name"])
        self.assertEqual(payload["rows"], [["V-1001", "Acme"]])


class TestDetailPageRecordWidgetNodes(unittest.TestCase):
    def test_keeps_only_the_row_of_the_page_record(self):
        nodes, _ = dash_api._data_table_widget_nodes(uuid.uuid4(), ["vendor_name"], "vendor_id")

        source = nodes[0]["data"]
        self.assertEqual(source["dataTableOperation"], "find")
        self.assertEqual(source["dataTableFilter"], '{"vendor_id": "$page.record"}')

    def test_the_filter_reads_the_record_of_the_page_in_a_run(self):
        from app.services.workflow_executor import WorkflowExecutor

        nodes, _ = dash_api._data_table_widget_nodes(uuid.uuid4(), ["vendor_name"], "vendor_id")
        executor = WorkflowExecutor(nodes=[], edges=[], test_mode=True)
        executor.page_params = {"record": "V-1002"}

        resolved = executor.evaluate_message_template(nodes[0]["data"]["dataTableFilter"], {})

        self.assertEqual(resolved, '{"vendor_id": "V-1002"}')


class TestCreateTableWidgetOnDataTable(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.user = _User()
        self.dashboard = _dashboard(self.user.id)
        self.table = MagicMock(
            id=uuid.uuid4(),
            columns=[{"name": "vendor_id"}, {"name": "vendor_name"}, {"name": "country"}],
        )
        self.db = MagicMock()
        self.db.add = MagicMock()
        self.db.commit = AsyncMock()
        _wire_db_inserts(self.db)

    async def _create(self, permission_side_effect, **fields):
        body = WidgetCreateRequest(
            title="Vendors",
            chart_type=fields.pop("chart_type", "table"),
            data_table_id=self.table.id,
            **fields,
        )
        with (
            patch.object(
                dash_api,
                "_get_dashboard_for_user",
                AsyncMock(return_value=(self.dashboard, "write")),
            ),
            patch.object(
                dash_api,
                "get_data_table_with_permission",
                AsyncMock(side_effect=permission_side_effect),
            ) as permission,
        ):
            resp = await dash_api.create_widget(
                dashboard_id=self.dashboard.id, body=body, current_user=self.user, db=self.db
            )
        return resp, permission

    async def test_builds_the_table_from_the_chosen_columns(self):
        resp, _ = await self._create(
            [(self.table, "owner")], columns=[" vendor_id ", "vendor_name", "vendor_id"]
        )

        self.assertEqual(resp.chart_type, "table")
        workflow = self.db.add.call_args_list[0].args[0]
        self.assertEqual(workflow.kind, "dashboard_widget")
        self.assertEqual(workflow.nodes[0]["data"]["dataTableId"], str(self.table.id))
        self.assertEqual(workflow.nodes[1]["data"]["columns"], ["vendor_id", "vendor_name"])

    async def test_the_row_id_is_a_column(self):
        await self._create([(self.table, "read")], columns=["id", "vendor_name"])

        workflow = self.db.add.call_args_list[0].args[0]
        self.assertEqual(workflow.nodes[1]["data"]["columns"], ["id", "vendor_name"])

    async def test_a_detail_page_widget_filters_by_the_page_record(self):
        await self._create(
            [(self.table, "owner")], columns=["vendor_name"], page_record_column="vendor_id"
        )

        workflow = self.db.add.call_args_list[0].args[0]
        self.assertEqual(workflow.nodes[0]["data"]["dataTableOperation"], "find")
        self.assertEqual(
            workflow.nodes[0]["data"]["dataTableFilter"], '{"vendor_id": "$page.record"}'
        )

    async def test_an_unknown_page_record_column_is_refused(self):
        with self.assertRaises(HTTPException) as ctx:
            await self._create(
                [(self.table, "owner")], columns=["vendor_id"], page_record_column="missing"
            )
        self.assertEqual(ctx.exception.status_code, 422)
        self.db.add.assert_not_called()

    async def test_an_unknown_column_is_refused(self):
        with self.assertRaises(HTTPException) as ctx:
            await self._create([(self.table, "owner")], columns=["vendor_id", "missing"])
        self.assertEqual(ctx.exception.status_code, 422)
        self.assertIn("missing", ctx.exception.detail)
        self.db.add.assert_not_called()

    async def test_no_columns_is_refused(self):
        with self.assertRaises(HTTPException) as ctx:
            await self._create([(self.table, "owner")], columns=["  "])
        self.assertEqual(ctx.exception.status_code, 422)
        self.db.add.assert_not_called()

    async def test_only_a_table_reads_a_data_table(self):
        with self.assertRaises(HTTPException) as ctx:
            await self._create([(self.table, "owner")], columns=["vendor_id"], chart_type="bar")
        self.assertEqual(ctx.exception.status_code, 422)
        self.db.add.assert_not_called()

    async def test_a_table_the_user_cannot_read_is_not_found(self):
        with self.assertRaises(HTTPException) as ctx:
            await self._create([None], columns=["vendor_id"])
        self.assertEqual(ctx.exception.status_code, 404)
        self.db.add.assert_not_called()

    async def test_the_dashboard_owner_must_read_the_table(self):
        self.dashboard.owner_id = uuid.uuid4()
        with self.assertRaises(HTTPException) as ctx:
            await self._create([(self.table, "read"), None], columns=["vendor_id"])
        self.assertEqual(ctx.exception.status_code, 400)
        self.db.add.assert_not_called()

    async def test_a_count_card_counts_one_value_of_a_column(self):
        resp, _ = await self._create(
            [(self.table, "owner")], chart_type="text", count_column="country", count_value="TR"
        )

        self.assertEqual(resp.chart_type, "text")
        workflow = self.db.add.call_args_list[0].args[0]
        count, _card, chart = workflow.nodes
        self.assertEqual(count["data"]["dataTableOperation"], "count")
        self.assertEqual(count["data"]["dataTableFilter"], '{"country": "TR"}')
        self.assertEqual(chart["data"]["chartType"], "text")

    async def test_a_count_card_is_a_text_widget(self):
        with self.assertRaises(HTTPException) as ctx:
            await self._create([(self.table, "owner")], count_column="country", count_value="TR")
        self.assertEqual(ctx.exception.status_code, 422)
        self.db.add.assert_not_called()

    async def test_a_count_card_needs_a_known_column_and_a_value(self):
        for fields in (
            {"count_column": "missing", "count_value": "TR"},
            {"count_column": "country", "count_value": " "},
            {"count_column": "country"},
            {"count_column": "country", "count_value": "$vip"},
        ):
            with self.subTest(fields=fields):
                with self.assertRaises(HTTPException) as ctx:
                    await self._create([(self.table, "owner")], chart_type="text", **fields)
                self.assertEqual(ctx.exception.status_code, 422)
        self.db.add.assert_not_called()

    async def test_a_shared_editor_builds_it_when_the_owner_reads_the_table(self):
        self.dashboard.owner_id = uuid.uuid4()
        _, permission = await self._create(
            [(self.table, "read"), (self.table, "owner")], columns=["vendor_id"]
        )

        self.assertEqual(
            [call.args[2] for call in permission.await_args_list],
            [self.user.id, self.dashboard.owner_id],
        )
        workflow = self.db.add.call_args_list[0].args[0]
        self.assertEqual(workflow.owner_id, self.dashboard.owner_id)


class TestCloneWidget(unittest.IsolatedAsyncioTestCase):
    async def test_clone_widget_creates_widget_and_remapped_workflow(self):
        user = _User()
        db = MagicMock()
        widget = MagicMock(
            id=uuid.uuid4(),
            dashboard_id=uuid.uuid4(),
            workflow_id=uuid.uuid4(),
            title="Sales",
            description="Quarterly sales",
            chart_type="bar",
            layout={"x": 2, "y": 3, "w": 4, "h": 5},
            cache_ttl_seconds=120,
            position=2,
            link_dashboard_id=None,
            link_record_field=None,
            link_label_field=None,
        )
        workflow = MagicMock(
            description="Quarterly sales",
            nodes=[
                {"id": "source", "type": "set", "data": {}},
                {"id": "chart", "type": "chartOutput", "data": {}},
            ],
            edges=[{"id": "edge", "source": "source", "target": "chart"}],
        )
        widget_result = _widget_row(widget, user.id)
        workflow_result = MagicMock()
        workflow_result.scalar_one_or_none.return_value = workflow
        db.execute = AsyncMock(side_effect=[widget_result, workflow_result])
        db.add = MagicMock()
        db.commit = AsyncMock()
        _wire_db_inserts(db)

        response = await dash_api.clone_widget(widget.id, current_user=user, db=db)

        self.assertEqual(response.title, "Sales (Copy)")
        self.assertEqual(response.layout.y, 8)
        cloned_workflow = db.add.call_args_list[0].args[0]
        cloned_widget = db.add.call_args_list[1].args[0]
        self.assertEqual(cloned_workflow.name, "Sales (Copy)")
        self.assertEqual(cloned_workflow.owner_id, user.id)
        self.assertNotEqual(cloned_workflow.nodes[0]["id"], "source")
        self.assertEqual(cloned_workflow.edges[0]["source"], cloned_workflow.nodes[0]["id"])
        self.assertEqual(cloned_widget.workflow_id, cloned_workflow.id)
        self.assertEqual(cloned_widget.dashboard_id, widget.dashboard_id)

    async def test_clone_widget_returns_not_found_for_another_users_widget(self):
        db = MagicMock()
        no_grants = MagicMock()
        no_grants.scalars.return_value.all.return_value = []
        db.execute = AsyncMock(side_effect=[_widget_row(MagicMock(), uuid.uuid4()), no_grants])

        with self.assertRaises(HTTPException) as context:
            await dash_api.clone_widget(uuid.uuid4(), current_user=_User(), db=db)

        self.assertEqual(context.exception.status_code, 404)


class TestGeneratedWidgetsReadThePageRecord(unittest.IsolatedAsyncioTestCase):
    async def test_a_record_field_the_model_wrote_is_dropped(self):
        credential = MagicMock(id=uuid.uuid4(), encrypted_config="enc")
        from app.db.models import CredentialType

        credential.type = CredentialType.openai
        content = (
            '{"nodes": [{"id": "find", "type": "dataTable", "data": {"dataTableFilter": '
            '"{\\"vendor_id\\": \\"$page.record.id\\"}"}}, {"id": "chart", '
            '"type": "chartOutput", "data": {"chartType": "table"}}], "edges": []}'
        )

        with (
            patch.object(dash_api, "decrypt_config", return_value={"api_key": "x"}),
            patch.object(dash_api, "execute_llm", AsyncMock(return_value={"text": content})),
        ):
            dsl = await dash_api.generate_widget_dsl(
                "the vendor", credential=credential, model="gpt-4o-mini", user=_User()
            )

        self.assertEqual(
            dsl["nodes"][0]["data"]["dataTableFilter"], '{"vendor_id": "$page.record"}'
        )

    async def test_the_model_learns_how_rows_open_a_detail_page(self):
        user = _User()
        dashboard = _dashboard(user.id)
        dashboard.record_format = "id"
        source_page = uuid.uuid4()
        hidden_page = uuid.uuid4()
        rows = [
            MagicMock(
                dashboard_id=hidden_page,
                link_record_field="secret_code",
                cached_payload={"type": "table", "columns": ["secret_code"], "rows": [["S-1"]]},
            ),
            MagicMock(
                dashboard_id=source_page,
                link_record_field="vendor_id",
                cached_payload={
                    "type": "table",
                    "columns": ["vendor_id", "vendor_name"],
                    "rows": [[None, "Nobody"], ["V-1001", "Acme"]],
                },
            ),
        ]
        db = MagicMock()
        db.execute = AsyncMock(return_value=MagicMock(all=MagicMock(return_value=rows)))

        with patch.object(
            dash_api, "reachable_dashboard_ids", AsyncMock(return_value={source_page})
        ) as reachable:
            context = await dash_api._detail_page_context(db, dashboard, user)

        self.assertEqual(reachable.await_args.args[1], {source_page, hidden_page})
        self.assertIn("row's vendor_id value as $page.record", context)
        self.assertIn('such as "V-1001"', context)
        self.assertIn('{"vendor_id": "$page.record"}', context)
        self.assertNotIn("secret_code", context)

    async def test_a_page_no_table_opens_adds_nothing(self):
        user = _User()
        db = MagicMock()
        db.execute = AsyncMock(return_value=MagicMock(all=MagicMock(return_value=[])))

        self.assertEqual(await dash_api._detail_page_context(db, _dashboard(user.id), user), "")

    async def test_generate_tells_the_model_about_the_detail_page(self):
        user = _User()
        dashboard = _dashboard(user.id)
        db = MagicMock()
        db.execute = AsyncMock(
            return_value=MagicMock(scalar_one_or_none=MagicMock(return_value=dashboard))
        )
        db.add = MagicMock()
        db.commit = AsyncMock()
        _wire_db_inserts(db)
        from app.db.models import CredentialType
        from app.models.dashboard_schemas import AiWidgetRequest

        generate = AsyncMock(
            return_value={"nodes": [{"id": "c", "type": "chartOutput", "data": {}}], "edges": []}
        )
        with (
            patch.object(dash_api, "generate_widget_dsl", generate),
            patch.object(
                dash_api,
                "get_credential_for_user",
                AsyncMock(return_value=MagicMock(type=CredentialType.openai)),
            ),
            patch.object(dash_api, "_detail_page_context", AsyncMock(return_value="DETAIL PAGE")),
        ):
            await dash_api.ai_generate_widget(
                request=json_request(),
                dashboard_id=dashboard.id,
                body=AiWidgetRequest(prompt="the vendor", credential_id=uuid.uuid4(), model="m"),
                current_user=user,
                db=db,
            )

        self.assertEqual(generate.await_args.args[0], "the vendor\n\nDETAIL PAGE")


class TestAiGenerateWidget(unittest.IsolatedAsyncioTestCase):
    async def test_ai_generate_extracts_chart_type(self):
        user = _User()
        db = MagicMock()
        dashboard = _dashboard(user.id)
        db.execute = AsyncMock(
            return_value=MagicMock(scalar_one_or_none=MagicMock(return_value=dashboard))
        )
        db.add = MagicMock()
        db.commit = AsyncMock()
        _wire_db_inserts(db)

        fake_dsl = {
            "nodes": [
                {"id": "a", "type": "set", "data": {}},
                {"id": "b", "type": "chartOutput", "data": {"chartType": "pie"}},
            ],
            "edges": [{"id": "e", "source": "a", "target": "b"}],
        }

        from app.db.models import CredentialType
        from app.models.dashboard_schemas import AiWidgetRequest

        credential = MagicMock(type=CredentialType.openai)

        with (
            patch.object(dash_api, "generate_widget_dsl", AsyncMock(return_value=fake_dsl)),
            patch.object(dash_api, "get_credential_for_user", AsyncMock(return_value=credential)),
        ):
            resp = await dash_api.ai_generate_widget(
                request=json_request(),
                dashboard_id=dashboard.id,
                body=AiWidgetRequest(
                    prompt="show signups by month",
                    credential_id=uuid.uuid4(),
                    model="gpt-4o",
                ),
                current_user=user,
                db=db,
            )
        self.assertEqual(resp.chart_type, "pie")

    async def test_ai_generate_rejects_trigger_nodes(self):
        user = _User()
        db = MagicMock()
        dashboard = _dashboard(user.id)
        db.execute = AsyncMock(
            return_value=MagicMock(scalar_one_or_none=MagicMock(return_value=dashboard))
        )
        db.add = MagicMock()
        db.commit = AsyncMock()
        _wire_db_inserts(db)

        fake_dsl = {
            "nodes": [
                {"id": "a", "type": "textInput", "data": {"label": "input"}},
                {"id": "b", "type": "chartOutput", "data": {"chartType": "pie"}},
            ],
            "edges": [{"id": "e", "source": "a", "target": "b"}],
        }

        from app.db.models import CredentialType
        from app.models.dashboard_schemas import AiWidgetRequest

        credential = MagicMock(type=CredentialType.openai)
        with (
            patch.object(dash_api, "generate_widget_dsl", AsyncMock(return_value=fake_dsl)),
            patch.object(dash_api, "get_credential_for_user", AsyncMock(return_value=credential)),
        ):
            with self.assertRaises(HTTPException) as ctx:
                await dash_api.ai_generate_widget(
                    request=json_request(),
                    dashboard_id=dashboard.id,
                    body=AiWidgetRequest(prompt="anything", credential_id=uuid.uuid4(), model="m"),
                    current_user=user,
                    db=db,
                )

        self.assertEqual(ctx.exception.status_code, 422)
        self.assertIn("input (textInput)", ctx.exception.detail)

    async def test_ai_generate_uses_dsl_name_and_description(self):
        user = _User()
        db = MagicMock()
        dashboard = _dashboard(user.id)
        db.execute = AsyncMock(
            return_value=MagicMock(scalar_one_or_none=MagicMock(return_value=dashboard))
        )
        added: list = []
        db.add = MagicMock(side_effect=lambda obj: added.append(obj))
        db.commit = AsyncMock()
        _wire_db_inserts(db)

        fake_dsl = {
            "name": "Signups by month",
            "description": "Monthly signups bar chart",
            "nodes": [{"id": "b", "type": "chartOutput", "data": {"chartType": "bar"}}],
            "edges": [],
        }

        from app.db.models import CredentialType
        from app.models.dashboard_schemas import AiWidgetRequest

        credential = MagicMock(type=CredentialType.openai)
        with (
            patch.object(dash_api, "generate_widget_dsl", AsyncMock(return_value=fake_dsl)),
            patch.object(dash_api, "get_credential_for_user", AsyncMock(return_value=credential)),
        ):
            resp = await dash_api.ai_generate_widget(
                request=json_request(),
                dashboard_id=dashboard.id,
                body=AiWidgetRequest(prompt="anything", credential_id=uuid.uuid4(), model="m"),
                current_user=user,
                db=db,
            )
        self.assertEqual(resp.title, "Signups by month")
        self.assertEqual(resp.description, "Monthly signups bar chart")
        # the hidden workflow inherits the AI name/description
        workflows = [o for o in added if getattr(o, "kind", None) == "dashboard_widget"]
        self.assertTrue(workflows)
        self.assertEqual(workflows[0].name, "Signups by month")
        self.assertEqual(workflows[0].description, "Monthly signups bar chart")

    async def _generate_titled(self, name: str | None, prompt: str):
        user = _User()
        db = MagicMock()
        dashboard = _dashboard(user.id)
        db.execute = AsyncMock(
            return_value=MagicMock(scalar_one_or_none=MagicMock(return_value=dashboard))
        )
        db.add = MagicMock()
        db.commit = AsyncMock()
        _wire_db_inserts(db)
        fake_dsl = {
            "name": name,
            "nodes": [{"id": "b", "type": "chartOutput", "data": {"chartType": "numeric"}}],
            "edges": [],
        }

        from app.db.models import CredentialType
        from app.models.dashboard_schemas import AiWidgetRequest

        credential = MagicMock(type=CredentialType.openai)
        with (
            patch.object(dash_api, "generate_widget_dsl", AsyncMock(return_value=fake_dsl)),
            patch.object(dash_api, "get_credential_for_user", AsyncMock(return_value=credential)),
        ):
            return await dash_api.ai_generate_widget(
                request=json_request(),
                dashboard_id=dashboard.id,
                body=AiWidgetRequest(prompt=prompt, credential_id=uuid.uuid4(), model="m"),
                current_user=user,
                db=db,
            )

    async def test_ai_generate_title_never_carries_a_data_table_id(self):
        table_id = "b7357f77-9087-467b-a5f2-ac9eaba3a423"
        resp = await self._generate_titled(
            f"discovery_candidates tablosunu (dataTableId: {table_id})", "anything"
        )

        self.assertEqual(resp.title, "Discovery candidates tablosunu")

    async def test_ai_generate_title_falls_back_to_the_first_words_of_the_request(self):
        resp = await self._generate_titled(None, "aktif adayları say")

        self.assertEqual(resp.title, "Aktif adayları say")

    def test_the_builder_is_told_to_name_the_widget_in_a_word_or_two(self):
        self.assertIn("one or two words", dash_api._AI_WIDGET_SUFFIX)
        self.assertIn("never a sentence", dash_api._AI_WIDGET_SUFFIX)


class TestUpdateWidgetSync(unittest.IsolatedAsyncioTestCase):
    def _widget(self, description=None):
        widget = MagicMock()
        widget.id = uuid.uuid4()
        widget.workflow_id = uuid.uuid4()
        widget.title = "Old"
        widget.description = description
        widget.position = 0
        widget.layout = {"x": 0, "y": 0, "w": 4, "h": 4}
        widget.cache_ttl_seconds = 300
        widget.link_dashboard_id = None
        widget.link_record_field = None
        widget.link_label_field = None
        widget.chart_type = "bar"
        return widget

    def _db(self, widget, owner_id, workflow=None):
        results = [_widget_row(widget, owner_id)]
        if workflow is not None:
            results.append(MagicMock(scalar_one_or_none=MagicMock(return_value=workflow)))
        db = MagicMock()
        db.execute = AsyncMock(side_effect=results)
        db.commit = AsyncMock()

        async def fake_refresh(obj):
            obj.updated_at = datetime.datetime.now()

        db.refresh = AsyncMock(side_effect=fake_refresh)
        return db

    async def test_title_change_syncs_to_workflow(self):
        user = _User()
        widget = self._widget()
        workflow = MagicMock(kind="dashboard_widget")
        db = self._db(widget, user.id, workflow)

        from app.models.dashboard_schemas import WidgetUpdateRequest

        resp = await dash_api.update_widget(
            widget_id=widget.id,
            body=WidgetUpdateRequest(title="New", description="Desc"),
            current_user=user,
            db=db,
        )
        self.assertEqual(resp.title, "New")
        self.assertEqual(resp.description, "Desc")
        self.assertEqual(workflow.name, "New")
        self.assertEqual(workflow.description, "Desc")

    async def test_clearing_description_clears_widget_and_hidden_workflow(self):
        user = _User()
        widget = self._widget(description="Tracks daily gross revenue")
        workflow = MagicMock(kind="dashboard_widget", description="Tracks daily gross revenue")
        db = self._db(widget, user.id, workflow)

        from app.models.dashboard_schemas import WidgetUpdateRequest

        resp = await dash_api.update_widget(
            widget_id=widget.id,
            body=WidgetUpdateRequest(description=None),
            current_user=user,
            db=db,
        )
        self.assertIsNone(resp.description)
        self.assertIsNone(widget.description)
        self.assertIsNone(workflow.description)

    async def test_omitting_description_keeps_widget_and_workflow_description(self):
        user = _User()
        widget = self._widget(description="Tracks daily gross revenue")
        workflow = MagicMock(
            kind="dashboard_widget",
            name="Old",
            description="Tracks daily gross revenue",
        )
        db = self._db(widget, user.id, workflow)

        from app.models.dashboard_schemas import WidgetUpdateRequest

        resp = await dash_api.update_widget(
            widget_id=widget.id,
            body=WidgetUpdateRequest(title="Renamed"),
            current_user=user,
            db=db,
        )
        self.assertEqual(resp.description, "Tracks daily gross revenue")
        self.assertEqual(widget.description, "Tracks daily gross revenue")
        self.assertEqual(workflow.name, "Renamed")
        self.assertEqual(workflow.description, "Tracks daily gross revenue")

    async def test_unchanged_description_does_not_query_workflow(self):
        user = _User()
        widget = self._widget(description="Same")
        db = self._db(widget, user.id)

        from app.models.dashboard_schemas import WidgetUpdateRequest

        resp = await dash_api.update_widget(
            widget_id=widget.id,
            body=WidgetUpdateRequest(description="Same"),
            current_user=user,
            db=db,
        )
        self.assertEqual(resp.description, "Same")
        self.assertEqual(db.execute.await_count, 1)

    async def test_clearing_run_widget_description_keeps_workflow_description(self):
        user = _User()
        widget = self._widget(description="Widget note")
        workflow = MagicMock(kind="workflow", name="Old", description="Real workflow description")
        db = self._db(widget, user.id, workflow)

        from app.models.dashboard_schemas import WidgetUpdateRequest

        resp = await dash_api.update_widget(
            widget_id=widget.id,
            body=WidgetUpdateRequest(title="Widget title", description=None),
            current_user=user,
            db=db,
        )
        self.assertIsNone(resp.description)
        self.assertIsNone(widget.description)
        self.assertEqual(workflow.name, "Widget title")
        self.assertEqual(workflow.description, "Real workflow description")

    async def test_setting_run_widget_description_keeps_workflow_description(self):
        user = _User()
        widget = self._widget(description=None)
        workflow = MagicMock(kind="workflow", description="Real workflow description")
        db = self._db(widget, user.id, workflow)

        from app.models.dashboard_schemas import WidgetUpdateRequest

        resp = await dash_api.update_widget(
            widget_id=widget.id,
            body=WidgetUpdateRequest(description="Widget note"),
            current_user=user,
            db=db,
        )
        self.assertEqual(resp.description, "Widget note")
        self.assertEqual(widget.description, "Widget note")
        self.assertEqual(workflow.description, "Real workflow description")


class TestAiRefineWidget(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        # These tests script every database call; the detail page lookup has its own tests.
        self.enterContext(
            patch.object(dash_api, "_detail_page_context", AsyncMock(return_value=""))
        )

    async def test_refine_updates_workflow_and_invalidates_cache(self):
        user = _User()
        widget = MagicMock()
        widget.id = uuid.uuid4()
        widget.workflow_id = uuid.uuid4()
        widget.chart_type = "bar"
        widget.position = 0
        widget.title = "W"
        widget.description = None
        widget.layout = {"x": 0, "y": 0, "w": 4, "h": 4}
        widget.cache_ttl_seconds = 300
        widget.link_dashboard_id = None
        widget.link_record_field = None
        widget.link_label_field = None
        widget.cached_payload = {"old": True}
        widget.cached_at = datetime.datetime.now()
        widget.cached_workflow_version = "v"
        workflow = MagicMock()

        db = MagicMock()
        db.execute = AsyncMock(
            side_effect=[
                _widget_row(widget, user.id),
                MagicMock(scalar_one_or_none=MagicMock(return_value=workflow)),
            ]
        )
        db.commit = AsyncMock()

        async def fake_refresh(obj):
            obj.updated_at = datetime.datetime.now()

        db.refresh = AsyncMock(side_effect=fake_refresh)

        fake_dsl = {
            "nodes": [{"id": "c", "type": "chartOutput", "data": {"chartType": "line"}}],
            "edges": [],
        }

        from app.db.models import CredentialType
        from app.models.dashboard_schemas import AiRefineRequest

        credential = MagicMock(type=CredentialType.openai)
        record_version = AsyncMock()
        generate_dsl = AsyncMock(return_value=fake_dsl)
        with (
            patch.object(dash_api, "generate_widget_dsl", generate_dsl),
            patch.object(dash_api, "get_credential_for_user", AsyncMock(return_value=credential)),
            patch.object(dash_api, "_record_chat_workflow_edit_version", record_version),
        ):
            resp = await dash_api.ai_refine_widget(
                request=json_request(),
                widget_id=widget.id,
                body=AiRefineRequest(
                    prompt="make it a line chart", credential_id=uuid.uuid4(), model="m"
                ),
                current_user=user,
                db=db,
            )
        self.assertEqual(resp.chart_type, "line")
        self.assertEqual(workflow.nodes, fake_dsl["nodes"])
        self.assertIsNone(widget.cached_payload)
        self.assertIsNone(widget.cached_at)
        # AI fine-tune records a pre-edit snapshot so it appears in Edit History.
        record_version.assert_awaited_once()
        self.assertEqual(generate_dsl.await_args.kwargs["workflow_id"], widget.workflow_id)
        self.assertEqual(generate_dsl.await_args.kwargs["node_label"], "AI Widget Fine-tune")

    async def test_a_fix_sees_the_columns_and_values_of_the_widgets_tables(self):
        from app.db.models import CredentialType
        from app.models.dashboard_schemas import AiRefineRequest
        from app.services.dashboard_data_context import ColumnProfile, TableContext

        user = _User()
        widget = MagicMock(id=uuid.uuid4(), workflow_id=uuid.uuid4(), chart_type="bar")
        db = MagicMock()
        db.execute = AsyncMock(
            side_effect=[
                _widget_row(widget, user.id),
                MagicMock(scalar_one_or_none=MagicMock(return_value=MagicMock())),
            ]
        )
        table = TableContext(
            uuid.UUID(int=7),
            "Vendors",
            2,
            [ColumnProfile("security_review_status", "string", [("required", 2)], 1)],
            [],
        )
        loader = AsyncMock(return_value=[table])
        generate_dsl = AsyncMock(side_effect=RuntimeError("stop after the prompt"))
        with (
            patch.object(dash_api, "generate_widget_dsl", generate_dsl),
            patch.object(
                dash_api,
                "get_credential_for_user",
                AsyncMock(return_value=MagicMock(type=CredentialType.openai)),
            ),
            patch.object(dash_api, "load_table_contexts", loader),
        ):
            with self.assertRaises(RuntimeError):
                await dash_api.ai_refine_widget(
                    request=json_request(),
                    widget_id=widget.id,
                    body=AiRefineRequest(
                        prompt="It shows no data. Fix it.",
                        credential_id=uuid.uuid4(),
                        model="m",
                        data_table_ids=[table.id],
                    ),
                    current_user=user,
                    db=db,
                )

        prompt = generate_dsl.await_args.args[0]
        self.assertTrue(prompt.startswith("It shows no data. Fix it."))
        self.assertIn("security_review_status (string): required (2)", prompt)

    async def test_refine_rejects_trigger_nodes(self):
        user = _User()
        widget = MagicMock()
        widget.id = uuid.uuid4()
        widget.workflow_id = uuid.uuid4()
        widget.chart_type = "bar"
        widget.position = 0
        widget.title = "W"
        widget.description = None
        widget.layout = {"x": 0, "y": 0, "w": 4, "h": 4}
        widget.cache_ttl_seconds = 300
        workflow = MagicMock()
        workflow.nodes = [{"id": "c", "type": "chartOutput", "data": {"chartType": "bar"}}]
        workflow.edges = []

        db = MagicMock()
        db.execute = AsyncMock(
            side_effect=[
                _widget_row(widget, user.id),
                MagicMock(scalar_one_or_none=MagicMock(return_value=workflow)),
            ]
        )
        db.commit = AsyncMock()

        fake_dsl = {
            "nodes": [
                {"id": "cron", "type": "cron", "data": {"label": "hourly"}},
                {"id": "c", "type": "chartOutput", "data": {"chartType": "line"}},
            ],
            "edges": [{"id": "e", "source": "cron", "target": "c"}],
        }

        from app.db.models import CredentialType
        from app.models.dashboard_schemas import AiRefineRequest

        credential = MagicMock(type=CredentialType.openai)
        record_version = AsyncMock()
        with (
            patch.object(dash_api, "generate_widget_dsl", AsyncMock(return_value=fake_dsl)),
            patch.object(dash_api, "get_credential_for_user", AsyncMock(return_value=credential)),
            patch.object(dash_api, "_record_chat_workflow_edit_version", record_version),
        ):
            with self.assertRaises(HTTPException) as ctx:
                await dash_api.ai_refine_widget(
                    request=json_request(),
                    widget_id=widget.id,
                    body=AiRefineRequest(prompt="line it", credential_id=uuid.uuid4(), model="m"),
                    current_user=user,
                    db=db,
                )

        self.assertEqual(ctx.exception.status_code, 422)
        self.assertIn("hourly (cron)", ctx.exception.detail)
        record_version.assert_not_awaited()
        db.commit.assert_not_awaited()

    async def test_refine_records_change_history_snapshot(self):
        user = _User()
        widget = MagicMock()
        widget.id = uuid.uuid4()
        widget.workflow_id = uuid.uuid4()
        widget.chart_type = "bar"
        widget.position = 0
        widget.title = "W"
        widget.description = None
        widget.layout = {"x": 0, "y": 0, "w": 4, "h": 4}
        widget.cache_ttl_seconds = 300
        widget.link_dashboard_id = None
        widget.link_record_field = None
        widget.link_label_field = None
        widget.cached_payload = None
        widget.cached_at = None
        workflow = MagicMock()
        workflow.nodes = [{"id": "old", "type": "chartOutput", "data": {"chartType": "bar"}}]
        workflow.edges = []

        db = MagicMock()
        db.execute = AsyncMock(
            side_effect=[
                _widget_row(widget, user.id),
                MagicMock(scalar_one_or_none=MagicMock(return_value=workflow)),
            ]
        )
        db.commit = AsyncMock()

        async def fake_refresh(obj):
            obj.updated_at = datetime.datetime.now()

        db.refresh = AsyncMock(side_effect=fake_refresh)

        fake_dsl = {
            "nodes": [{"id": "c", "type": "chartOutput", "data": {"chartType": "line"}}],
            "edges": [],
        }

        from app.db.models import CredentialType
        from app.models.dashboard_schemas import AiRefineRequest

        credential = MagicMock(type=CredentialType.openai)
        record_version = AsyncMock()
        with (
            patch.object(dash_api, "generate_widget_dsl", AsyncMock(return_value=fake_dsl)),
            patch.object(dash_api, "get_credential_for_user", AsyncMock(return_value=credential)),
            patch.object(dash_api, "_record_chat_workflow_edit_version", record_version),
        ):
            await dash_api.ai_refine_widget(
                request=json_request(),
                widget_id=widget.id,
                body=AiRefineRequest(prompt="line it", credential_id=uuid.uuid4(), model="m"),
                current_user=user,
                db=db,
            )
        # The snapshot must capture the OLD nodes (before the overwrite).
        record_version.assert_awaited_once()
        _, kwargs = record_version.await_args
        self.assertEqual(
            kwargs["old_nodes"],
            [{"id": "old", "type": "chartOutput", "data": {"chartType": "bar"}}],
        )
        self.assertIs(kwargs["workflow"], workflow)


class TestMarkdownTaskToggle(unittest.IsolatedAsyncioTestCase):
    async def test_toggle_updates_static_text_and_returns_payload(self):
        user = _User()
        chart_id = str(uuid.uuid4())
        markdown = "- [ ] Seçenek 2\n- [ ] Seçenek 3"
        workflow = MagicMock()
        workflow.id = uuid.uuid4()
        workflow.nodes = [
            {
                "id": chart_id,
                "type": "chartOutput",
                "data": {"chartType": "text", "text": markdown},
            }
        ]

        widget = MagicMock()
        widget.id = uuid.uuid4()
        widget.workflow_id = workflow.id
        widget.cached_payload = {"type": "text", "text": markdown, "text_interactive": True}
        widget.cached_at = datetime.datetime.now()
        widget.cached_workflow_version = "v"

        db = MagicMock()
        db.execute = AsyncMock(
            side_effect=[
                _widget_row(widget, user.id),
                MagicMock(scalar_one_or_none=MagicMock(return_value=workflow)),
            ]
        )
        db.commit = AsyncMock()
        db.refresh = AsyncMock()

        updated_payload = {
            "type": "text",
            "text": "- [x] Seçenek 2\n- [ ] Seçenek 3",
            "text_interactive": True,
        }
        compute = AsyncMock(
            side_effect=[
                MagicMock(payload={"type": "text", "text": markdown, "text_interactive": True}),
                MagicMock(
                    widget_id=widget.id,
                    payload=updated_payload,
                    cached=False,
                    computed_at=datetime.datetime.now(),
                    error=None,
                ),
            ]
        )

        from app.models.dashboard_schemas import MarkdownTaskToggleRequest

        with patch.object(dash_api, "compute_widget_data", compute):
            resp = await dash_api.toggle_markdown_task(
                widget_id=widget.id,
                body=MarkdownTaskToggleRequest(line_index=0),
                current_user=user,
                db=db,
            )

        self.assertEqual(resp.payload, updated_payload)
        chart_node = workflow.nodes[0]
        self.assertIn("[x]", chart_node["data"]["text"])
        self.assertIsNone(widget.cached_payload)

    async def test_toggle_rejects_plain_dynamic_text(self):
        user = _User()
        workflow = MagicMock()
        workflow.id = uuid.uuid4()
        workflow.nodes = [
            {
                "id": "c",
                "type": "chartOutput",
                "data": {
                    "chartType": "text",
                    "valueField": "message",
                },
            }
        ]

        widget = MagicMock()
        widget.id = uuid.uuid4()
        widget.workflow_id = workflow.id

        db = MagicMock()
        db.execute = AsyncMock(
            side_effect=[
                _widget_row(widget, user.id),
                MagicMock(scalar_one_or_none=MagicMock(return_value=workflow)),
            ]
        )

        compute = AsyncMock(
            return_value=MagicMock(
                payload={
                    "type": "text",
                    "text": "Last run at 19:47",
                    "text_interactive": False,
                }
            )
        )

        from app.models.dashboard_schemas import MarkdownTaskToggleRequest

        with patch.object(dash_api, "compute_widget_data", compute):
            with self.assertRaises(Exception) as ctx:
                await dash_api.toggle_markdown_task(
                    widget_id=widget.id,
                    body=MarkdownTaskToggleRequest(line_index=0),
                    current_user=user,
                    db=db,
                )
        self.assertEqual(ctx.exception.status_code, 400)

    async def test_toggle_value_field_checklist_promotes_to_static_text(self):
        user = _User()
        checklist = "- [ ] Option 1\n- [ ] Option 2\n- [ ] Option 3"
        workflow = MagicMock()
        workflow.id = uuid.uuid4()
        workflow.nodes = [
            {
                "id": "c",
                "type": "chartOutput",
                "data": {
                    "chartType": "text",
                    "valueField": "text",
                },
            }
        ]

        widget = MagicMock()
        widget.id = uuid.uuid4()
        widget.workflow_id = workflow.id
        widget.cached_payload = None
        widget.cached_at = None
        widget.cached_workflow_version = None

        db = MagicMock()
        db.execute = AsyncMock(
            side_effect=[
                _widget_row(widget, user.id),
                MagicMock(scalar_one_or_none=MagicMock(return_value=workflow)),
            ]
        )
        db.commit = AsyncMock()
        db.refresh = AsyncMock()

        updated = "- [x] Option 1\n- [ ] Option 2\n- [ ] Option 3"
        compute = AsyncMock(
            side_effect=[
                MagicMock(
                    payload={
                        "type": "text",
                        "text": checklist,
                        "text_interactive": True,
                    }
                ),
                MagicMock(
                    widget_id=widget.id,
                    payload={"type": "text", "text": updated, "text_interactive": True},
                    cached=False,
                    computed_at=datetime.datetime.now(),
                    error=None,
                ),
            ]
        )

        from app.models.dashboard_schemas import MarkdownTaskToggleRequest

        with patch.object(dash_api, "compute_widget_data", compute):
            await dash_api.toggle_markdown_task(
                widget_id=widget.id,
                body=MarkdownTaskToggleRequest(line_index=0),
                current_user=user,
                db=db,
            )

        chart_data = workflow.nodes[0]["data"]
        self.assertEqual(chart_data["text"], updated)
        self.assertNotIn("valueField", chart_data)


class TestMarkdownTaskUpdate(unittest.IsolatedAsyncioTestCase):
    async def test_update_text_persists_to_workflow(self):
        user = _User()
        markdown = "- [ ] Option 1\n- [ ] Option 2"
        workflow = MagicMock()
        workflow.id = uuid.uuid4()
        workflow.nodes = [
            {
                "id": "c",
                "type": "chartOutput",
                "data": {"chartType": "text", "text": markdown},
            }
        ]

        widget = MagicMock()
        widget.id = uuid.uuid4()
        widget.workflow_id = workflow.id
        widget.cached_payload = None
        widget.cached_at = None
        widget.cached_workflow_version = None

        db = MagicMock()
        db.execute = AsyncMock(
            side_effect=[
                _widget_row(widget, user.id),
                MagicMock(scalar_one_or_none=MagicMock(return_value=workflow)),
            ]
        )
        db.commit = AsyncMock()
        db.refresh = AsyncMock()

        updated_text = "- [ ] Renamed\n- [ ] Option 2"
        compute = AsyncMock(
            side_effect=[
                MagicMock(payload={"type": "text", "text": markdown, "text_interactive": True}),
                MagicMock(
                    widget_id=widget.id,
                    payload={"type": "text", "text": updated_text, "text_interactive": True},
                    cached=False,
                    computed_at=datetime.datetime.now(),
                    error=None,
                ),
            ]
        )

        from app.models.dashboard_schemas import MarkdownTaskUpdateRequest

        with patch.object(dash_api, "compute_widget_data", compute):
            resp = await dash_api.update_markdown_task(
                widget_id=widget.id,
                body=MarkdownTaskUpdateRequest(line_index=0, text="Renamed"),
                current_user=user,
                db=db,
            )

        self.assertEqual(resp.payload["text"], updated_text)
        self.assertEqual(workflow.nodes[0]["data"]["text"], updated_text)

    async def test_update_blank_text_removes_line(self):
        user = _User()
        markdown = "- [ ] One\n- [ ] Two"
        workflow = MagicMock()
        workflow.id = uuid.uuid4()
        workflow.nodes = [
            {
                "id": "c",
                "type": "chartOutput",
                "data": {"chartType": "text", "text": markdown},
            }
        ]

        widget = MagicMock()
        widget.id = uuid.uuid4()
        widget.workflow_id = workflow.id
        widget.cached_payload = None
        widget.cached_at = None
        widget.cached_workflow_version = None

        db = MagicMock()
        db.execute = AsyncMock(
            side_effect=[
                _widget_row(widget, user.id),
                MagicMock(scalar_one_or_none=MagicMock(return_value=workflow)),
            ]
        )
        db.commit = AsyncMock()
        db.refresh = AsyncMock()

        updated_text = "- [ ] Two"
        compute = AsyncMock(
            side_effect=[
                MagicMock(payload={"type": "text", "text": markdown, "text_interactive": True}),
                MagicMock(
                    widget_id=widget.id,
                    payload={"type": "text", "text": updated_text, "text_interactive": True},
                    cached=False,
                    computed_at=datetime.datetime.now(),
                    error=None,
                ),
            ]
        )

        from app.models.dashboard_schemas import MarkdownTaskUpdateRequest

        with patch.object(dash_api, "compute_widget_data", compute):
            await dash_api.update_markdown_task(
                widget_id=widget.id,
                body=MarkdownTaskUpdateRequest(line_index=0, text=""),
                current_user=user,
                db=db,
            )

        self.assertEqual(workflow.nodes[0]["data"]["text"], updated_text)

    async def test_update_rejects_non_interactive_text(self):
        user = _User()
        workflow = MagicMock()
        workflow.id = uuid.uuid4()
        workflow.nodes = [
            {
                "id": "c",
                "type": "chartOutput",
                "data": {"chartType": "text", "valueField": "message"},
            }
        ]

        widget = MagicMock()
        widget.id = uuid.uuid4()
        widget.workflow_id = workflow.id

        db = MagicMock()
        db.execute = AsyncMock(
            side_effect=[
                _widget_row(widget, user.id),
                MagicMock(scalar_one_or_none=MagicMock(return_value=workflow)),
            ]
        )

        compute = AsyncMock(
            return_value=MagicMock(
                payload={
                    "type": "text",
                    "text": "Last run at 19:47",
                    "text_interactive": False,
                }
            )
        )

        from app.models.dashboard_schemas import MarkdownTaskUpdateRequest

        with patch.object(dash_api, "compute_widget_data", compute):
            with self.assertRaises(Exception) as ctx:
                await dash_api.update_markdown_task(
                    widget_id=widget.id,
                    body=MarkdownTaskUpdateRequest(line_index=0, text="New"),
                    current_user=user,
                    db=db,
                )
        self.assertEqual(ctx.exception.status_code, 400)
