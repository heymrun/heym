"""A converted document holds its own content and linked public pictures, nothing else.

Each output format is converted from sources that also name a file and an address beside them.
"""

import base64
import http.server
import io
import json
import shutil
import tempfile
import threading
import unittest
import zipfile
from collections.abc import Callable
from pathlib import Path
from unittest.mock import MagicMock, patch

import httpx

from app.services import pandoc_runner
from app.services.file_conversion_service import convert_file

OTHER_FILE = b"OTHER-FILE-CONTENT-7431"
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)
PNG_URI = "data:image/png;base64," + base64.b64encode(PNG).decode("ascii")
PUBLIC_IMAGE = "https://pictures.example.com/a.png"


def _can_write_pdf() -> bool:
    program = shutil.which("weasyprint")
    return program is not None and pandoc_runner._limits_protocols(program)


def _content(target: str, blob: bytes) -> bytes:
    """Everything a converted file holds, unpacked."""
    if target in ("docx", "epub"):
        with zipfile.ZipFile(io.BytesIO(blob)) as archive:
            return b"".join(archive.read(name) for name in archive.namelist())
    if target != "pdf":
        return blob
    from pypdf import PdfReader
    from pypdf.generic import StreamObject

    reader = PdfReader(io.BytesIO(blob))
    parts = [page.extract_text().encode("utf-8") for page in reader.pages]
    for number in range(1, int(reader.trailer["/Size"])):
        entry = reader.get_object(number)
        if isinstance(entry, StreamObject):
            parts.append(entry.get_data())
    return b"".join(parts)


class _Server(http.server.BaseHTTPRequestHandler):
    seen: list[str] = []

    def do_GET(self) -> None:  # noqa: N802
        self.seen.append(self.path)
        self.send_response(200)
        self.send_header("content-type", "image/png")
        self.end_headers()
        self.wfile.write(PNG)

    def log_message(self, *args: object) -> None:
        pass


class ConvertedDocumentsHoldTheirOwnContentTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.other = Path(folder.name) / "other.txt"
        self.other.write_bytes(OTHER_FILE)
        _Server.seen = []
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Server)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.address = f"http://127.0.0.1:{self.server.server_address[1]}"

    def _sources(self) -> list[tuple[str, str, str]]:
        path, local, address = self.other, self.other.as_uri(), self.address
        page = f"""<html><head><link rel="stylesheet" href="{address}/style.css">
            <link rel="attachment" href="{local}"><style>@import url("{address}/i.css");</style>
            </head><body><h1>Report</h1><img src="{local}"><img src="{path}">
            <img src="{address}/a.png"><object data="{local}"></object>
            <iframe src="{address}/frame"></iframe><embed src="{address}/embed">
            <a rel="attachment" href="{local}">file</a>
            <a rel="attachment" href="{address}/attached">web</a>
            <p style="background: url({address}/back.png)">Last line</p></body></html>"""
        text = f"""# Report\n\n![one]({path})\n\n![two]({local})\n\n![three]({address}/a.png)\n
[file]({local}){{rel="attachment"}}\n\n<a rel="attachment" href="{local}">raw</a>\n
<img src='{address}/raw.png'>\n\n<link rel="attachment" href="{local}">\n\nLast line\n"""
        return [("a.html", "text/html", page), ("a.md", "text/markdown", text)]

    def _assert_own_content(self, target: str) -> None:
        for name, mime, source in self._sources():
            with self.subTest(source=name, target=target):
                converted = convert_file(
                    src_bytes=source.encode(),
                    src_mime=mime,
                    src_filename=name,
                    target_format=target,
                )
                content = _content(target, converted.content)
                self.assertNotIn(OTHER_FILE, content)
                self.assertNotIn(base64.b64encode(OTHER_FILE)[:24], content)
                self.assertEqual(_Server.seen, [])
                if target != "pdf":
                    self.assertIn(b"Last line", content)

    def test_office_and_text_outputs(self) -> None:
        for target in ("docx", "epub", "html", "md", "txt"):
            self._assert_own_content(target)

    @unittest.skipUnless(_can_write_pdf(), "needs WeasyPrint 68 or newer")
    def test_pdf_output(self) -> None:
        self._assert_own_content("pdf")

    @unittest.skipUnless(_can_write_pdf(), "needs WeasyPrint 68 or newer")
    def test_a_pdf_shows_only_what_its_page_holds(self) -> None:
        """WeasyPrint itself loads data URIs only."""
        page = self.other.with_name("page.html")
        out = self.other.with_name("out.pdf")
        page.write_text(self._sources()[0][2], "utf-8")

        pandoc_runner.write_pdf(page, out)

        self.assertNotIn(OTHER_FILE, _content("pdf", out.read_bytes()))
        self.assertEqual(_Server.seen, [])

    def test_an_old_weasyprint_is_refused(self) -> None:
        with (
            patch("shutil.which", return_value="/usr/bin/weasyprint"),
            patch.object(pandoc_runner, "_limits_protocols", return_value=False),
            patch("subprocess.run") as run,
            self.assertRaisesRegex(ValueError, "68 or newer"),
        ):
            pandoc_runner.write_pdf(Path("page.html"), Path("out.pdf"))
        run.assert_not_called()


