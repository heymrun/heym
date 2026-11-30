"""The DSL prompt's Google Sheets examples use the fields the node reads and outputs.

The prompt listed `gsRange` as a required readRange field and its example read
`"gsRange": "A1:C100"`, but the node never reads `gsRange`: it reads the start row, max rows
and header fields, so a builder following the prompt got row 1 as the header and every row,
whatever range it asked for.

It also previously advertised "updates", "operation", and top-level "title" output fields
which do not exist in the service return shapes. This suite validates both the DSL prompt's
documented contracts and executes each operation with mocked Google responses to verify
that the output fields the DSL names actually exist.
"""

from __future__ import annotations

import json
import re
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Callable
from unittest.mock import MagicMock, patch

import httpx

from app.services.workflow_dsl_prompt import WORKFLOW_DSL_SYSTEM_PROMPT
from app.services.workflow_executor import WorkflowExecutor


def _session() -> MagicMock:
    db = MagicMock()
    db.__enter__ = MagicMock(return_value=db)
    db.__exit__ = MagicMock(return_value=False)
    return db


def _read_range_example() -> dict:
    block = re.search(
        r"\*\*Example - Read a Range\*\*:\n```json\n(.+?)```", WORKFLOW_DSL_SYSTEM_PROMPT, re.S
    )
    assert block is not None
    return json.loads(block.group(1))


def _append_rows_example() -> dict:
    block = re.search(
        r"\*\*Example - Append a Row from Input\*\*:\n```json\n(.+?)```",
        WORKFLOW_DSL_SYSTEM_PROMPT,
        re.S,
    )
    assert block is not None
    return json.loads(block.group(1))


def _run_gs_workflow(
    node_data: dict,
    *,
    start_label: str = "input",
    get_handler: Callable[..., httpx.Response] | None = None,
    post_handler: Callable[..., httpx.Response] | None = None,
    put_handler: Callable[..., httpx.Response] | None = None,
    initial_inputs: dict[str, Any] | None = None,
) -> dict:
    config = {
        "access_token": "ya29.test-token",
        "refresh_token": "1//test-refresh",
        "token_expiry": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
    }
    nodes = [
        {
            "id": "start",
            "type": "textInput",
            "position": {"x": 0, "y": 0},
            "data": {"label": start_label, "inputFields": [{"key": "text"}]},
        },
        {"id": "n", "type": "googleSheets", "position": {"x": 200, "y": 0}, "data": node_data},
    ]
    executor = WorkflowExecutor(
        nodes=nodes,
        edges=[{"id": "e1", "source": "start", "target": "n"}],
        actor_user_id=uuid.uuid4(),
    )
    executor._get_accessible_credential = MagicMock(return_value=MagicMock(encrypted_config="{}"))
    with (
        patch("app.db.session.SessionLocal", return_value=_session()),
        patch("app.services.encryption.decrypt_config", return_value=config),
        patch("httpx.get", side_effect=get_handler or MagicMock()),
        patch("httpx.post", side_effect=post_handler or MagicMock()),
        patch("httpx.put", side_effect=put_handler or MagicMock()),
    ):
        result = executor.execute(
            workflow_id=uuid.uuid4(),
            initial_inputs=initial_inputs or {"headers": {}, "query": {}, "body": {"text": "x"}},
        )

    row = next(r for r in result.node_results if r["node_label"] == node_data["label"])
    assert row["status"] == "success", f"Execution failed: {row.get('error')}"
    return row["output"]


