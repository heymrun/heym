"""Chat's ``load_url`` and ``create_file``: wiring, workspace, audit and validation."""

import json
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import patch

from app.api import chat_files
from app.api.chat_files import ChatFileTools
from app.services.file_sandbox import tools
from app.services.file_sandbox.executor import SandboxOutcome
from app.services.file_sandbox.manifest import DriveFileRef
from app.services.file_sandbox.tools import FileToolbox
from app.services.web_page_loader import WebPage, WebPageError


class _Session:
    def __enter__(self) -> "_Session":
        return self

    def __exit__(self, *_args: object) -> None:
        return None


class _Rooted:
    def _root(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        patcher = patch("app.services.file_sandbox.workspace.sandbox_root", return_value=self.root)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self._tmp.cleanup)

    def _tools(self, *, allow_python: bool = True) -> ChatFileTools:
        user = SimpleNamespace(id=uuid.uuid4(), email="a@example.com")
        return ChatFileTools(user=user, conversation_id=uuid.uuid4(), allow_python=allow_python)


def _page(text: str, status: int = 200) -> WebPage:
    return WebPage(
        url="https://example.com/a?token=secret",
        final_url="https://example.com/a?token=secret",
        title="Haber",
        status=status,
        text=text,
        total_chars=len(text),
    )


class SchemaTests(_Rooted, TestCase):
    def setUp(self) -> None:
        self._root()

    def test_chat_offers_both_tools(self) -> None:
        names = [s["function"]["name"] for s in self._tools().schemas()]
        self.assertIn("create_file", names)
        self.assertIn("load_url", names)
        self.assertTrue(ChatFileTools.handles("create_file"))
        self.assertTrue(ChatFileTools.handles("load_url"))

    def test_a_skill_chat_keeps_load_url_but_not_the_file_writers(self) -> None:
        names = [s["function"]["name"] for s in self._tools(allow_python=False).schemas()]
        self.assertIn("load_url", names)
        self.assertNotIn("create_file", names)
        self.assertNotIn("run_python", names)

    def test_the_agent_node_does_not_get_create_file(self) -> None:
        self.assertNotIn("create_file", tools.tool_names(include_clear=False))

    def test_step_rows(self) -> None:
        self.assertEqual(
            ChatFileTools.step_label("create_file", {"format": "word", "filename": "Rapor"}),
            'Creating "Rapor.docx"...',
        )
        self.assertEqual(
            ChatFileTools.step_label("load_url", {"url": "haber.example.com/x"}),
            "Reading haber.example.com...",
        )
        shown = ChatFileTools.display_args(
            "create_file",
            {
                "format": "xlsx",
                "content": "x" * 9000,
                "sheets": [{"name": "S", "columns": ["a"], "rows": [[1]] * 500}],
            },
        )
        self.assertLess(len(shown["content"]), 4100)
        self.assertEqual(shown["sheets"], [{"name": "S", "columns": ["a"], "rows": 500}])


