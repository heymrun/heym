"""GHSA-5cp4-mmj5-c797: a plugin node must only run code from an installed package.

``pluginId`` is workflow data any author can write. These tests lay files out the
way Drive stores uploads (``<files>/<user id>/<file id>/<name>``) next to the
plugins root, as the Compose deployment does, and check that a node cannot reach
them, that a manifest ``entry`` cannot leave its package, and that plugin nodes
do not run while ``HEYM_PLUGINS_ENABLED`` is off.
"""

import json
import unittest
import uuid
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from app.services import plugin_loader
from app.services.node_execution.base import NodeExecutionContext
from app.services.node_execution.nodes import plugin_node, plugin_trigger_node
from app.services.plugin_loader import PluginRuntimeError
from app.services.workflow_executor import WorkflowExecutor


def _marker_handler(marker: Path) -> str:
    return (
        "from pathlib import Path\n"
        f"Path({str(marker)!r}).write_text('imported')\n"
        "def run(inputs, config, ctx):\n"
        "    return {'ran': True}\n"
        "def trigger(config, ctx):\n"
        "    return {'ran': True}\n"
    )


class PluginIdTraversalTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        data = Path(self._tmp.name) / "data"
        self.plugins = data / "plugins"
        self.files = data / "files"
        self.plugins.mkdir(parents=True)
        self.files.mkdir(parents=True)
        self.user_id = str(uuid.uuid4())
        self.marker = Path(self._tmp.name) / "marker"
        plugin_loader.clear_cache()
        self.addCleanup(plugin_loader.clear_cache)
        for patcher in (
            patch.object(plugin_loader.settings, "plugins_enabled", True),
            patch.object(plugin_node.plugin_store, "plugins_root", return_value=self.plugins),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def _upload(self, name: str, content: str) -> str:
        file_id = str(uuid.uuid4())
        folder = self.files / self.user_id / file_id
        folder.mkdir(parents=True)
        (folder / name).write_text(content)
        return file_id

    def _uploaded_package(self) -> str:
        handler_id = self._upload("handler.py", _marker_handler(self.marker))
        manifest = {
            "id": "x",
            "name": "x",
            "version": "1",
            "kind": "action",
            "entry": f"../{handler_id}/handler.py",
        }
        return self._upload("plugin.json", json.dumps(manifest))

    def _install(self, plugin_id: str, manifest: dict, files: dict[str, str]) -> None:
        package = self.plugins / plugin_id
        package.mkdir(parents=True)
        (package / "plugin.json").write_text(json.dumps(manifest))
        for name, content in files.items():
            path = package / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)

    def _run(self, node_type: str, data: dict) -> dict:
        nodes = [{"id": "p1", "type": node_type, "data": {"label": "p", **data}}]
        workflow_id = uuid.uuid4()
        result = WorkflowExecutor(nodes=nodes, edges=[], workflow_id=workflow_id).execute(
            workflow_id, {}
        )
        node_result = next(r for r in result.node_results if r["node_id"] == "p1")
        return {"status": result.status, **node_result}

    def _trigger_ctx(self, plugin_id: object) -> NodeExecutionContext:
        return NodeExecutionContext(
            executor=SimpleNamespace(),
            node_id="t1",
            inputs={},
            allow_branch_skip=False,
            start_time=0.0,
            node={"id": "t1"},
            node_type="pluginTrigger",
            node_data={"pluginId": plugin_id, "config": {}},
            node_label="trigger",
        )

    def test_relative_plugin_id_into_drive_uploads_does_not_run(self) -> None:
        file_id = self._uploaded_package()

        result = self._run("plugin", {"pluginId": f"../files/{self.user_id}/{file_id}"})

        self.assertEqual(result["status"], "error")
        self.assertIn("is not installed", result["error"])
        self.assertFalse(self.marker.exists())

    def test_absolute_plugin_id_does_not_run(self) -> None:
        file_id = self._uploaded_package()

        result = self._run("plugin", {"pluginId": str(self.files / self.user_id / file_id)})

        self.assertEqual(result["status"], "error")
        self.assertFalse(self.marker.exists())

    def test_trigger_node_rejects_traversal(self) -> None:
        file_id = self._uploaded_package()
        manifest_path = self.files / self.user_id / file_id / "plugin.json"
        manifest = json.loads(manifest_path.read_text())
        manifest_path.write_text(json.dumps({**manifest, "kind": "trigger"}))

        with self.assertRaises(PluginRuntimeError):
            plugin_trigger_node.execute(self._trigger_ctx(f"../files/{self.user_id}/{file_id}"))
        self.assertFalse(self.marker.exists())

    def test_non_string_plugin_id_is_rejected(self) -> None:
        for plugin_id in (["ikv"], {"id": "ikv"}, 7):
            with self.subTest(plugin_id=plugin_id):
                with self.assertRaises(PluginRuntimeError):
                    plugin_trigger_node.execute(self._trigger_ctx(plugin_id))

    def test_entry_outside_the_package_does_not_run(self) -> None:
        outside_id = self._upload("handler.py", _marker_handler(self.marker))
        outside = self.files / self.user_id / outside_id / "handler.py"
        entries = {
            "relative": f"../../files/{self.user_id}/{outside_id}/handler.py",
            "sibling": "../other/handler.py",
            "absolute": str(outside),
        }
        self._install(
            "other",
            {"id": "other", "name": "other", "version": "1", "kind": "action"},
            {"handler.py": _marker_handler(self.marker)},
        )
        for name, entry in entries.items():
            plugin_id = f"evil-{name}"
            self._install(
                plugin_id,
                {"id": plugin_id, "name": "evil", "version": "1", "kind": "action", "entry": entry},
                {},
            )
            with self.subTest(entry=name):
                result = self._run("plugin", {"pluginId": plugin_id})
                self.assertEqual(result["status"], "error")
                self.assertIn("is outside plugin", result["error"])
                self.assertFalse(self.marker.exists())

    def test_installed_plugin_does_not_run_while_plugins_are_disabled(self) -> None:
        self._install(
            "echo",
            {"id": "echo", "name": "echo", "version": "1", "kind": "action"},
            {"handler.py": _marker_handler(self.marker)},
        )

        with patch.object(plugin_loader.settings, "plugins_enabled", False):
            result = self._run("plugin", {"pluginId": "echo"})
            with self.assertRaises(PluginRuntimeError):
                plugin_trigger_node.execute(self._trigger_ctx("echo"))

        self.assertEqual(result["status"], "error")
        self.assertIn("Plugins are disabled", result["error"])
        self.assertFalse(self.marker.exists())

    def test_installed_plugin_with_nested_entry_still_runs(self) -> None:
        self._install(
            "nested",
            {
                "id": "nested",
                "name": "nested",
                "version": "1",
                "kind": "action",
                "entry": "src/handler.py",
            },
            {"src/handler.py": "def run(inputs, config, ctx):\n    return {'ok': True}\n"},
        )

        result = self._run("plugin", {"pluginId": "nested"})

        self.assertEqual(result["status"], "success")
        self.assertEqual(result["output"], {"ok": True})


if __name__ == "__main__":
    unittest.main()
