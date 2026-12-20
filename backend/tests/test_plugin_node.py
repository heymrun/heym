import json
import unittest
import uuid
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from app.services import plugin_loader
from app.services.expression_evaluator import (
    ExpressionEvaluatorService,
    build_eval_context,
    build_vars_context,
)
from app.services.node_execution.base import NodeExecutionContext
from app.services.node_execution.nodes import plugin_node, plugin_trigger_node
from app.services.workflow_executor import WorkflowExecutor

_MULTINODE_MANIFEST = {
    "id": "ikv",
    "name": "IKV",
    "version": "1.0.0",
    "description": "test",
    "nodes": [
        {"key": "ikvTrigger", "name": "ikvTrigger", "kind": "trigger", "function": "trigger"},
        {"key": "ikvPublisher", "name": "ikvPublisher", "kind": "action", "function": "run"},
    ],
}

_HANDLER = (
    "def trigger(config, ctx):\n"
    "    return {'value': config.get('seed', 0)}\n"
    "\n"
    "def run(inputs, config, ctx):\n"
    "    return {'text': str(config['text']).upper()}\n"
)

_ECHO_MANIFEST = {
    "id": "echo-plugin",
    "name": "Echo Plugin",
    "version": "1.0.0",
    "description": "echo test plugin",
    "nodes": [
        {
            "key": "echoTrigger",
            "name": "Echo Trigger",
            "kind": "trigger",
            "function": "echo_trigger",
            "fields": [
                {"key": "auth", "label": "Auth", "type": "string"},
                {"key": "full", "label": "Full", "type": "string"},
                {"key": "items", "label": "Items", "type": "string"},
                {"key": "apiKey", "label": "API Key", "type": "string", "secret": True},
                {
                    "key": "mode",
                    "label": "Mode",
                    "type": "select",
                    "options": [{"label": "Default", "value": "default"}],
                },
            ],
        },
        {
            "key": "echoAction",
            "name": "Echo Action",
            "kind": "action",
            "function": "echo_action",
            "fields": [
                {"key": "auth", "label": "Auth", "type": "string"},
                {"key": "full", "label": "Full", "type": "string"},
                {"key": "signedUp", "label": "Signed Up", "type": "string"},
                {"key": "multiline", "label": "Multiline", "type": "string"},
                {"key": "items", "label": "Items", "type": "string"},
                {"key": "count", "label": "Count", "type": "string"},
                {"key": "eqCheck", "label": "Eq Check", "type": "string"},
                {"key": "sumCheck", "label": "Sum Check", "type": "string"},
                {"key": "mulCheck", "label": "Mul Check", "type": "string"},
                {"key": "concatCheck", "label": "Concat Check", "type": "string"},
                {"key": "inCheck", "label": "In Check", "type": "string"},
                {"key": "price", "label": "Price", "type": "string"},
                {"key": "passwordLiteral", "label": "Password Literal", "type": "string"},
                {"key": "plain", "label": "Plain", "type": "string"},
                {"key": "empty", "label": "Empty", "type": "string"},
                {"key": "apiKey", "label": "API Key", "type": "string", "secret": True},
                {
                    "key": "mode",
                    "label": "Mode",
                    "type": "select",
                    "options": [{"label": "Default", "value": "default"}],
                },
            ],
        },
    ],
}

_ECHO_HANDLER = (
    "def echo_trigger(config, ctx):\n"
    "    return {'config': config}\n"
    "\n"
    "def echo_action(inputs, config, ctx):\n"
    "    return {'config': config}\n"
)

_LEGACY_MANIFEST = {
    "id": "legacy-echo",
    "name": "Legacy Echo",
    "version": "1.0.0",
    "kind": "action",
    "description": "legacy single-node plugin",
    "fields": [
        {"key": "header", "label": "Header", "type": "string"},
        {"key": "secretToken", "label": "Secret Token", "type": "string", "secret": True},
    ],
}

_LEGACY_HANDLER = "def run(inputs, config, ctx):\n    return {'config': config}\n"


def _write_package(
    root: Path,
    plugin_id: str = "ikv",
    manifest: dict | None = None,
    handler: str = _HANDLER,
) -> None:
    pdir = root / plugin_id
    pdir.mkdir(parents=True)
    (pdir / "plugin.json").write_text(json.dumps(manifest or _MULTINODE_MANIFEST))
    (pdir / "handler.py").write_text(handler)


def _ctx(node_data: dict, inputs: dict) -> NodeExecutionContext:
    executor = SimpleNamespace(
        resolve_expression=lambda value, *_a, **_k: value,
        _first_visible_input=lambda i: next(iter(i.values()), None),
    )
    return NodeExecutionContext(
        executor=executor,
        node_id="n1",
        inputs=inputs,
        allow_branch_skip=False,
        start_time=0.0,
        node={"id": "n1"},
        node_type=node_data.get("_type", "plugin"),
        node_data=node_data,
        node_label="plugin1",
    )


class PluginNodeTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        plugin_loader.clear_cache()
        enabled = patch.object(plugin_loader.settings, "plugins_enabled", True)
        enabled.start()
        self.addCleanup(enabled.stop)
        _write_package(self.root)
        _write_package(
            self.root, plugin_id="echo-plugin", manifest=_ECHO_MANIFEST, handler=_ECHO_HANDLER
        )
        _write_package(
            self.root, plugin_id="legacy-echo", manifest=_LEGACY_MANIFEST, handler=_LEGACY_HANDLER
        )

    def test_action_node_runs_named_function(self) -> None:
        ctx = _ctx(
            {"pluginId": "ikv", "pluginNodeKey": "ikvPublisher", "config": {"text": "hi"}},
            {"in": {"v": 1}},
        )
        with patch.object(plugin_node.plugin_store, "plugins_root", return_value=self.root):
            output = plugin_node.execute(ctx)
        self.assertEqual(output, {"text": "HI"})

    def test_trigger_node_runs_named_function(self) -> None:
        ctx = _ctx({"pluginId": "ikv", "pluginNodeKey": "ikvTrigger", "config": {"seed": 1}}, {})
        with patch.object(plugin_trigger_node.plugin_store, "plugins_root", return_value=self.root):
            output = plugin_trigger_node.execute(ctx)
        self.assertEqual(output, {"value": 1})

    def test_falls_back_to_first_node_of_kind_without_key(self) -> None:
        ctx = _ctx({"pluginId": "ikv", "config": {"text": "yo"}}, {})
        with patch.object(plugin_node.plugin_store, "plugins_root", return_value=self.root):
            output = plugin_node.execute(ctx)
        self.assertEqual(output, {"text": "YO"})

    def test_action_config_matches_expression_evaluator_service(self) -> None:
        src_body = {"first": "Ada", "last": "Lovelace", "count": 2, "two": 2, "items": [1, 2]}
        templates = {
            "auth": ("Bearer $src.first", "Bearer Ada"),
            "full": ("$src.first $src.last", "Ada Lovelace"),
            "signedUp": ("$src.first signed up", "Ada signed up"),
            "multiline": ("Hello $src.first\nCount: $src.count", "Hello Ada\nCount: 2"),
            "items": ("$src.items", [1, 2]),
            "count": ("$src.count", 2),
        }
        nodes = [
            {"id": "src", "type": "textInput", "data": {"label": "src"}},
            {
                "id": "p1",
                "type": "plugin",
                "data": {
                    "label": "echo",
                    "pluginId": "echo-plugin",
                    "pluginNodeKey": "echoAction",
                    "config": {key: tpl for key, (tpl, _exp) in templates.items()},
                },
            },
        ]
        edges = [{"id": "e1", "source": "src", "target": "p1"}]
        workflow_id = uuid.uuid4()

        with patch.object(plugin_node.plugin_store, "plugins_root", return_value=self.root):
            result = WorkflowExecutor(nodes=nodes, edges=edges, workflow_id=workflow_id).execute(
                workflow_id, {"body": src_body}
            )

        self.assertEqual(result.status, "success")
        received_config = next(r["output"] for r in result.node_results if r["node_id"] == "p1")[
            "config"
        ]
        canvas = [
            {"node_id": r["node_id"], "label": r["node_label"], "output": r["output"]}
            for r in result.node_results
        ]
        eval_context = build_eval_context(
            nodes,
            canvas,
            workflow_edges=edges,
            current_node_id="p1",
            initial_inputs={"body": src_body},
        )
        service = ExpressionEvaluatorService(
            workflow_nodes=nodes,
            workflow_edges=edges,
            vars_context=build_vars_context(
                nodes, canvas, workflow_edges=edges, current_node_id="p1"
            ),
            workflow_id=workflow_id,
        )

        for key, (template, expected) in templates.items():
            with self.subTest(key=key):
                evaluated = service.evaluate(template, eval_context, current_node_id="p1")
                self.assertIsNone(evaluated.error)
                self.assertEqual(received_config[key], expected)
                self.assertEqual(received_config[key], evaluated.result)
                self.assertIs(type(received_config[key]), type(evaluated.result))

    def test_action_run_guards_preserve_existing_expression_and_field_rules(self) -> None:
        src_body = {"first": "Ada", "last": "Lovelace", "count": 2, "two": 2, "items": [1, 2]}
        config = {
            "eqCheck": "$src.count == $src.two",
            "sumCheck": "$src.count + $src.two",
            "mulCheck": "$src.count * $src.two",
            "concatCheck": "$src.first + ' ' + $src.last",
            "inCheck": "$src.count in $src.items",
            "price": "Price is $5.99",
            "passwordLiteral": "Pa$$w0rd",
            "plain": "hello",
            "empty": "",
            "apiKey": "Secret$now",
            "mode": "Bearer $src.first",
            "undeclared": "Bearer $src.first",
            "undeclaredMulti": "$src.first $src.last",
        }
        nodes = [
            {"id": "src", "type": "textInput", "data": {"label": "src"}},
            {
                "id": "p1",
                "type": "plugin",
                "data": {
                    "label": "echo",
                    "pluginId": "echo-plugin",
                    "pluginNodeKey": "echoAction",
                    "config": config,
                },
            },
        ]
        edges = [{"id": "e1", "source": "src", "target": "p1"}]
        workflow_id = uuid.uuid4()

        with patch.object(plugin_node.plugin_store, "plugins_root", return_value=self.root):
            result = WorkflowExecutor(nodes=nodes, edges=edges, workflow_id=workflow_id).execute(
                workflow_id, {"body": src_body}
            )

        self.assertEqual(result.status, "success")
        received_config = next(r["output"] for r in result.node_results if r["node_id"] == "p1")[
            "config"
        ]
        self.assertIs(received_config["eqCheck"], True)
        self.assertEqual(received_config["sumCheck"], 4)
        self.assertIs(type(received_config["sumCheck"]), int)
        self.assertEqual(received_config["mulCheck"], 4)
        self.assertIs(type(received_config["mulCheck"]), int)
        self.assertEqual(received_config["concatCheck"], "Ada Lovelace")
        self.assertIs(received_config["inCheck"], True)
        self.assertEqual(received_config["price"], "Price is $5.99")
        self.assertEqual(received_config["passwordLiteral"], "Pa$$w0rd")
        self.assertEqual(received_config["plain"], "hello")
        self.assertEqual(received_config["empty"], "")
        self.assertEqual(received_config["apiKey"], "Secret$now")
        self.assertEqual(received_config["mode"], "Bearer $src.first")
        self.assertEqual(received_config["undeclared"], "Bearer $src.first")
        self.assertIsNone(received_config["undeclaredMulti"])

    def test_trigger_config_shares_resolve_config_and_matches_dialog(self) -> None:
        global_vars = {"first": "Ada", "last": "Lovelace", "items": [1, 2]}
        parity_templates = {
            "auth": ("Bearer $global.first", "Bearer Ada"),
            "full": ("$global.first $global.last", "Ada Lovelace"),
            "items": ("$global.items", [1, 2]),
        }
        config = {
            **{key: tpl for key, (tpl, _exp) in parity_templates.items()},
            "apiKey": "Secret$now",
            "mode": "Bearer $global.first",
            "undeclared": "Bearer $global.first",
        }
        nodes = [
            {
                "id": "t1",
                "type": "pluginTrigger",
                "data": {
                    "label": "echoTrig",
                    "pluginId": "echo-plugin",
                    "pluginNodeKey": "echoTrigger",
                    "config": config,
                },
            }
        ]
        workflow_id = uuid.uuid4()

        with patch.object(plugin_node.plugin_store, "plugins_root", return_value=self.root):
            result = WorkflowExecutor(
                nodes=nodes,
                edges=[],
                global_variables_context=global_vars,
                workflow_id=workflow_id,
            ).execute(workflow_id, {})

        self.assertEqual(result.status, "success")
        received_config = next(r["output"] for r in result.node_results if r["node_id"] == "t1")[
            "config"
        ]
        canvas = [
            {"node_id": r["node_id"], "label": r["node_label"], "output": r["output"]}
            for r in result.node_results
        ]
        eval_context = build_eval_context(nodes, canvas, workflow_edges=[], current_node_id="t1")
        service = ExpressionEvaluatorService(
            workflow_nodes=nodes,
            workflow_edges=[],
            global_variables_context=global_vars,
            workflow_id=workflow_id,
        )

        for key, (template, expected) in parity_templates.items():
            with self.subTest(key=key):
                evaluated = service.evaluate(template, eval_context, current_node_id="t1")
                self.assertIsNone(evaluated.error)
                self.assertEqual(received_config[key], expected)
                self.assertEqual(received_config[key], evaluated.result)
                self.assertIs(type(received_config[key]), type(evaluated.result))

        self.assertEqual(received_config["apiKey"], "Secret$now")
        self.assertEqual(received_config["mode"], "Bearer $global.first")
        self.assertEqual(received_config["undeclared"], "Bearer $global.first")

    def test_legacy_single_node_manifest_resolves_declared_string_fields(self) -> None:
        nodes = [
            {"id": "src", "type": "textInput", "data": {"label": "src"}},
            {
                "id": "p1",
                "type": "plugin",
                "data": {
                    "label": "legacy",
                    "pluginId": "legacy-echo",
                    "config": {
                        "header": "Bearer $src.first",
                        "secretToken": "Secret$now",
                    },
                },
            },
        ]
        edges = [{"id": "e1", "source": "src", "target": "p1"}]
        workflow_id = uuid.uuid4()

        with patch.object(plugin_node.plugin_store, "plugins_root", return_value=self.root):
            result = WorkflowExecutor(nodes=nodes, edges=edges, workflow_id=workflow_id).execute(
                workflow_id, {"body": {"first": "Ada"}}
            )

        self.assertEqual(result.status, "success")
        received_config = next(r["output"] for r in result.node_results if r["node_id"] == "p1")[
            "config"
        ]
        self.assertEqual(received_config, {"header": "Bearer Ada", "secretToken": "Secret$now"})