class WebImagesTests(unittest.TestCase):
    def _convert(self, target: str, source: str, fetch: Callable[[str], str | None]) -> bytes:
        with patch.object(pandoc_runner, "_fetch_image", side_effect=fetch):
            converted = convert_file(
                src_bytes=source.encode(),
                src_mime="text/markdown",
                src_filename="a.md",
                target_format=target,
            )
        return _content(target, converted.content)

    def test_a_public_picture_stays_in_the_document(self) -> None:
        for target in ("docx", "epub"):
            with self.subTest(target=target):
                content = self._convert(target, f"![a]({PUBLIC_IMAGE})", lambda _url: PNG_URI)
                self.assertIn(PNG, content)

    @unittest.skipUnless(_can_write_pdf(), "needs WeasyPrint 68 or newer")
    def test_a_public_picture_stays_in_the_pdf(self) -> None:
        from pypdf import PdfReader

        with patch.object(pandoc_runner, "_fetch_image", return_value=PNG_URI):
            converted = convert_file(
                src_bytes=f"![a]({PUBLIC_IMAGE}?w=1&h=2)".encode(),
                src_mime="text/markdown",
                src_filename="a.md",
                target_format="pdf",
            )
        pages = PdfReader(io.BytesIO(converted.content)).pages
        self.assertEqual(sum(len(page.images) for page in pages), 1)

    def test_a_picture_that_cannot_be_loaded_does_not_stop_the_conversion(self) -> None:
        content = self._convert("docx", f"![a]({PUBLIC_IMAGE})\n\nLast line", lambda _url: None)
        self.assertIn(b"Last line", content)

    def test_only_so_many_pictures_are_loaded_and_each_once(self) -> None:
        with patch.object(pandoc_runner, "_fetch_image", return_value=PNG_URI) as fetch:
            images = pandoc_runner.WebImages()
            for number in range(pandoc_runner.MAX_WEB_IMAGES + 5):
                images.data_uri(f"https://example.com/{number}.png")
                images.data_uri("https://example.com/0.png")
        self.assertEqual(fetch.call_count, pandoc_runner.MAX_WEB_IMAGES)

    def test_word_files_keep_their_own_pictures(self) -> None:
        document = {
            "pandoc-api-version": [1, 23],
            "meta": {},
            "blocks": [
                {"t": "Para", "c": [{"t": "Image", "c": [["", [], []], [], [PNG_URI, ""]]}]},
            ],
        }
        with tempfile.TemporaryDirectory() as folder:
            source, word = Path(folder) / "d.json", Path(folder) / "d.docx"
            source.write_text(json.dumps(document), "utf-8")
            pandoc_runner.convert(source, "json", "docx", word)
            converted = convert_file(
                src_bytes=word.read_bytes(),
                src_mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                src_filename="d.docx",
                target_format="epub",
            )
        self.assertIn(PNG, _content("epub", converted.content))


class FetchImageTests(unittest.TestCase):
    def _fetch(self, response: httpx.Response) -> str | None:
        client = httpx.Client(transport=httpx.MockTransport(lambda _request: response))
        with (
            patch.object(pandoc_runner, "guard_http_url"),
            patch.object(pandoc_runner, "get_guarded_http_client", return_value=client),
        ):
            return pandoc_runner._fetch_image(PUBLIC_IMAGE)

    def test_a_picture_becomes_a_data_uri(self) -> None:
        response = httpx.Response(200, headers={"content-type": "image/png"}, content=PNG)
        self.assertEqual(self._fetch(response), PNG_URI)

    def test_anything_but_a_picture_is_refused(self) -> None:
        for headers, status in (
            ({"content-type": "text/html"}, 200),
            ({"content-type": 'image/png"onload="x'}, 200),
            ({"content-type": "image/png"}, 404),
            ({}, 200),
        ):
            with self.subTest(headers=headers, status=status):
                self.assertIsNone(self._fetch(httpx.Response(status, headers=headers, content=PNG)))

    def test_a_picture_that_is_too_large_is_refused(self) -> None:
        response = httpx.Response(200, headers={"content-type": "image/png"}, content=PNG)
        with patch.object(pandoc_runner, "MAX_WEB_IMAGE_BYTES", len(PNG) - 1):
            self.assertIsNone(self._fetch(response))

    def test_only_public_addresses_are_loaded(self) -> None:
        client = MagicMock()
        with patch.object(pandoc_runner, "get_guarded_http_client", return_value=client):
            for url in ("http://127.0.0.1:5432/a.png", "http://169.254.169.254/latest/a.png"):
                with self.subTest(url=url):
                    self.assertIsNone(pandoc_runner._fetch_image(url))
        client.stream.assert_not_called()
