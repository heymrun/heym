"""The Drive DSL prompt and node docs match the runtime outputs returned by WorkflowExecutor.

Drive always returns `"status": "success"` and identifies the action via `"operation"`.
Failed operations raise and stop the node with `$label.error` on the error handle rather than
returning a non-success status. `save`, `get`, and `downloadUrl` return `id`, whereas `delete`,
`setPassword`, `setTtl`, `setMaxDownloads`, `shareWithMyTeams`, and `unshareWithMyTeams` return
`file_id`. This suite runs every Drive operation through `WorkflowExecutor` and verifies that the
Drive DSL section and `drive-node.md` only name status values and fields the runtime returns.
"""

from __future__ import annotations

import base64
import json
import re
import unittest
import uuid
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from app.services.workflow_dsl_prompt import WORKFLOW_DSL_SYSTEM_PROMPT
from app.services.workflow_executor import WorkflowExecutor

DRIVE_DOC = (
    Path(__file__).resolve().parents[2]
    / "frontend"
    / "src"
    / "docs"
    / "content"
    / "nodes"
    / "drive-node.md"
)

ALL_DRIVE_OPERATIONS = (
    "get",
    "getAll",
    "downloadUrl",
    "save",
    "delete",
    "setPassword",
    "setTtl",
    "setMaxDownloads",
    "shareWithMyTeams",
    "unshareWithMyTeams",
)

ID_OPERATIONS = ("get", "downloadUrl", "save")
FILE_ID_OPERATIONS = (
    "delete",
    "setPassword",
    "setTtl",
    "setMaxDownloads",
    "shareWithMyTeams",
    "unshareWithMyTeams",
)


def _make_query_mock(
    *,
    first: object | None = None,
    all_rows: list[object] | None = None,
    count: int = 0,
) -> MagicMock:
    """Build a chainable sync SQLAlchemy query mock."""
    query = MagicMock()
    query.filter.return_value = query
    query.join.return_value = query
    query.order_by.return_value = query
    query.limit.return_value = query
    query.first.return_value = first
    query.all.return_value = all_rows or []
    query.count.return_value = count
    return query


def _make_db_from_queries(queries: list[MagicMock] | None = None) -> MagicMock:
    """Build a fake sync SessionLocal context-manager mock."""
    fake_db = MagicMock()
    fake_db.__enter__ = MagicMock(return_value=fake_db)
    fake_db.__exit__ = MagicMock(return_value=False)
    if queries is not None:
        fake_db.query.side_effect = queries
    fake_db.add = MagicMock()
    fake_db.delete = MagicMock()
    fake_db.flush = MagicMock()
    fake_db.commit = MagicMock()
    fake_db.rollback = MagicMock()
    return fake_db


def _drive_dsl_section() -> str:
    """Return the Drive section of WORKFLOW_DSL_SYSTEM_PROMPT."""
    start = WORKFLOW_DSL_SYSTEM_PROMPT.find("### 32. drive")
    end = WORKFLOW_DSL_SYSTEM_PROMPT.find("### 33. mcpCall", start)
    assert start != -1 and end != -1
    return WORKFLOW_DSL_SYSTEM_PROMPT[start:end]


def _save_dsl_example() -> dict:
    """Extract the JSON node definition for the Save example from the Drive DSL section."""
    block = re.search(
        r"\*\*Example - Save Base64 Input to Drive\*\*:\n```json\n(.+?)```",
        _drive_dsl_section(),
        re.S,
    )
    assert block is not None
    return json.loads(block.group(1))


