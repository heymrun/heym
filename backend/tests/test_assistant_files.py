"""Files attached to the canvas AI Assistant: what the model gets, and what it may open."""

import json
import tempfile
import unittest
import uuid
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException
from pydantic import ValidationError

from app.api import ai_assistant, chat_files
from app.api.ai_assistant import AIAssistantRequest, FileAttachment
from app.api.chat_files import AssistantFileTools
from app.services.assistant_yolo import MAX_FILE_TOOL_CALLS_PER_TURN, TOOL_BUDGET_MESSAGE
from app.services.file_sandbox import tools
from app.services.file_sandbox.executor import SandboxOutcome
from app.services.file_sandbox.manifest import DriveFileRef, FileAccessError
from tests.test_assistant_yolo_endpoint import _call, _request
from tests.test_assistant_yolo_turn import _answer, _events, _fake_client, _turn

FILE_ID = uuid.uuid4()


def _drive_payload(file_id: uuid.UUID = FILE_ID, name: str = "from-client.xlsx") -> dict[str, Any]:
    return {"name": name, "kind": "file", "content": "", "file_id": str(file_id)}


def _access(name: str = "q3.xlsx") -> SimpleNamespace:
    return SimpleNamespace(
        file=SimpleNamespace(filename=name, size_bytes=2048, mime_type="application/vnd.ms-excel")
    )


def _tool_call(name: str, args: dict[str, Any], call_id: str = "c1") -> SimpleNamespace:
    return SimpleNamespace(
        id=call_id,
        type="function",
        function=SimpleNamespace(name=name, arguments=json.dumps(args)),
    )


class AssistantRequestTests(unittest.TestCase):
    def test_only_files_the_assistant_can_read_are_accepted(self) -> None:
        for bad in (
            {"name": "a.zip", "kind": "zip", "content": "data:application/zip;base64,AA=="},
            {"name": "a.png", "kind": "image", "content": "data:image/png;base64,AA=="},
            {"name": "a.pdf", "kind": "file"},
        ):
            with self.subTest(kind=bad["kind"]):
                with self.assertRaises(ValidationError):
                    _request(attachments=[bad])
                with self.assertRaises(ValidationError):
                    _request(
                        conversation_history=[
                            {"role": "user", "content": "x", "attachments": [bad]}
                        ]
                    )

    def test_a_message_carries_at_most_ten_files(self) -> None:
        with self.assertRaises(ValidationError):
            _request(attachments=[_drive_payload(uuid.uuid4()) for _ in range(11)])


class AssistantMessagesTests(unittest.IsolatedAsyncioTestCase):
    async def _messages(
        self, request: AIAssistantRequest, reachable: dict[uuid.UUID, Any]
    ) -> tuple[list[dict], dict[uuid.UUID, str]]:
        async def access(_db: Any, file_id: uuid.UUID, _user_id: uuid.UUID) -> Any:
            return reachable.get(file_id)

        with patch.object(ai_assistant, "get_accessible_file", AsyncMock(side_effect=access)):
            return await ai_assistant._assistant_messages(AsyncMock(), uuid.uuid4(), request)

    async def test_a_drive_file_is_described_from_its_row_not_inlined(self) -> None:
        messages, files = await self._messages(
            _request(message="What is in it?", attachments=[_drive_payload()]),
            {FILE_ID: _access()},
        )

        content = messages[-1]["content"]
        self.assertTrue(content.startswith("What is in it?\n\n[ATTACHED DRIVE FILE: q3.xlsx · id "))
        self.assertIn("2048 bytes", content)
        self.assertNotIn("from-client.xlsx", content)
        self.assertEqual(files, {FILE_ID: "q3.xlsx"})

    async def test_an_earlier_file_reads_the_same_in_the_next_turn(self) -> None:
        reachable = {FILE_ID: _access()}
        first, _ = await self._messages(
            _request(message="What is in it?", attachments=[_drive_payload()]), reachable
        )
        second, files = await self._messages(
            _request(
                message="Build a workflow for it",
                conversation_history=[
                    {
                        "role": "user",
                        "content": "What is in it?",
                        "attachments": [_drive_payload()],
                    },
                    {"role": "assistant", "content": "Sales by region."},
                ],
            ),
            reachable,
        )

        self.assertEqual(second[0], first[-1])
        self.assertEqual(second[-1], {"role": "user", "content": "Build a workflow for it"})
        self.assertEqual(files, {FILE_ID: "q3.xlsx"})

    async def test_a_file_the_user_cannot_open_is_refused(self) -> None:
        with self.assertRaises(HTTPException) as caught:
            await self._messages(_request(attachments=[_drive_payload()]), {})
        self.assertEqual(caught.exception.status_code, 404)

    async def test_an_earlier_file_that_is_gone_does_not_block_the_conversation(self) -> None:
        messages, files = await self._messages(
            _request(
                conversation_history=[
                    {"role": "user", "content": "Look", "attachments": [_drive_payload()]}
                ]
            ),
            {},
        )
        self.assertIn("[ATTACHED DRIVE FILE: from-client.xlsx", messages[0]["content"])
        self.assertEqual(files, {})

    async def test_source_text_goes_inline(self) -> None:
        messages, files = await self._messages(
            _request(
                message="Explain", attachments=[{"name": "a.py", "kind": "text", "content": "x=1"}]
            ),
            {},
        )
        self.assertEqual(messages[-1]["content"], "Explain\n\n[ATTACHED FILE: a.py]\nx=1")
        self.assertEqual(files, {})


class AssistantEndpointTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        patcher = patch.object(
            ai_assistant, "get_accessible_file", AsyncMock(return_value=_access())
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    async def test_every_mode_reads_attached_files(self) -> None:
        for mode in ({}, {"ask_mode": True}, {"yolo_mode": True}):
            with self.subTest(mode=mode):
                turn = (await _call(_request(attachments=[_drive_payload()], **mode)))["turn"]
                self.assertIsInstance(turn["files"], AssistantFileTools)
                self.assertIn("## Attached files", turn["system_prompt"])
                # Only YOLO mode may run other workflows.
                self.assertEqual(turn["run_workflow"] is not None, "yolo_mode" in mode)

    async def test_a_conversation_without_files_is_unchanged(self) -> None:
        plain = await _call(_request())
        yolo = await _call(_request(yolo_mode=True))

        self.assertIsNone(plain["turn"])
        self.assertNotIn("## Attached files", plain["stream_prompt"])
        self.assertIsNone(yolo["turn"]["files"])


class AssistantFileToolsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.user = SimpleNamespace(id=uuid.uuid4(), email="a@example.com")
        with patch(
            "app.services.file_sandbox.workspace.sandbox_root", return_value=self.root / "ws"
        ):
            self.files = AssistantFileTools(
                user=self.user, conversation_id=uuid.uuid4(), files={FILE_ID: "q3.xlsx"}
            )
        self.source = self.root / "q3.xlsx"
        self.source.write_bytes(b"xlsx")
        self.ref = DriveFileRef(
            id=FILE_ID,
            name="q3.xlsx",
            mime=None,
            size=4,
            created_at=None,
            source=None,
            workflow_id=None,
            shared=False,
            storage_path=self.source,
        )

    def test_offers_reading_only(self) -> None:
        offered = [schema["function"]["name"] for schema in self.files.schemas()]
        self.assertEqual(offered, ["inspect_file", "run_python"])
        for name in ("create_file", "clear_workspace", "load_url", "list_files"):
            self.assertFalse(self.files.handles(name), name)

    def test_the_step_names_the_file_not_its_id(self) -> None:
        self.assertEqual(
            self.files.step_label("inspect_file", {"file": str(FILE_ID)}),
            'Inspecting "q3.xlsx"...',
        )
        self.assertEqual(
            self.files.step_label("inspect_file", {"file": "other.csv"}),
            'Inspecting "other.csv"...',
        )

    async def test_only_attached_files_resolve_and_nothing_is_saved(self) -> None:
        resolve = MagicMock(return_value=[self.ref])

        def sandbox(workspace: Any, _payload: dict[str, Any]) -> SandboxOutcome:
            (workspace.out_dir / "export.csv").write_text("a,b")
            return SandboxOutcome(success=True, stdout="42\n")

        with (
            patch.object(tools.FileToolbox, "_session", return_value=MagicMock()),
            patch.object(tools, "resolve_files", resolve),
            patch.object(tools, "still_accessible", return_value=set()),
            patch.object(tools, "run_in_sandbox", side_effect=sandbox),
            patch("app.services.file_storage.store_file_sync") as store,
            patch.object(chat_files, "audit") as audit,
        ):
            outcome = await self.files.call(
                "run_python", {"code": "print(42)", "files": [str(FILE_ID)]}
            )

        result = json.loads(outcome.result)
        self.assertEqual(result.get("stdout"), "42\n", outcome.result)
        self.assertNotIn("generated_files", result)
        self.assertEqual(outcome.status, "success")
        self.assertEqual(resolve.call_args.kwargs["scope"].file_ids, frozenset({FILE_ID}))
        self.assertEqual(resolve.call_args.args[1], self.user.id)
        self.assertEqual(audit.call_args.kwargs["action"], "drive.chat_mount")
        store.assert_not_called()

    async def test_a_file_outside_the_conversation_is_an_error_for_the_model(self) -> None:
        with (
            patch.object(tools.FileToolbox, "_session", return_value=MagicMock()),
            patch.object(
                tools,
                "resolve_files",
                side_effect=FileAccessError("File not found or not accessible: x"),
            ),
        ):
            outcome = await self.files.call("inspect_file", {"file": str(uuid.uuid4())})
        self.assertEqual(outcome.status, "error")
        self.assertIn("not accessible", outcome.result)


class AssistantFileTurnTests(unittest.IsolatedAsyncioTestCase):
    def _reader(self) -> MagicMock:
        reader = MagicMock()
        reader.schemas.return_value = tools.read_tool_schemas()
        reader.handles.side_effect = lambda name: name in tools.READ_TOOL_NAMES
        reader.step_label.return_value = 'Inspecting "q3.xlsx"...'
        reader.display_args.side_effect = lambda _name, args: args
        reader.call = AsyncMock(
            return_value=SimpleNamespace(
                result='{"summary": {"kind": "xlsx"}}', summary="q3.xlsx · xlsx", status="success"
            )
        )
        return reader

    async def test_reads_the_file_then_answers(self) -> None:
        client, completions = _fake_client(
            [
                _answer("Let me look.", [_tool_call("inspect_file", {"file": "q3.xlsx"})]),
                _answer("```json\n{}\n```"),
            ]
        )
        events = await _events(_turn(client, None, files=self._reader()))

        self.assertEqual(
            [event["type"] for event in events],
            ["content", "tool_start", "tool_end", "content", "done"],
        )
        self.assertEqual(events[1]["label"], 'Inspecting "q3.xlsx"...')
        self.assertEqual(events[2]["response_summary"], "q3.xlsx · xlsx")
        # The fence must start its own line, or the canvas cannot read the workflow.
        self.assertEqual(events[3]["text"], "\n\n```json\n{}\n```")
        offered = [tool["function"]["name"] for tool in completions.calls[0]["tools"]]
        self.assertEqual(offered, ["inspect_file", "run_python"])
        self.assertIn("xlsx", completions.calls[1]["messages"][-1]["content"])

    async def test_other_workflows_cannot_run_outside_yolo(self) -> None:
        call = _tool_call("execute_workflow", {"workflow_id": str(uuid.uuid4()), "inputs": {}})
        client, _ = _fake_client([_answer(None, [call]), _answer("ok")])

        events = await _events(_turn(client, None, files=self._reader()))

        self.assertEqual(events[1]["status"], "error")
        self.assertIn("Unknown tool", events[1]["response_summary"])

    async def test_file_calls_are_limited_per_turn(self) -> None:
        reader = self._reader()
        calls = [
            _tool_call("inspect_file", {"file": "q3.xlsx"}, f"c{index}")
            for index in range(MAX_FILE_TOOL_CALLS_PER_TURN + 1)
        ]
        client, completions = _fake_client([_answer(None, calls), _answer("done")])

        await _events(_turn(client, None, files=reader, cancel_event=Event()))

        self.assertEqual(reader.call.await_count, MAX_FILE_TOOL_CALLS_PER_TURN)
        self.assertIn(TOOL_BUDGET_MESSAGE, completions.calls[1]["messages"][-1]["content"])


class AttachmentBlockTests(unittest.TestCase):
    def test_the_block_points_to_tools_the_assistant_has(self) -> None:
        block = ai_assistant._attachment_block(
            FileAttachment(name="q3.xlsx", kind="file", file_id=FILE_ID)
        )
        self.assertIn("inspect_file and run_python", block)