class GoogleSheetsDslExampleTests(unittest.TestCase):
    def test_the_prompt_never_offers_gs_range(self) -> None:
        self.assertNotIn("gsRange", WORKFLOW_DSL_SYSTEM_PROMPT)

    def test_the_prompt_never_offers_disallowed_fields(self) -> None:
        gs_start = WORKFLOW_DSL_SYSTEM_PROMPT.find("### 24. googleSheets")
        gs_end = WORKFLOW_DSL_SYSTEM_PROMPT.find("### 25. bigquery", gs_start)
        gs_section = WORKFLOW_DSL_SYSTEM_PROMPT[gs_start:gs_end]

        self.assertNotIn('"updates":', gs_section)
        self.assertNotIn('"operation":', gs_section)
        self.assertNotIn('"title": "My Spreadsheet"', gs_section)
        self.assertNotIn("$logEntry.updates", gs_section)
        self.assertNotIn("$sheetInfo.title", gs_section)

        # getSheetInfo description in operations table should not mention spreadsheet title
        operations_table = gs_section[
            gs_section.find("**Operations**:") : gs_section.find("**Output Formats**:")
        ]
        self.assertNotIn("spreadsheet title", operations_table.lower())

        # Valid fields should be documented
        self.assertIn("$logEntry.updatedRows", gs_section)
        self.assertIn("$sheetInfo.sheets", gs_section)

    def test_the_read_range_example_runs_with_its_own_fields(self) -> None:
        data = _read_range_example()["data"]
        sent: list[str] = []

        def mock_get(url: str, **_kwargs: object) -> httpx.Response:
            sent.append(url)
            return httpx.Response(
                200, json={"values": [["Name"], ["Ada"]]}, request=httpx.Request("GET", url)
            )

        output = _run_gs_workflow(data, get_handler=mock_get)
        expected_end = 1 + int(data["gsMaxRows"])  # header row + the example's max rows
        self.assertTrue(sent[0].endswith(f"/values/{data['gsSheetName']}!A1:Z{expected_end}"))
        self.assertEqual(output["rows"], [{"Name": "Ada", "rowIndex": 2}])
        self.assertEqual(output["total"], 1)
        self.assertTrue(output["success"])
        self.assertNotIn("values", output)
        self.assertNotIn("operation", output)

    def test_the_append_rows_example_runs_with_its_own_fields(self) -> None:
        data = _append_rows_example()["data"]
        sent_body: dict = {}

        def mock_post(url: str, **kwargs: object) -> httpx.Response:
            nonlocal sent_body
            sent_body = kwargs.get("json", {})  # type: ignore[assignment]
            return httpx.Response(
                200,
                json={"updates": {"updatedRange": "Log!A2:C2", "updatedRows": 1}},
                request=httpx.Request("POST", url),
            )

        output = _run_gs_workflow(
            data,
            post_handler=mock_post,
            initial_inputs={
                "headers": {},
                "query": {},
                "body": {
                    "spreadsheetId": "test-sheet-id",
                    "name": "Alice",
                    "email": "alice@example.com",
                    "timestamp": "2026-11-30",
                },
            },
        )
        self.assertEqual(output["updatedRange"], "Log!A2:C2")
        self.assertEqual(output["updatedRows"], 1)
        self.assertTrue(output["success"])
        self.assertNotIn("updates", output)
        self.assertNotIn("operation", output)
        self.assertEqual(sent_body.get("values"), [["Alice", "alice@example.com", "2026-11-30"]])

    def test_read_range_output_fields(self) -> None:
        node_data = {
            "label": "readUsers",
            "credentialId": "cred-1",
            "gsOperation": "readRange",
            "gsSpreadsheetId": "sheet-1",
            "gsSheetName": "Users",
            "gsStartRow": "1",
            "gsMaxRows": "10",
            "gsHasHeader": True,
        }

        def mock_get(url: str, **_kwargs: object) -> httpx.Response:
            return httpx.Response(
                200,
                json={"values": [["Name", "Age"], ["Alice", "30"], ["Bob", "25"]]},
                request=httpx.Request("GET", url),
            )

        output = _run_gs_workflow(node_data, get_handler=mock_get)
        self.assertIn("rows", output)
        self.assertIn("total", output)
        self.assertIn("success", output)
        self.assertNotIn("values", output)
        self.assertNotIn("operation", output)
        self.assertEqual(output["total"], 2)
        self.assertEqual(output["rows"][0], {"Name": "Alice", "Age": "30", "rowIndex": 2})
        self.assertEqual(output["rows"][1], {"Name": "Bob", "Age": "25", "rowIndex": 3})

    def test_append_rows_append_output_fields(self) -> None:
        node_data = {
            "label": "logEntry",
            "credentialId": "cred-1",
            "gsOperation": "appendRows",
            "gsSpreadsheetId": "sheet-1",
            "gsSheetName": "Log",
            "gsAppendPlacement": "append",
            "gsValues": '[["Alice", "30"]]',
        }

        def mock_post(url: str, **_kwargs: object) -> httpx.Response:
            return httpx.Response(
                200,
                json={"updates": {"updatedRange": "Log!A5:B5", "updatedRows": 1}},
                request=httpx.Request("POST", url),
            )

        output = _run_gs_workflow(node_data, post_handler=mock_post)
        self.assertIn("updatedRange", output)
        self.assertIn("updatedRows", output)
        self.assertIn("success", output)
        self.assertNotIn("updates", output)
        self.assertNotIn("operation", output)
        self.assertEqual(output["updatedRange"], "Log!A5:B5")
        self.assertEqual(output["updatedRows"], 1)

    def test_append_rows_prepend_output_fields(self) -> None:
        node_data = {
            "label": "logEntryPrepend",
            "credentialId": "cred-1",
            "gsOperation": "appendRows",
            "gsSpreadsheetId": "sheet-1",
            "gsSheetName": "Log",
            "gsAppendPlacement": "prepend",
            "gsValues": '[["Alice", "30"]]',
        }

        def mock_get(url: str, **_kwargs: object) -> httpx.Response:
            return httpx.Response(
                200,
                json={"sheets": [{"properties": {"title": "Log", "sheetId": 0, "index": 0}}]},
                request=httpx.Request("GET", url),
            )

        def mock_post(url: str, **_kwargs: object) -> httpx.Response:
            return httpx.Response(200, json={}, request=httpx.Request("POST", url))

        def mock_put(url: str, **_kwargs: object) -> httpx.Response:
            return httpx.Response(
                200,
                json={"updatedRange": "Log!A2:B2", "updatedCells": 2},
                request=httpx.Request("PUT", url),
            )

        output = _run_gs_workflow(
            node_data,
            get_handler=mock_get,
            post_handler=mock_post,
            put_handler=mock_put,
        )
        self.assertIn("updatedRange", output)
        self.assertIn("updatedRows", output)
        self.assertIn("updatedCells", output)
        self.assertIn("success", output)
        self.assertNotIn("updates", output)
        self.assertNotIn("operation", output)
        self.assertEqual(output["updatedRange"], "Log!A2:B2")
        self.assertEqual(output["updatedRows"], 1)
        self.assertEqual(output["updatedCells"], 2)

    def test_update_range_output_fields(self) -> None:
        node_data = {
            "label": "updateReport",
            "credentialId": "cred-1",
            "gsOperation": "updateRange",
            "gsSpreadsheetId": "sheet-1",
            "gsSheetName": "Sheet1",
            "gsUpdateRow": "2",
            "gsValues": '[["Alice", "30"]]',
        }

        def mock_put(url: str, **_kwargs: object) -> httpx.Response:
            return httpx.Response(
                200,
                json={"updatedRange": "Sheet1!A2:B2", "updatedCells": 2},
                request=httpx.Request("PUT", url),
            )

        output = _run_gs_workflow(node_data, put_handler=mock_put)
        self.assertIn("updatedRange", output)
        self.assertIn("updatedCells", output)
        self.assertIn("success", output)
        self.assertNotIn("operation", output)
        self.assertEqual(output["updatedRange"], "Sheet1!A2:B2")
        self.assertEqual(output["updatedCells"], 2)

    def test_clear_range_output_fields(self) -> None:
        node_data = {
            "label": "clearSheet",
            "credentialId": "cred-1",
            "gsOperation": "clearRange",
            "gsSpreadsheetId": "sheet-1",
            "gsSheetName": "Sheet1",
        }

        def mock_post(url: str, **_kwargs: object) -> httpx.Response:
            return httpx.Response(
                200,
                json={"clearedRange": "Sheet1!A:Z"},
                request=httpx.Request("POST", url),
            )

        output = _run_gs_workflow(node_data, post_handler=mock_post)
        self.assertIn("clearedRange", output)
        self.assertIn("success", output)
        self.assertNotIn("operation", output)
        self.assertEqual(output["clearedRange"], "Sheet1!A:Z")

    def test_get_sheet_info_output_fields(self) -> None:
        node_data = {
            "label": "sheetInfo",
            "credentialId": "cred-1",
            "gsOperation": "getSheetInfo",
            "gsSpreadsheetId": "sheet-1",
        }

        def mock_get(url: str, **_kwargs: object) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "sheets": [
                        {"properties": {"title": "Sheet1", "sheetId": 0, "index": 0}},
                        {"properties": {"title": "Data", "sheetId": 123456, "index": 1}},
                    ]
                },
                request=httpx.Request("GET", url),
            )

        output = _run_gs_workflow(node_data, get_handler=mock_get)
        self.assertIn("sheets", output)
        self.assertIn("success", output)
        self.assertNotIn("title", output)
        self.assertNotIn("operation", output)
        self.assertEqual(
            output["sheets"],
            [
                {"title": "Sheet1", "sheetId": 0, "index": 0},
                {"title": "Data", "sheetId": 123456, "index": 1},
            ],
        )


if __name__ == "__main__":
    unittest.main()