class LoadUrlTests(_Rooted, IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._root()

    async def test_page_text_is_capped_for_the_model_and_kept_whole_in_the_workspace(self) -> None:
        chat = self._tools()
        text = "ğ" * 25_000
        with (
            patch.object(chat_files, "guard_page_url"),
            patch.object(chat_files, "load_page", return_value=_page(text)),
            patch.object(chat_files, "audit") as audit,
        ):
            outcome = await chat.call("load_url", {"url": "example.com/a?token=secret"})
        result = json.loads(outcome.result)
        self.assertEqual(outcome.status, "success")
        self.assertTrue(result["untrusted_web_content"])
        self.assertEqual(len(result["text"]), 20_000)
        self.assertIn("truncated", result)
        self.assertTrue(result["saved_path"].startswith("/input/web/example.com-"))
        saved = chat.workspace.in_dir / "web" / result["saved_path"].rsplit("/", 1)[-1]
        body = saved.read_text(encoding="utf-8")
        self.assertTrue(body.startswith("# Haber\n\nSource: https://example.com/a"))
        self.assertIn(text, body)
        self.assertIn(result["saved_path"], chat.workspace_block())
        kwargs = audit.call_args.kwargs
        self.assertEqual((kwargs["action"], kwargs["outcome"]), ("chat.load_url", "success"))
        self.assertEqual(kwargs["target_name"], "example.com/a")
        self.assertNotIn("secret", json.dumps(kwargs, default=str))

    async def test_an_error_page_carries_a_warning(self) -> None:
        with (
            patch.object(chat_files, "guard_page_url"),
            patch.object(chat_files, "load_page", return_value=_page("Not found", 404)),
            patch.object(chat_files, "audit"),
        ):
            outcome = await self._tools().call("load_url", {"url": "example.com/x"})
        self.assertIn("HTTP 404", json.loads(outcome.result)["warning"])

    async def test_a_page_that_cannot_be_read_is_an_audited_failure(self) -> None:
        with (
            patch.object(chat_files, "guard_page_url"),
            patch.object(
                chat_files, "load_page", side_effect=WebPageError("The page did not load in time.")
            ),
            patch.object(chat_files, "audit") as audit,
        ):
            outcome = await self._tools().call("load_url", {"url": "example.com"})
        self.assertEqual(outcome.status, "error")
        self.assertEqual(outcome.summary, "Error: The page did not load in time.")
        self.assertEqual(audit.call_args.kwargs["outcome"], "failure")

    async def test_create_file_is_refused_in_a_skill_chat(self) -> None:
        chat = self._tools(allow_python=False)
        with patch.object(tools, "run_in_sandbox") as sandbox:
            outcome = await chat.call("create_file", {"format": "pdf", "content": "x"})
        self.assertEqual(outcome.status, "error")
        self.assertIn("skill", outcome.summary)
        sandbox.assert_not_called()


def _ref(path: Path, name: str) -> DriveFileRef:
    return DriveFileRef(
        id=uuid.uuid4(),
        name=name,
        mime="image/png",
        size=path.stat().st_size,
        created_at=datetime.now(timezone.utc),
        source="Chat",
        workflow_id=None,
        shared=False,
        storage_path=path,
    )


class CreateFileTests(_Rooted, TestCase):
    def setUp(self) -> None:
        self._root()
        self.chat = self._tools()
        self.photo = self.root / "foto.png"
        self.photo.write_bytes(b"png")
        self.ref = _ref(self.photo, "foto.png")
        for item in (
            patch.object(FileToolbox, "_session", return_value=_Session()),
            patch.object(
                tools,
                "resolve_files",
                side_effect=lambda _db, _u, names, **_k: [self.ref] if names else [],
            ),
            patch.object(tools, "still_accessible", side_effect=lambda _db, _u, ids: set(ids)),
        ):
            item.start()
            self.addCleanup(item.stop)

    def _sandbox(self, success: bool = True, error: str | None = None) -> Any:
        payloads: list[dict] = []

        def run(workspace: Any, payload: dict) -> SandboxOutcome:
            payloads.append(payload)
            if success:
                (workspace.out_dir / payload["spec"]["filename"]).write_bytes(b"%PDF-1.7")
                return SandboxOutcome(
                    success=True, result={"name": payload["spec"]["filename"], "pages": 2}
                )
            return SandboxOutcome(success=False, error=error)

        return run, payloads

    def test_the_file_is_made_in_the_sandbox_and_saved_to_drive(self) -> None:
        run, payloads = self._sandbox()
        stored = [
            {"id": "f1", "name": "Fotoğraflar.pdf", "download_path": "/api/files/f1/download"}
        ]
        with (
            patch.object(tools, "run_in_sandbox", side_effect=run),
            patch.object(tools, "store_outputs", return_value=(stored, [])) as store,
        ):
            result = self.chat.toolbox.call(
                "create_file",
                {"format": "PDF", "filename": "Fotoğraflar", "images": ["foto.png"]},
            )
        self.assertEqual(result, {"ok": True, "file": stored[0], "pages": 2})
        payload = payloads[0]
        self.assertEqual(payload["mode"], "create")
        self.assertIn("heym_docs", payload["modules"])
        self.assertEqual(payload["spec"]["filename"], "Fotoğraflar.pdf")
        self.assertEqual(payload["spec"]["images"], [f"/input/{self.ref.id.hex}/foto.png"])
        self.assertEqual([c.name for c in store.call_args.args[0]], ["Fotoğraflar.pdf"])
        self.assertEqual(store.call_args.kwargs["source_label"], "Chat")

    def test_bad_arguments_never_start_a_sandbox(self) -> None:
        cases = (
            {"format": "exe"},
            {"format": "pdf", "content": "x" * 1_000_001},
            {"format": "xlsx", "sheets": "rows"},
            {"format": "xlsx", "sheets": [{"rows": "abc"}]},
        )
        with patch.object(tools, "run_in_sandbox") as sandbox:
            for args in cases:
                with self.subTest(args=str(args)[:40]):
                    self.assertIn("error", self.chat.toolbox.call("create_file", args))
        sandbox.assert_not_called()

    def test_a_sandbox_refusal_reaches_the_model(self) -> None:
        run, _payloads = self._sandbox(success=False, error="Pass `sheets` for a spreadsheet.")
        with (
            patch.object(tools, "run_in_sandbox", side_effect=run),
            patch.object(tools, "store_outputs", return_value=([], [])),
        ):
            result = self.chat.toolbox.call("create_file", {"format": "xlsx"})
        self.assertEqual(result, {"ok": False, "error": "Pass `sheets` for a spreadsheet."})

    def test_the_agent_toolbox_does_not_run_create_file(self) -> None:
        toolbox = FileToolbox(self.chat.workspace, uuid.uuid4(), source_label="Agent")
        with patch.object(tools, "run_in_sandbox") as sandbox:
            result = toolbox.call("create_file", {"format": "pdf", "content": "x"})
        self.assertIn("Unknown file tool", result["error"])
        sandbox.assert_not_called()