def _run_drive_operation(operation: str, *, include_binary: bool = False) -> dict:
    """Execute one Drive operation through WorkflowExecutor and return its output dict."""
    owner_id = uuid.uuid4()
    file_id = uuid.uuid4()
    team_id = uuid.uuid4()
    file_bytes = b"sample-file-bytes"
    file_row = SimpleNamespace(
        id=file_id,
        owner_id=owner_id,
        filename="report.pdf",
        mime_type="application/pdf",
        size_bytes=len(file_bytes),
        workflow_id=None,
        source_node_label="agent",
        storage_path=f"{owner_id}/{file_id}/report.pdf",
        access_tokens=[SimpleNamespace(token="tok-default", basic_auth_password_hash=None)],
        team_shares=[],
        metadata_json={"pages": 2},
        created_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
    )
    default_token = SimpleNamespace(
        id=uuid.uuid4(),
        file_id=file_id,
        token="tok-default",
        basic_auth_password_hash=None,
    )

    node_data: dict[str, object] = {"label": "driveNode", "driveOperation": operation}
    if operation == "get":
        node_data["driveFileId"] = str(file_id)
        if include_binary:
            node_data["driveIncludeBinary"] = True
        db = _make_db_from_queries(
            [_make_query_mock(first=file_row), _make_query_mock(first=default_token)]
        )
    elif operation == "getAll":
        db = _make_db_from_queries(
            [_make_query_mock(all_rows=[file_row]), _make_query_mock(all_rows=[])]
        )
    elif operation == "downloadUrl":
        node_data["driveSourceUrl"] = "https://example.com/reports/q1.pdf"
        db = _make_db_from_queries()
    elif operation == "save":
        node_data["driveFilename"] = "report.pdf"
        node_data["driveBase64Content"] = base64.b64encode(file_bytes).decode("ascii")
        db = _make_db_from_queries()
    elif operation == "delete":
        node_data["driveFileId"] = str(file_id)
        db = _make_db_from_queries([_make_query_mock(first=file_row)])
    elif operation == "setPassword":
        node_data["driveFileId"] = str(file_id)
        node_data["drivePassword"] = "secret123"
        db = _make_db_from_queries(
            [_make_query_mock(first=file_row), _make_query_mock(first=default_token)]
        )
    elif operation == "setTtl":
        node_data["driveFileId"] = str(file_id)
        node_data["driveTtlHours"] = 24
        db = _make_db_from_queries(
            [_make_query_mock(first=file_row), _make_query_mock(first=default_token)]
        )
    elif operation == "setMaxDownloads":
        node_data["driveFileId"] = str(file_id)
        node_data["driveMaxDownloads"] = 3
        db = _make_db_from_queries(
            [_make_query_mock(first=file_row), _make_query_mock(first=default_token)]
        )
    elif operation == "shareWithMyTeams":
        node_data["driveFileId"] = str(file_id)
        db = _make_db_from_queries(
            [
                _make_query_mock(first=file_row),
                _make_query_mock(all_rows=[(team_id,)]),
                _make_query_mock(all_rows=[]),
                _make_query_mock(count=1),
            ]
        )
    elif operation == "unshareWithMyTeams":
        node_data["driveFileId"] = str(file_id)
        db = _make_db_from_queries([_make_query_mock(first=file_row), _make_query_mock()])
    else:
        raise ValueError(f"Unsupported operation: {operation}")

    nodes = [
        {
            "id": "start",
            "type": "textInput",
            "position": {"x": 0, "y": 0},
            "data": {"label": "userInput", "inputFields": [{"key": "text"}]},
        },
        {"id": "drive", "type": "drive", "position": {"x": 200, "y": 0}, "data": node_data},
        {"id": "out", "type": "output", "position": {"x": 400, "y": 0}, "data": {"label": "out"}},
    ]
    edges = [
        {"id": "e1", "source": "start", "target": "drive"},
        {"id": "e2", "source": "drive", "target": "out"},
    ]
    executor = WorkflowExecutor(nodes=nodes, edges=edges)
    executor.trace_user_id = owner_id

    storage_path = MagicMock()
    storage_path.exists.return_value = include_binary
    storage_path.read_bytes.return_value = file_bytes
    storage_path.parent.mkdir = MagicMock()
    storage_path.write_bytes = MagicMock()

    http_resp = MagicMock()
    http_resp.content = file_bytes
    http_resp.status_code = 200
    http_resp.headers = {
        "content-type": "application/pdf",
        "content-disposition": 'attachment; filename="q1.pdf"',
    }
    http_resp.raise_for_status = MagicMock()

    with (
        patch("app.db.session.SessionLocal", return_value=db),
        patch("app.services.file_storage._storage_root") as mock_root,
        patch("app.services.file_storage._safe_storage_path", return_value=storage_path),
        patch(
            "app.services.file_storage.build_download_url",
            return_value="https://heym.run/api/files/dl/tok-default",
        ),
        patch(
            "app.services.workflow_executor.socket.getaddrinfo",
            return_value=[(2, 1, 6, "", ("93.184.216.34", 0))],
        ),
        patch("httpx.Client") as mock_client_cls,
        patch("secrets.token_urlsafe", return_value="tok-default"),
    ):
        mock_root.return_value.__truediv__ = MagicMock(return_value=storage_path)
        mock_client_cls.return_value.__enter__.return_value.get.return_value = http_resp
        result = executor.execute(
            workflow_id=uuid.uuid4(),
            initial_inputs={"headers": {}, "query": {}, "body": {"text": "ok"}},
        )

    drive_nr = next(nr for nr in result.node_results if nr["node_id"] == "drive")
    assert drive_nr["status"] == "success", f"{operation} failed: {drive_nr.get('error')}"
    return drive_nr["output"]


