"""Convert documents with pandoc and WeasyPrint, from the document itself.

Pandoc runs with ``--sandbox``, which reads the source file only, and WeasyPrint loads data URIs
only. Pictures on the public web are part of the result: Heym fetches them through the egress
guard first and puts them into the document.
"""

from __future__ import annotations

import base64
import functools
import html
import json
import logging
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import httpx

from app.services.ssrf_guard import get_guarded_http_client, guard_http_url

logger = logging.getLogger(__name__)

MAX_WEB_IMAGES = 30
MAX_WEB_IMAGE_BYTES = 10 * 1024 * 1024
WEB_IMAGE_TIMEOUT_SECONDS = 10.0
PDF_TIMEOUT_SECONDS = 180

_SANDBOX = "--sandbox"
_WEB = ("http://", "https://")
# The inputs whose pictures are links; a Word file carries its own.
_LINKED_IMAGE_FORMATS = frozenset({"html", "markdown"})
# These outputs hold their pictures; the others keep the link.
_EMBEDDING_TARGETS = frozenset({"docx", "epub"})
_HTML_IMAGE = re.compile(r'<(?:img|embed)\b([^>]*?)\ssrc="(https?://[^"]+)"', re.IGNORECASE)


class WebImages:
    """The public pictures of one document as data URIs, each fetched once."""

    def __init__(self) -> None:
        self._found: dict[str, str | None] = {}

    def data_uri(self, url: str) -> str | None:
        """The picture, or None when it may not or cannot be loaded."""
        if url not in self._found:
            if len(self._found) >= MAX_WEB_IMAGES:
                return None
            self._found[url] = _fetch_image(url)
        return self._found[url]


def _fetch_image(url: str) -> str | None:
    try:
        guard_http_url(url, subject="Document image URL")
        with get_guarded_http_client().stream(
            "GET", url, timeout=WEB_IMAGE_TIMEOUT_SECONDS, follow_redirects=True
        ) as response:
            mime = response.headers.get("content-type", "").split(";")[0].strip().lower()
            if response.status_code != 200 or not re.fullmatch(r"image/[a-z0-9.+-]+", mime):
                return None
            data = bytearray()
            for chunk in response.iter_bytes():
                data += chunk
                if len(data) > MAX_WEB_IMAGE_BYTES:
                    return None
    except (httpx.HTTPError, httpx.InvalidURL, ValueError) as exc:
        logger.info("A picture of a converted document was not loaded: %s", type(exc).__name__)
        return None
    return f"data:{mime};base64,{base64.b64encode(bytes(data)).decode('ascii')}"


def _embed_in_tree(document: Any, images: WebImages) -> None:
    """Replace the web address of every picture in a pandoc JSON document by the picture."""
    waiting = [document]
    while waiting:
        node = waiting.pop()
        if isinstance(node, list):
            waiting.extend(node)
        elif isinstance(node, dict):
            if node.get("t") == "Image":
                target = node["c"][2]
                if target[0].lower().startswith(_WEB):
                    target[0] = images.data_uri(target[0]) or target[0]
            waiting.extend(node.values())


def _embed_in_html(page: str, images: WebImages) -> str:
    def picture(match: re.Match[str]) -> str:
        found = images.data_uri(html.unescape(match.group(2)))
        return f'<img{match.group(1)} src="{found}"' if found else match.group(0)

    return _HTML_IMAGE.sub(picture, page)


@functools.lru_cache(maxsize=4)
def _limits_protocols(program: str) -> bool:
    """Whether this WeasyPrint can be told what it may load; versions before 67 cannot."""
    usage = subprocess.run([program, "--help"], capture_output=True, text=True, timeout=60)
    return "--allowed-protocols" in usage.stdout


def write_pdf(page: Path, out_path: Path) -> None:
    """Render an HTML file to PDF; it can show only what it holds itself."""
    program = shutil.which("weasyprint")
    if program is None:
        raise ValueError("WeasyPrint is not installed, and PDF output needs it")
    if not _limits_protocols(program):
        raise ValueError("PDF output needs WeasyPrint 68 or newer; update it")
    try:
        done = subprocess.run(
            [program, "--quiet", "--allowed-protocols", "data", str(page), str(out_path)],
            capture_output=True,
            text=True,
            timeout=PDF_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError("WeasyPrint took too long to write the PDF") from exc
    if done.returncode != 0 or not out_path.exists():
        raise ValueError(f"WeasyPrint could not write the PDF: {done.stderr.strip()[-300:]}")


def convert(
    src_path: Path, source_format: str, target_format: str, out_path: Path, *, pdf_css: str = ""
) -> None:
    """Convert ``src_path`` with pandoc; ``target_format`` is a pandoc writer or ``pdf``.

    ``pdf_css`` is Heym's own style for a PDF, never text from the document.
    """
    import pypandoc

    images = WebImages()
    if target_format == "pdf":
        page = out_path.with_name("page.html")
        pypandoc.convert_file(
            str(src_path),
            "html5",
            format=source_format,
            outputfile=str(page),
            extra_args=[_SANDBOX, "--standalone", "--embed-resources"],
        )
        content = _embed_in_html(page.read_text("utf-8"), images)
        if pdf_css:
            content = content.replace("</head>", f"<style>{pdf_css}</style></head>", 1)
        page.write_text(content, "utf-8")
        write_pdf(page, out_path)
        return
    if target_format in _EMBEDDING_TARGETS and source_format in _LINKED_IMAGE_FORMATS:
        document = json.loads(
            pypandoc.convert_file(
                str(src_path), "json", format=source_format, extra_args=[_SANDBOX]
            )
        )
        _embed_in_tree(document, images)
        src_path = src_path.with_name("document.json")
        src_path.write_text(json.dumps(document), "utf-8")
        source_format = "json"
    pypandoc.convert_file(
        str(src_path),
        target_format,
        format=source_format,
        outputfile=str(out_path),
        extra_args=[_SANDBOX],
    )
