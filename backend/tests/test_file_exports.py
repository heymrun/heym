"""A Drive file as a PDF or as a Google document: who may do it, and what is refused."""

import io
import tempfile
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
from fastapi import HTTPException

from app.api import file_exports
from app.db.models import CredentialType
from app.models.schemas import GoogleDriveExportRequest
from app.services import file_conversion_service, pandoc_runner
from app.services.encryption import encrypt_config
from tests.test_converter_document_content import _can_write_pdf

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


class FileExportTestCase(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.user = SimpleNamespace(id=uuid.uuid4(), email="owner@example.com")
        self.db = AsyncMock()
        self.row: SimpleNamespace | None = None
        reached = patch.object(file_exports, "get_accessible_file", side_effect=self._reach)
        self.reached = reached.start()
        path = patch.object(
            file_exports, "get_file_path", side_effect=lambda row: self.folder / row.filename
        )
        path.start()
        audit = patch.object(file_exports, "audit")
        self.audit = audit.start()
        for patcher in (reached, path, audit):
            self.addCleanup(patcher.stop)

    def _file(self, name: str, content: bytes, mime: str) -> uuid.UUID:
        (self.folder / name).write_bytes(content)
        self.row = SimpleNamespace(
            id=uuid.uuid4(), filename=name, mime_type=mime, owner_id=self.user.id
        )
        return self.row.id

    async def _reach(
        self, _db: object, file_id: uuid.UUID, user_id: uuid.UUID
    ) -> SimpleNamespace | None:
        if self.row is None or file_id != self.row.id or user_id != self.user.id:
            return None
        return SimpleNamespace(file=self.row)

    async def _refused(self, call: object, status: int) -> str:
        with self.assertRaises(HTTPException) as refused:
            await call
        self.assertEqual(refused.exception.status_code, status)
        self.audit.assert_not_called()
        return refused.exception.detail


class PdfTests(FileExportTestCase):
    @unittest.skipUnless(_can_write_pdf(), "needs WeasyPrint 68 or newer")
    async def test_a_word_file_becomes_a_pdf(self) -> None:
        from pypdf import PdfReader

        source, word = self.folder / "in.md", self.folder / "Größe & Maß.docx"
        source.write_text("# Amendment 1\n\nThe buyer gives **60 days** of notice.", "utf-8")
        pandoc_runner.convert(source, "markdown", "docx", word)
        file_id = self._file(word.name, word.read_bytes(), DOCX)
        before = set(self.folder.iterdir())

        answer = await file_exports.download_file_as_pdf(file_id, user=self.user, db=self.db)

        page = PdfReader(io.BytesIO(answer.body)).pages[0]
        self.assertIn("The buyer gives 60 days of notice.", page.extract_text())
        self.assertAlmostEqual(float(page.mediabox.width), 595, delta=1, msg="A4")
        self.assertEqual(
            answer.headers["content-disposition"],
            "attachment; filename*=utf-8''Gr%C3%B6%C3%9Fe%20%26%20Ma%C3%9F.pdf",
        )
        self.assertEqual(self.audit.call_args.kwargs["format"], "pdf")
        self.assertEqual(set(self.folder.iterdir()), before, "nothing is stored")

    async def test_other_files_are_refused(self) -> None:
        for name, mime in (
            ("a.xlsx", "application/octet-stream"),
            ("a.csv", "text/csv"),
            ("a.pdf", "application/pdf"),
            ("a.png", "image/png"),
        ):
            with self.subTest(name=name):
                file_id = self._file(name, b"x", mime)
                await self._refused(
                    file_exports.download_file_as_pdf(file_id, user=self.user, db=self.db), 422
                )

    async def test_a_file_out_of_reach_is_not_found(self) -> None:
        file_id = self._file("a.md", b"x", "text/markdown")
        stranger = SimpleNamespace(id=uuid.uuid4(), email="other@example.com")
        with patch.object(file_conversion_service, "document_as_pdf") as convert:
            await self._refused(
                file_exports.download_file_as_pdf(file_id, user=stranger, db=self.db), 404
            )
        convert.assert_not_called()


class GoogleDriveTests(FileExportTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.credential: SimpleNamespace | None = SimpleNamespace(
            id=uuid.uuid4(),
            type=CredentialType.google_drive,
            encrypted_config=encrypt_config({"access_token": "t"}),
        )
        access = patch.object(
            file_exports,
            "get_accessible_credential",
            AsyncMock(side_effect=lambda *_args: self.credential),
        )
        service = patch.object(file_exports, "GoogleDriveService")
        session = patch.object(file_exports, "SessionLocal", MagicMock())
        access.start()
        self.service = service.start()
        session.start()
        for patcher in (access, service, session):
            self.addCleanup(patcher.stop)
        self.upload = self.service.return_value.upload_file
        self.upload.return_value = {
            "id": "g-1",
            "name": "Open contracts",
            "mime_type": "",
            "url": "https://docs.google.com/spreadsheets/d/g-1/edit",
        }

    def _save(self, file_id: uuid.UUID) -> object:
        payload = GoogleDriveExportRequest(credential_id=uuid.uuid4())
        return file_exports.save_file_to_google_drive(file_id, payload, user=self.user, db=self.db)

    async def test_each_kind_of_file_becomes_a_doc_or_a_sheet(self) -> None:
        for name, kind in (
            ("Open contracts.xlsx", "spreadsheet"),
            ("Open contracts.CSV", "spreadsheet"),
            ("Open contracts.docx", "document"),
            ("Open contracts.md", "document"),
        ):
            with self.subTest(name=name):
                file_id = self._file(name, b"content", "application/octet-stream")
                answer = await self._save(file_id)
                sent = self.upload.call_args.kwargs
                self.assertEqual((answer.kind, sent["name"]), (kind, "Open contracts"))
                self.assertEqual(sent["convert_to"], f"application/vnd.google-apps.{kind}")
                self.assertNotEqual(sent["mime_type"], "application/octet-stream")
        self.assertEqual(self.audit.call_args.kwargs["action"], "drive.google_export")

    async def test_a_credential_out_of_reach_or_of_another_kind_is_refused(self) -> None:
        file_id = self._file("a.docx", b"x", DOCX)
        self.credential.type = CredentialType.gmail
        await self._refused(self._save(file_id), 404)
        self.credential = None
        await self._refused(self._save(file_id), 404)
        self.service.assert_not_called()

    async def test_a_file_out_of_reach_never_reaches_google(self) -> None:
        self._file("a.docx", b"x", DOCX)
        await self._refused(self._save(uuid.uuid4()), 404)
        self.service.assert_not_called()

    async def test_a_pdf_and_other_files_stay_what_they_are(self) -> None:
        plain = "application/octet-stream"
        for name, stored, sent_as in (
            ("Offer v1.2.pdf", "application/pdf", "application/pdf"),
            ("Kickoff.PPTX", "application/vnd.ms-powerpoint", "application/vnd.ms-powerpoint"),
            ("logo.png", "image/png", "image/png"),
            ("Makefile", "", plain),
            # A type of Google's own would turn the file into something else.
            ("page.bin", "application/vnd.google-apps.document", plain),
        ):
            with self.subTest(name=name):
                answer = await self._save(self._file(name, b"%PDF-1.7", stored))
                sent = self.upload.call_args.kwargs
                self.assertEqual((answer.kind, sent["name"]), ("file", name))
                self.assertEqual((sent["convert_to"], sent["mime_type"]), ("", sent_as))
                self.assertEqual(sent["content"], b"%PDF-1.7")

    async def test_failures_say_what_to_do(self) -> None:
        file_id = self._file("a.docx", b"x", DOCX)
        request = httpx.Request("POST", "https://oauth2.googleapis.com/token")
        for error, status, says in (
            (
                httpx.HTTPStatusError("400", request=request, response=httpx.Response(400)),
                422,
                "Reconnect it",
            ),
            (httpx.ConnectError("down"), 502, "could not be reached"),
            (ValueError("Google Drive node: Drive API error 403: Quota"), 422, "Drive API error"),
        ):
            with self.subTest(error=type(error).__name__):
                self.upload.side_effect = error
                detail = await self._refused(self._save(file_id), status)
                self.assertIn(says, detail)
                self.assertNotIn("node:", detail)


if __name__ == "__main__":
    unittest.main()