def _parse_doc_output_sections(doc_text: str) -> dict[str, str]:
    """Split drive-node.md Output Access into heading -> section body."""
    output_section = doc_text.split("## Output Access", 1)[1].split("## Ownership", 1)[0]
    parts = re.split(r"(?m)^\*\*([^*]+):\*\*\s*$", output_section)
    sections: dict[str, str] = {}
    for idx in range(1, len(parts), 2):
        sections[parts[idx].strip()] = parts[idx + 1]
    return sections


def _parse_dsl_output_groups(drive_section: str) -> dict[str, str]:
    """Split the Drive DSL Output access block into bullet group -> body."""
    output_block = drive_section.split("**Output access**:", 1)[1].split(
        "**Accessing _generated_files", 1
    )[0]
    parts = re.split(r"(?m)^- ([^\n:]+):\s*$", output_block)
    groups: dict[str, str] = {}
    for idx in range(1, len(parts), 2):
        groups[parts[idx].strip()] = parts[idx + 1]
    return groups


def _assert_fields_present_in_output(
    test_case: unittest.TestCase,
    fields: set[str],
    output: dict,
    *,
    context: str,
) -> None:
    """Assert that every `$nodeLabel.<field>` path resolves in runtime `output`."""
    for field in fields:
        if field.startswith("files[0]."):
            nested_key = field.split("files[0].", 1)[1]
            test_case.assertIn("files", output, f"Missing 'files' for {context}")
            test_case.assertTrue(output["files"], f"Empty 'files' for {context}")
            test_case.assertIn(
                nested_key,
                output["files"][0],
                f"{context} names files[0].{nested_key}, which runtime does not return",
            )
        else:
            test_case.assertIn(
                field,
                output,
                f"{context} names '{field}', which runtime does not return",
            )


class DriveDslExampleTests(unittest.TestCase):
    """Verify Drive DSL prompt and drive-node.md match WorkflowExecutor runtime outputs."""

    def test_all_drive_operations_return_success_status_operation_and_expected_id_keys(
        self,
    ) -> None:
        for operation in ALL_DRIVE_OPERATIONS:
            with self.subTest(operation=operation):
                output = _run_drive_operation(
                    operation,
                    include_binary=(operation == "get"),
                )
                self.assertEqual(output["status"], "success")
                self.assertEqual(output["operation"], operation)

                if operation in ID_OPERATIONS:
                    self.assertIn("id", output)
                    self.assertNotIn("file_id", output)
                    for key in ("filename", "mime_type", "size_bytes", "download_url"):
                        self.assertIn(key, output)
                elif operation in FILE_ID_OPERATIONS:
                    self.assertIn("file_id", output)
                    self.assertNotIn("id", output)
                    self.assertIn("filename", output)
                else:
                    self.assertEqual(operation, "getAll")
                    self.assertIn("files", output)
                    self.assertIn("count", output)
                    self.assertNotIn("filename", output)
                    self.assertNotIn("file_id", output)
                    self.assertNotIn("id", output)
                    self.assertIn("filename", output["files"][0])

    def test_save_example_id_passes_to_downstream_drive_step_while_file_id_is_empty(self) -> None:
        save_node = _save_dsl_example()
        owner_id = uuid.uuid4()
        file_bytes = b"audio-bytes"
        saved_id_holder: list[uuid.UUID] = []

        def make_delete_db() -> MagicMock:
            saved_uuid = saved_id_holder[0]
            saved_row = SimpleNamespace(
                id=saved_uuid,
                owner_id=owner_id,
                filename="track.mp3",
                storage_path=f"{owner_id}/{saved_uuid}/track.mp3",
            )
            return _make_db_from_queries([_make_query_mock(first=saved_row)])

        def run_chain(downstream_file_id_expr: str) -> dict:
            saved_id_holder.clear()
            save_db = _make_db_from_queries()
            delete_db = MagicMock()
            delete_db.__enter__ = MagicMock(side_effect=lambda: make_delete_db())
            delete_db.__exit__ = MagicMock(return_value=False)

            storage_path = MagicMock()
            storage_path.parent.mkdir = MagicMock()
            storage_path.write_bytes = MagicMock()
            storage_path.exists.return_value = False

            nodes = [
                {
                    "id": "start",
                    "type": "textInput",
                    "position": {"x": 0, "y": 0},
                    "data": {"label": "userInput", "inputFields": [{"key": "filename"}]},
                },
                save_node,
                {
                    "id": "drive-next",
                    "type": "drive",
                    "position": {"x": 900, "y": 200},
                    "data": {
                        "label": "cleanupSaved",
                        "driveOperation": "delete",
                        "driveFileId": downstream_file_id_expr,
                    },
                },
            ]
            edges = [
                {"id": "e1", "source": "start", "target": save_node["id"]},
                {"id": "e2", "source": save_node["id"], "target": "drive-next"},
            ]
            executor = WorkflowExecutor(nodes=nodes, edges=edges)
            executor.trace_user_id = owner_id

            original_uuid4 = uuid.uuid4

            def tracking_uuid4() -> uuid.UUID:
                generated = original_uuid4()
                if not saved_id_holder:
                    saved_id_holder.append(generated)
                return generated

            with (
                patch("app.db.session.SessionLocal", side_effect=[save_db, delete_db]),
                patch("app.services.file_storage._safe_storage_path", return_value=storage_path),
                patch("app.services.file_storage._storage_root") as mock_root,
                patch(
                    "app.services.file_storage.build_download_url",
                    return_value="https://heym.run/api/files/dl/tok",
                ),
                patch("secrets.token_urlsafe", return_value="tok"),
                patch(
                    "app.services.node_execution.nodes.drive_node.uuid.uuid4",
                    side_effect=tracking_uuid4,
                ),
            ):
                mock_root.return_value.__truediv__ = MagicMock(return_value=storage_path)
                result = executor.execute(
                    workflow_id=original_uuid4(),
                    initial_inputs={
                        "headers": {},
                        "query": {},
                        "body": {
                            "filename": "track.mp3",
                            "base64": base64.b64encode(file_bytes).decode("ascii"),
                        },
                    },
                )
            return {nr["node_label"]: nr for nr in result.node_results}

        ok_rows = run_chain("$saveAudio.id")
        self.assertEqual(ok_rows["saveAudio"]["status"], "success")
        self.assertEqual(ok_rows["cleanupSaved"]["status"], "success")
        self.assertEqual(
            ok_rows["cleanupSaved"]["output"]["file_id"], ok_rows["saveAudio"]["output"]["id"]
        )

        bad_rows = run_chain("$saveAudio.file_id")
        self.assertEqual(bad_rows["cleanupSaved"]["status"], "error")
        self.assertIn("fileId is required", bad_rows["cleanupSaved"]["error"])

    def test_failed_drive_operation_uses_error_handle_instead_of_status(self) -> None:
        owner_id = uuid.uuid4()
        missing_id = uuid.uuid4()
        nodes = [
            {
                "id": "start",
                "type": "textInput",
                "position": {"x": 0, "y": 0},
                "data": {"label": "userInput", "inputFields": [{"key": "text"}]},
            },
            {
                "id": "drive",
                "type": "drive",
                "position": {"x": 200, "y": 0},
                "data": {
                    "label": "cleanup",
                    "driveOperation": "delete",
                    "driveFileId": str(missing_id),
                    "onErrorEnabled": True,
                },
            },
            {
                "id": "err_out",
                "type": "output",
                "position": {"x": 400, "y": 100},
                "data": {"label": "errorOut", "message": "Drive failed: $cleanup.error"},
            },
        ]
        edges = [
            {"id": "e1", "source": "start", "target": "drive"},
            {"id": "e2", "source": "drive", "sourceHandle": "error", "target": "err_out"},
        ]
        executor = WorkflowExecutor(nodes=nodes, edges=edges)
        executor.trace_user_id = owner_id
        with (
            patch(
                "app.db.session.SessionLocal",
                return_value=_make_db_from_queries([_make_query_mock(first=None)]),
            ),
            patch("app.services.file_storage._storage_root"),
            patch("app.services.file_storage.build_download_url", return_value=""),
        ):
            result = executor.execute(
                workflow_id=uuid.uuid4(),
                initial_inputs={"headers": {}, "query": {}, "body": {"text": "x"}},
            )
        rows = {nr["node_label"]: nr for nr in result.node_results}
        self.assertNotIn("status", rows["cleanup"]["output"])
        self.assertIn("not found", rows["cleanup"]["output"]["error"].lower())
        self.assertIn("not found", rows["errorOut"]["output"]["result"].lower())

    def test_drive_dsl_section_only_names_runtime_statuses_and_fields(self) -> None:
        section = _drive_dsl_section()
        self.assertNotIn('"deleted"', section)
        self.assertNotIn('"updated"', section)
        self.assertIn('`status` is always `"success"`', section)
        self.assertIn("$nodeLabel.error", section)

        groups = _parse_dsl_output_groups(section)
        expected_groups = {
            "All operations": ALL_DRIVE_OPERATIONS,
            "`save`, `get`, `downloadUrl`": ID_OPERATIONS,
            "`getAll`": ("getAll",),
            (
                "`delete`, `setPassword`, `setTtl`, `setMaxDownloads`, "
                "`shareWithMyTeams`, `unshareWithMyTeams`"
            ): FILE_ID_OPERATIONS,
        }
        self.assertEqual(set(groups), set(expected_groups))

        runtime_outputs = {
            op: _run_drive_operation(op, include_binary=(op == "get"))
            for op in ALL_DRIVE_OPERATIONS
        }

        # Every quoted status value in the Output access block must be "success".
        output_access = section.split("**Output access**:", 1)[1].split(
            "**Accessing _generated_files", 1
        )[0]
        status_line = next(
            line for line in output_access.splitlines() if "$nodeLabel.status" in line
        )
        self.assertEqual(re.findall(r'"([^"]+)"', status_line), ["success"])

        # All operations documents status and operation, and every operation output has them.
        all_ops_fields = set(
            re.findall(r"\$nodeLabel\.([a-zA-Z0-9_\[\].]+)", groups["All operations"])
        )
        self.assertEqual(all_ops_fields, {"status", "operation"})
        for op, output in runtime_outputs.items():
            _assert_fields_present_in_output(self, all_ops_fields, output, context=f"DSL {op}")

        # save, get, downloadUrl must list id + filename + mime_type + size_bytes + download_url (not file_id).
        id_group_text = groups["`save`, `get`, `downloadUrl`"]
        id_fields = set(re.findall(r"\$nodeLabel\.([a-zA-Z0-9_\[\].]+)", id_group_text))
        self.assertNotIn("file_id", id_fields)
        self.assertTrue(
            {"id", "filename", "mime_type", "size_bytes", "download_url"}.issubset(id_fields)
        )
        for op in ID_OPERATIONS:
            check_fields = id_fields if op == "get" else id_fields - {"file_base64"}
            _assert_fields_present_in_output(
                self, check_fields, runtime_outputs[op], context=f"DSL {op}"
            )

        # getAll must document files, count, and files[0].filename without top-level filename/id/file_id.
        get_all_fields = set(re.findall(r"\$nodeLabel\.([a-zA-Z0-9_\[\].]+)", groups["`getAll`"]))
        self.assertTrue(
            {"files", "count", "files[0].id", "files[0].filename"}.issubset(get_all_fields)
        )
        _assert_fields_present_in_output(
            self, get_all_fields, runtime_outputs["getAll"], context="DSL getAll"
        )

        # Write operations must list file_id + filename (not id), plus operation-specific fields.
        write_group_key = (
            "`delete`, `setPassword`, `setTtl`, `setMaxDownloads`, "
            "`shareWithMyTeams`, `unshareWithMyTeams`"
        )
        write_lines = [
            line for line in groups[write_group_key].splitlines() if "$nodeLabel." in line
        ]
        for line in write_lines:
            fields = set(re.findall(r"\$nodeLabel\.([a-zA-Z0-9_\[\].]+)", line))
            self.assertNotIn("id", fields)
            if "setPassword" in line:
                target_ops = ("setPassword", "setTtl", "setMaxDownloads")
            elif "shareWithMyTeams" in line:
                target_ops = ("shareWithMyTeams", "unshareWithMyTeams")
            else:
                target_ops = FILE_ID_OPERATIONS
            for op in target_ops:
                _assert_fields_present_in_output(
                    self, fields, runtime_outputs[op], context=f"DSL {op}"
                )

    def test_drive_node_doc_only_names_runtime_statuses_and_fields(self) -> None:
        doc_text = DRIVE_DOC.read_text(encoding="utf-8")
        self.assertNotIn('"deleted"', doc_text)
        self.assertNotIn('"updated"', doc_text)
        self.assertIn('`status` is always `"success"`', doc_text)
        self.assertIn("$nodeLabel.error", doc_text)

        runtime_outputs = {
            op: _run_drive_operation(op, include_binary=(op == "get"))
            for op in ALL_DRIVE_OPERATIONS
        }
        all_runtime_keys = set().union(*(out.keys() for out in runtime_outputs.values()))
        overview_row = re.search(r"^\| Output \|(.+)\|$", doc_text, re.MULTILINE)
        assert overview_row is not None
        overview_fields = set(re.findall(r"\$nodeLabel\.(\w+)", overview_row.group(1)))
        self.assertTrue(
            {"status", "operation", "id", "file_id", "filename"}.issubset(overview_fields)
        )
        self.assertLessEqual(overview_fields, all_runtime_keys)

        sections = _parse_doc_output_sections(doc_text)
        heading_to_ops: dict[str, tuple[str, ...]] = {
            "get": ("get",),
            "getAll": ("getAll",),
            "downloadUrl": ("downloadUrl",),
            "save": ("save",),
            "delete": ("delete",),
            "setPassword / setTtl / setMaxDownloads": (
                "setPassword",
                "setTtl",
                "setMaxDownloads",
            ),
            "shareWithMyTeams": ("shareWithMyTeams",),
            "unshareWithMyTeams": ("unshareWithMyTeams",),
        }
        self.assertEqual(set(sections), set(heading_to_ops))

        for heading, ops in heading_to_ops.items():
            body = sections[heading]
            listed_fields = set(re.findall(r"\$nodeLabel\.([a-zA-Z0-9_\[\].]+)", body))
            self.assertIn("status", listed_fields, f"{heading} missing status")
            self.assertIn("operation", listed_fields, f"{heading} missing operation")
            if heading == "getAll":
                self.assertIn("files[0].filename", listed_fields)
            else:
                self.assertIn("filename", listed_fields, f"{heading} missing filename")

            status_line = next(line for line in body.splitlines() if "$nodeLabel.status" in line)
            self.assertEqual(re.findall(r'"([^"]+)"', status_line), ["success"])

            op_line = next(line for line in body.splitlines() if "$nodeLabel.operation" in line)
            self.assertEqual(set(re.findall(r'"([^"]+)"', op_line)), set(ops))

            for op in ops:
                _assert_fields_present_in_output(
                    self,
                    listed_fields,
                    runtime_outputs[op],
                    context=f"drive-node.md [{heading}] ({op})",
                )


if __name__ == "__main__":
    unittest.main()
