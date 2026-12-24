"""Document writers of the file sandbox, importable as ``heym_docs`` inside it.

``create`` is what Chat's ``create_file`` tool runs, and ``run_python`` code can call the same
functions. The module ships in the stdin payload like ``heym_files``: it imports only the
standard library at load time, and openpyxl, python-docx, Pillow and WeasyPrint inside the
writers that need them.

Text is Markdown. ``parse_markdown`` turns it into blocks that every writer renders, so a PDF,
a Word file and an HTML page made from the same text agree.
"""

from __future__ import annotations

import base64
import csv
import html
import io
import json
import os
import re
import sys
import tempfile
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

FORMATS = ("pdf", "docx", "xlsx", "csv", "md", "html", "txt")
FORMAT_ALIASES = {
    "word": "docx",
    "doc": "docx",
    "excel": "xlsx",
    "xls": "xlsx",
    "spreadsheet": "xlsx",
    "markdown": "md",
    "text": "txt",
    "htm": "html",
}
OUT_DIR = Path("/work/out")
MAX_IMAGE_SIDE = 2400
MAX_SHEET_CELLS = 2_000_000
_DEFAULT_NAME = "document"
_KNOWN_EXTENSIONS = (*FORMATS, *FORMAT_ALIASES)
_IMAGE_FORMATS = "png, jpg, gif, webp, bmp or tiff"


@dataclass
class Run:
    """A stretch of inline text with one set of marks."""

    text: str
    bold: bool = False
    italic: bool = False
    code: bool = False
    href: str | None = None


@dataclass
class Block:
    """One block of a Markdown document."""

    kind: str
    text: str = ""
    level: int = 0
    ordered: bool = False
    items: list[tuple[int, str]] = field(default_factory=list)
    rows: list[list[str]] = field(default_factory=list)
    src: str = ""


@dataclass
class Sheet:
    """One table of a spreadsheet."""

    name: str
    columns: list[str]
    rows: list[list[Any]]


@dataclass
class PreparedImage:
    """An image turned upright and sized for a page."""

    data: bytes
    mime: str
    width: int
    height: int

    def data_uri(self) -> str:
        return f"data:{self.mime};base64,{base64.b64encode(self.data).decode('ascii')}"


def readable_roots() -> tuple[str, ...]:
    """Where sources and images may be read from: the sandbox's own mounts and temp dir."""
    return ("/input", "/work", tempfile.gettempdir())


def _within_roots(path: str) -> bool:
    real = os.path.realpath(path)
    for root in readable_roots():
        base = os.path.realpath(root)
        if real == base or real.startswith(base.rstrip(os.sep) + os.sep):
            return True
    return False


# Markdown


_FENCE = re.compile(r"^\s{0,3}(```|~~~)")
_HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
_RULE = re.compile(r"^\s{0,3}([-*_])(?:\s*\1){2,}\s*$")
_IMAGE = re.compile(r'^\s*!\[([^\]]*)\]\(\s*<?([^)\s>]+)>?(?:\s+"[^"]*")?\s*\)\s*$')
_LIST_ITEM = re.compile(r"^(\s*)([-*+]|\d{1,9}[.)])\s+(.*)$")
_TABLE_SEPARATOR = re.compile(r"^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$")
_QUOTE = re.compile(r"^\s{0,3}>\s?(.*)$")
_ESCAPED = re.compile(r"\\([\\`*_{}\[\]()#+\-.!|>~])")
_INLINE = re.compile(
    r"\*\*(?P<b1>.+?)\*\*"
    r"|__(?P<b2>.+?)__"
    r"|(?<![\w*\\])\*(?P<i1>[^*\s](?:[^*]*?[^*\s])?)\*(?![\w*])"
    r"|(?<![\w\\])_(?P<i2>[^_\s](?:[^_]*?[^_\s])?)_(?!\w)"
    r"|`(?P<code>[^`]+)`"
    r'|\[(?P<label>[^\]]+)\]\((?P<href>[^)\s]+)(?:\s+"[^"]*")?\)'
)
_SAFE_LINK_SCHEMES = ("http", "https", "mailto")


def _split_row(line: str) -> list[str]:
    text = line.strip()
    if text.startswith("|"):
        text = text[1:]
    if text.endswith("|") and not text.endswith("\\|"):
        text = text[:-1]
    return [cell.strip().replace("\\|", "|") for cell in re.split(r"(?<!\\)\|", text)]


def _is_table_start(lines: list[str], index: int) -> bool:
    return (
        "|" in lines[index]
        and index + 1 < len(lines)
        and "|" in lines[index + 1]
        and bool(_TABLE_SEPARATOR.match(lines[index + 1]))
    )


def _starts_block(lines: list[str], index: int) -> bool:
    line = lines[index]
    return bool(
        _FENCE.match(line)
        or _HEADING.match(line)
        or _RULE.match(line)
        or _IMAGE.match(line)
        or _LIST_ITEM.match(line)
        or _QUOTE.match(line)
        or _is_table_start(lines, index)
    )


def _list_level(indent: int, base: int) -> int:
    if indent <= base:
        return 0
    return min(3, 1 + (indent - base - 1) // 4)


def parse_markdown(text: str) -> list[Block]:
    """Blocks of a Markdown text. A single newline inside a paragraph stays a line break."""
    lines = str(text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    blocks: list[Block] = []
    index = 0
    total = len(lines)
    while index < total:
        line = lines[index]
        if not line.strip():
            index += 1
            continue
        fence = _FENCE.match(line)
        if fence:
            marker = fence.group(1)
            body: list[str] = []
            index += 1
            while index < total and not lines[index].strip().startswith(marker):
                body.append(lines[index])
                index += 1
            blocks.append(Block("code", text="\n".join(body)))
            index += 1
            continue
        heading = _HEADING.match(line)
        if heading:
            blocks.append(Block("heading", text=heading.group(2), level=len(heading.group(1))))
            index += 1
            continue
        if _RULE.match(line):
            blocks.append(Block("rule"))
            index += 1
            continue
        image = _IMAGE.match(line)
        if image:
            blocks.append(Block("image", text=image.group(1), src=image.group(2)))
            index += 1
            continue
        if _is_table_start(lines, index):
            rows = [_split_row(line)]
            index += 2
            while index < total and lines[index].strip() and "|" in lines[index]:
                rows.append(_split_row(lines[index]))
                index += 1
            width = len(rows[0])
            blocks.append(Block("table", rows=[(row + [""] * width)[:width] for row in rows]))
            continue
        if _QUOTE.match(line):
            quoted: list[str] = []
            while index < total and (match := _QUOTE.match(lines[index])):
                quoted.append(match.group(1).strip())
                index += 1
            blocks.append(Block("quote", text="\n".join(part for part in quoted if part)))
            continue
        item = _LIST_ITEM.match(line)
        if item:
            base = len(item.group(1).expandtabs(4))
            ordered = item.group(2)[0].isdigit()
            items: list[tuple[int, str]] = []
            while index < total:
                match = _LIST_ITEM.match(lines[index])
                if match:
                    level = _list_level(len(match.group(1).expandtabs(4)), base)
                    if items and level == 0 and match.group(2)[0].isdigit() != ordered:
                        break
                    items.append((level, match.group(3).strip()))
                    index += 1
                    continue
                current = lines[index]
                if current.strip() and current[:1] in (" ", "\t") and items:
                    level, previous = items[-1]
                    items[-1] = (level, f"{previous}\n{current.strip()}")
                    index += 1
                    continue
                if not current.strip():
                    ahead = index
                    while ahead < total and not lines[ahead].strip():
                        ahead += 1
                    if ahead < total and _LIST_ITEM.match(lines[ahead]):
                        index = ahead
                        continue
                break
            blocks.append(Block("list", ordered=ordered, items=items))
            continue
        body = [line.strip()]
        index += 1
        while index < total and lines[index].strip() and not _starts_block(lines, index):
            body.append(lines[index].strip())
            index += 1
        blocks.append(Block("paragraph", text="\n".join(body)))
    return blocks


def _unescape(text: str) -> str:
    return _ESCAPED.sub(r"\1", text)


def _safe_href(href: str) -> str | None:
    scheme = urlparse(href).scheme.lower()
    return href if scheme in _SAFE_LINK_SCHEMES else None


def parse_inline(text: str) -> list[Run]:
    """Runs of one line of Markdown: bold, italic, code and links."""
    runs: list[Run] = []
    position = 0
    for match in _INLINE.finditer(text):
        if match.start() > position:
            runs.append(Run(_unescape(text[position : match.start()])))
        groups = match.groupdict()
        if groups["b1"] is not None or groups["b2"] is not None:
            inner = groups["b1"] if groups["b1"] is not None else groups["b2"]
            runs.extend(replace(run, bold=True) for run in parse_inline(inner))
        elif groups["i1"] is not None or groups["i2"] is not None:
            inner = groups["i1"] if groups["i1"] is not None else groups["i2"]
            runs.extend(replace(run, italic=True) for run in parse_inline(inner))
        elif groups["code"] is not None:
            runs.append(Run(groups["code"], code=True))
        else:
            href = _safe_href(groups["href"])
            runs.extend(replace(run, href=href) for run in parse_inline(groups["label"]))
        position = match.end()
    if position < len(text):
        runs.append(Run(_unescape(text[position:])))
    return [run for run in runs if run.text]


def plain(text: str) -> str:
    """Inline Markdown without its marks."""
    return "".join(run.text for run in parse_inline(text))


# Images


def resolve_image(ref: str) -> str | None:
    """Local path of an image: a path under the sandbox's mounts, or an input's name or id."""
    wanted = str(ref or "").strip()
    if not wanted:
        return None
    if wanted.startswith("file://"):
        wanted = unquote(urlparse(wanted).path)
    if os.path.isabs(wanted):
        return wanted if _within_roots(wanted) and os.path.isfile(wanted) else None
    files = sys.modules.get("heym_files")
    if files is None:
        return None
    try:
        return str(files.path(wanted))
    except FileNotFoundError:
        return None


def prepare_image(path: str) -> PreparedImage:
    """Turn an image upright (EXIF), cap its longest side, and encode it as JPEG or PNG."""
    from PIL import Image, ImageOps, UnidentifiedImageError

    try:
        with Image.open(path) as opened:
            source_format = (opened.format or "").upper()
            image = ImageOps.exif_transpose(opened)
            image.load()
    except (UnidentifiedImageError, OSError) as exc:
        raise ValueError(
            f"{os.path.basename(path)} is not an image this tool can place ({_IMAGE_FORMATS})."
        ) from exc
    if max(image.size) > MAX_IMAGE_SIDE:
        image.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
    buffer = io.BytesIO()
    if source_format == "JPEG":
        image.convert("RGB").save(buffer, "JPEG", quality=90, optimize=True)
        mime = "image/jpeg"
    else:
        if image.mode not in ("RGB", "RGBA", "L", "LA"):
            image = image.convert("RGBA")
        image.save(buffer, "PNG", optimize=True)
        mime = "image/png"
    return PreparedImage(buffer.getvalue(), mime, image.width, image.height)


class _Images:
    """Images of one document, prepared once."""

    def __init__(self) -> None:
        self._cache: dict[str, PreparedImage] = {}

    def get(self, path: str) -> PreparedImage:
        if path not in self._cache:
            self._cache[path] = prepare_image(path)
        return self._cache[path]

    def from_ref(self, ref: str) -> PreparedImage | None:
        path = resolve_image(ref)
        return self.get(path) if path else None


# HTML and PDF


PAGE_CSS = """
@page { size: A4; margin: 20mm 18mm; }
body { font-family: "Liberation Sans", "DejaVu Sans", "Noto Sans", Arial, sans-serif;
  font-size: 11pt; line-height: 1.45; color: #1f2328; }
h1, h2, h3, h4, h5, h6 { line-height: 1.25; margin: 14pt 0 6pt; }
h1 { font-size: 20pt; } h2 { font-size: 16pt; } h3 { font-size: 13pt; }
h4, h5, h6 { font-size: 11pt; }
p { margin: 0 0 8pt; }
ul, ol { margin: 0 0 8pt; padding-left: 18pt; }
li > ul, li > ol { margin: 2pt 0 0; }
table { border-collapse: collapse; width: 100%; margin: 8pt 0 10pt; font-size: 10pt; }
th, td { border: 1px solid #c8ccd0; padding: 4pt 6pt; text-align: left; vertical-align: top; }
th { background: #f0f2f4; font-weight: bold; }
pre { background: #f6f8fa; padding: 8pt; white-space: pre-wrap; font-size: 9pt; }
code { font-family: "Liberation Mono", "DejaVu Sans Mono", monospace; }
blockquote { border-left: 3pt solid #d0d7de; margin: 8pt 0; padding: 2pt 10pt; color: #57606a; }
hr { border: 0; border-top: 1px solid #d0d7de; margin: 12pt 0; }
a { color: #0969da; }
img { display: block; max-width: 100%; max-height: 240mm; margin: 8pt auto; }
.page-image { break-after: page; }
.page-image:last-child { break-after: auto; }
.page-image img { max-height: 255mm; margin: 0 auto; }
.missing-image { color: #57606a; font-style: italic; }
"""


def _runs_html(text: str) -> str:
    parts: list[str] = []
    for run in parse_inline(text):
        piece = html.escape(run.text).replace("\n", "<br>")
        if run.code:
            piece = f"<code>{piece}</code>"
        if run.bold:
            piece = f"<strong>{piece}</strong>"
        if run.italic:
            piece = f"<em>{piece}</em>"
        if run.href:
            piece = f'<a href="{html.escape(run.href, quote=True)}">{piece}</a>'
        parts.append(piece)
    return "".join(parts)


def _list_html(block: Block) -> str:
    tag = "ol" if block.ordered else "ul"
    parts: list[str] = []
    depth = 0
    for level, text in block.items:
        target = min(level + 1, depth + 1)
        if target > depth:
            parts.append(f"<{tag}>")
            depth += 1
        else:
            while depth > target:
                parts.append(f"</li></{tag}>")
                depth -= 1
            parts.append("</li>")
        parts.append(f"<li>{_runs_html(text)}")
    while depth:
        parts.append(f"</li></{tag}>")
        depth -= 1
    return "".join(parts)


def _table_html(rows: list[list[str]]) -> str:
    head = "".join(f"<th>{_runs_html(cell)}</th>" for cell in rows[0])
    body = "".join(
        "<tr>" + "".join(f"<td>{_runs_html(cell)}</td>" for cell in row) + "</tr>"
        for row in rows[1:]
    )
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def _image_html(image: PreparedImage | None, alt: str, css_class: str = "") -> str:
    if image is None:
        label = html.escape(alt or "image")
        return f'<p class="missing-image">[{label}]</p>'
    wrapper = f' class="{css_class}"' if css_class else ""
    return (
        f'<div{wrapper}><img src="{image.data_uri()}" alt="{html.escape(alt, quote=True)}"></div>'
    )


def _block_html(block: Block, images: _Images) -> str:
    if block.kind == "heading":
        return f"<h{block.level}>{_runs_html(block.text)}</h{block.level}>"
    if block.kind == "list":
        return _list_html(block)
    if block.kind == "table":
        return _table_html(block.rows)
    if block.kind == "quote":
        return f"<blockquote><p>{_runs_html(block.text)}</p></blockquote>"
    if block.kind == "code":
        return f"<pre><code>{html.escape(block.text)}</code></pre>"
    if block.kind == "rule":
        return "<hr>"
    if block.kind == "image":
        return _image_html(images.from_ref(block.src), block.text)
    return f"<p>{_runs_html(block.text)}</p>"


def render_html(
    blocks: list[Block],
    *,
    title: str = "",
    images: list[str] | None = None,
    cache: _Images | None = None,
) -> str:
    """A whole HTML document; pictures are embedded, so the file stands alone."""
    cache = cache or _Images()
    pictures = list(images or [])
    one_per_page = bool(pictures) and not blocks and not title
    parts: list[str] = []
    if title:
        parts.append(f"<h1>{html.escape(title)}</h1>")
    parts.extend(_block_html(block, cache) for block in blocks)
    for path in pictures:
        parts.append(
            _image_html(
                cache.get(path), os.path.basename(path), "page-image" if one_per_page else ""
            )
        )
    heading = html.escape(title or "Document")
    return (
        '<!DOCTYPE html><html><head><meta charset="utf-8">'
        f"<title>{heading}</title><style>{PAGE_CSS}</style></head>"
        f"<body>{''.join(parts)}</body></html>"
    )


def local_url_allowed(url: str) -> bool:
    """Whether the PDF renderer may load ``url``: data URIs and files under the mounts only."""
    parsed = urlparse(url)
    scheme = parsed.scheme.lower()
    if scheme == "data":
        return True
    if scheme != "file" or parsed.netloc not in ("", "localhost"):
        return False
    return _within_roots(unquote(parsed.path))


def _local_fetcher() -> Any:
    from weasyprint.urls import URLFetcher

    class LocalOnlyFetcher(URLFetcher):
        """Refuses the network and any file outside the sandbox's mounts."""

        def fetch(self, url: str, headers: Any = None) -> Any:
            if not local_url_allowed(url):
                raise ValueError(f"Not loaded: {url}")
            return super().fetch(url, headers)

    return LocalOnlyFetcher(allowed_protocols=("file", "data"), allow_redirects=False)


def write_pdf(
    blocks: list[Block], path: Path, *, title: str = "", images: list[str] | None = None
) -> int:
    """Render to PDF with WeasyPrint and return the page count."""
    from weasyprint import HTML

    document = HTML(
        string=render_html(blocks, title=title, images=images), url_fetcher=_local_fetcher()
    ).render()
    document.write_pdf(str(path))
    return len(document.pages)


# Word


def _docx_runs(paragraph: Any, text: str, *, bold: bool = False) -> None:
    from docx.shared import Pt, RGBColor

    for run in parse_inline(text):
        piece = paragraph.add_run(run.text)
        piece.bold = run.bold or bold or None
        piece.italic = run.italic or None
        if run.code:
            piece.font.name = "Courier New"
            piece.font.size = Pt(9.5)
        if run.href:
            piece.underline = True
            piece.font.color.rgb = RGBColor(0x05, 0x63, 0xC1)


def _docx_rule(document: Any) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    paragraph = document.add_paragraph()
    border = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    for key, value in (("w:val", "single"), ("w:sz", "6"), ("w:space", "1"), ("w:color", "BFBFBF")):
        bottom.set(qn(key), value)
    border.append(bottom)
    paragraph._p.get_or_add_pPr().append(border)


def _docx_picture(document: Any, image: PreparedImage) -> None:
    from docx.shared import Inches

    ratio = image.height / max(image.width, 1)
    width = min(6.0, image.width / 96)
    if width * ratio > 8.5:
        width = 8.5 / ratio
    document.add_picture(io.BytesIO(image.data), width=Inches(width))


def _docx_list(document: Any, block: Block) -> None:
    base = "List Number" if block.ordered else "List Bullet"
    for level, text in block.items:
        style = base if level == 0 else f"{base} {min(level + 1, 3)}"
        _docx_runs(document.add_paragraph(style=style), text)


def _docx_table(document: Any, rows: list[list[str]]) -> None:
    table = document.add_table(rows=len(rows), cols=len(rows[0]))
    table.style = "Table Grid"
    for row_index, row in enumerate(rows):
        for column, value in enumerate(row):
            paragraph = table.cell(row_index, column).paragraphs[0]
            _docx_runs(paragraph, value, bold=row_index == 0)
    document.add_paragraph()


def write_docx(
    blocks: list[Block], path: Path, *, title: str = "", images: list[str] | None = None
) -> None:
    """Write a Word document with python-docx."""
    from docx import Document
    from docx.shared import Pt

    document = Document()
    cache = _Images()
    if title:
        document.add_heading(title, level=0)
    for block in blocks:
        if block.kind == "heading":
            _docx_runs(document.add_heading("", level=min(block.level, 9)), block.text)
        elif block.kind == "list":
            _docx_list(document, block)
        elif block.kind == "table":
            _docx_table(document, block.rows)
        elif block.kind == "quote":
            _docx_runs(document.add_paragraph(style="Quote"), block.text)
        elif block.kind == "code":
            run = document.add_paragraph().add_run(block.text)
            run.font.name = "Courier New"
            run.font.size = Pt(9.5)
        elif block.kind == "rule":
            _docx_rule(document)
        elif block.kind == "image":
            image = cache.from_ref(block.src)
            if image is None:
                document.add_paragraph(f"[{block.text or 'image'}]")
            else:
                _docx_picture(document, image)
        else:
            _docx_runs(document.add_paragraph(), block.text)
    for picture in images or []:
        _docx_picture(document, cache.get(picture))
    document.save(str(path))


# Spreadsheets


_NUMBER = re.compile(r"-?(?:0|[1-9]\d{0,14})(?:\.\d+)?")


def _cell(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, default=str)
    text = str(value)
    if _NUMBER.fullmatch(text.strip()):
        number = float(text)
        return int(number) if number.is_integer() and "." not in text else number
    return text


def normalize_sheets(raw: Any) -> list[Sheet]:
    """``[{name, columns, rows}]``: rows are lists, or objects whose keys become columns."""
    if raw is None:
        return []
    if isinstance(raw, dict):
        raw = [raw]
    if not isinstance(raw, list):
        raise ValueError("`sheets` is a list of {name, columns, rows}.")
    sheets: list[Sheet] = []
    cells = 0
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise ValueError("Each sheet is an object with `name`, `columns` and `rows`.")
        rows_raw = item.get("rows") or []
        if not isinstance(rows_raw, list):
            raise ValueError("A sheet's `rows` is a list.")
        columns = [str(column) for column in (item.get("columns") or [])]
        if not columns and rows_raw and all(isinstance(row, dict) for row in rows_raw):
            for row in rows_raw:
                columns.extend(str(key) for key in row if str(key) not in columns)
        rows: list[list[Any]] = []
        for row in rows_raw:
            if isinstance(row, dict):
                rows.append([row.get(column) for column in columns])
            elif isinstance(row, list):
                rows.append(list(row))
            else:
                rows.append([row])
            cells += len(rows[-1])
        if cells > MAX_SHEET_CELLS:
            raise ValueError(f"Spreadsheets are limited to {MAX_SHEET_CELLS:,} cells.")
        name = str(item.get("name") or "").strip() or f"Sheet {index + 1}"
        sheets.append(Sheet(name=name, columns=columns, rows=rows))
    return sheets


def tables_from_blocks(blocks: list[Block]) -> list[Sheet]:
    """Markdown tables as sheets, for a spreadsheet asked for without ``sheets``."""
    tables = [block for block in blocks if block.kind == "table"]
    return [
        Sheet(
            name=f"Table {index + 1}" if len(tables) > 1 else "Sheet 1",
            columns=[plain(cell) for cell in block.rows[0]],
            rows=[[plain(cell) for cell in row] for row in block.rows[1:]],
        )
        for index, block in enumerate(tables)
    ]


def _sheet_title(name: str, used: set[str]) -> str:
    base = re.sub(r"[\[\]:*?/\\]", " ", name).strip("' ")[:31] or "Sheet"
    title = base
    counter = 2
    while title.lower() in used:
        suffix = f" ({counter})"
        title = base[: 31 - len(suffix)] + suffix
        counter += 1
    used.add(title.lower())
    return title


def write_xlsx(sheets: list[Sheet], path: Path) -> None:
    """Write an Excel workbook: bold header row, frozen first row, fitted columns."""
    from openpyxl import Workbook
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    def clean(value: Any) -> Any:
        value = _cell(value)
        return ILLEGAL_CHARACTERS_RE.sub("", value) if isinstance(value, str) else value

    workbook = Workbook()
    workbook.remove(workbook.active)
    used: set[str] = set()
    for sheet in sheets:
        worksheet = workbook.create_sheet(_sheet_title(sheet.name, used))
        if sheet.columns:
            worksheet.append([clean(column) for column in sheet.columns])
            for cell in worksheet[1]:
                cell.font = Font(bold=True)
                cell.fill = PatternFill("solid", fgColor="F0F2F4")
            worksheet.freeze_panes = "A2"
        for row in sheet.rows:
            worksheet.append([clean(value) for value in row])
        widths: dict[int, int] = {}
        for row in worksheet.iter_rows(max_row=min(worksheet.max_row, 1000)):
            for cell in row:
                if cell.value is not None:
                    length = max(len(line) for line in str(cell.value).split("\n"))
                    widths[cell.column] = max(widths.get(cell.column, 0), length)
        for column, width in widths.items():
            worksheet.column_dimensions[get_column_letter(column)].width = max(
                8, min(60, width + 2)
            )
    workbook.save(str(path))


def write_csv(sheet: Sheet, path: Path) -> None:
    """Write one table as CSV, with a BOM so Excel reads non-ASCII text."""
    with open(path, "w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        if sheet.columns:
            writer.writerow(sheet.columns)
        for row in sheet.rows:
            writer.writerow(["" if value is None else _cell(value) for value in row])


# Text


def render_text(blocks: list[Block], *, title: str = "") -> str:
    """Plain text: the words of the document without Markdown marks."""
    parts: list[str] = [title] if title else []
    for block in blocks:
        if block.kind == "list":
            lines = []
            for number, (level, text) in enumerate(block.items, start=1):
                marker = f"{number}." if block.ordered else "-"
                lines.append(f"{'  ' * level}{marker} {plain(text)}")
            parts.append("\n".join(lines))
        elif block.kind == "table":
            parts.append("\n".join("\t".join(plain(cell) for cell in row) for row in block.rows))
        elif block.kind == "code":
            parts.append(block.text)
        elif block.kind == "rule":
            parts.append("-" * 40)
        elif block.kind == "image":
            parts.append(f"[{block.text or 'image'}]")
        elif block.kind == "quote":
            parts.append("\n".join(f"    {line}" for line in plain(block.text).split("\n")))
        else:
            parts.append(plain(block.text))
    return "\n\n".join(parts) + "\n"


def _markdown(content: str, title: str) -> str:
    if title and not content.lstrip().startswith("#"):
        return f"# {title}\n\n{content}".rstrip() + "\n"
    return content.rstrip() + "\n"


# Entry point


def normalize_format(value: Any) -> str:
    """The output format named by ``value``, aliases included; raises on anything else."""
    fmt = str(value or "").strip().lower().lstrip(".")
    fmt = FORMAT_ALIASES.get(fmt, fmt)
    if fmt not in FORMATS:
        raise ValueError(f"`format` is one of: {', '.join(FORMATS)}.")
    return fmt


def output_name(filename: Any, fmt: str) -> str:
    """A plain file name ending in the format's extension."""
    raw = str(filename or "").replace("\\", "/").split("/")[-1].strip()
    stem = raw
    lowered = raw.lower()
    for extension in _KNOWN_EXTENSIONS:
        if lowered.endswith(f".{extension}"):
            stem = raw[: -len(extension) - 1]
            break
    stem = re.sub(r'[\x00-\x1f<>:"|?*]+', " ", stem).strip(" .")[:120].strip(" .")
    return f"{stem or _DEFAULT_NAME}.{fmt}"


def _read_source(source: str) -> str:
    path = str(source or "").strip()
    if not path:
        return ""
    if not os.path.isabs(path) or not _within_roots(path):
        raise ValueError("`source` is a path under /input or /work, such as /input/web/page.md.")
    if not os.path.isfile(path):
        raise ValueError(f"{path} does not exist in this conversation's workspace.")
    with open(path, encoding="utf-8", errors="replace") as handle:
        return handle.read()


def create(spec: dict[str, Any], out_dir: Path | None = None) -> dict[str, Any]:
    """Write one file from ``spec`` into ``out_dir`` (``/work/out``) and describe it."""
    fmt = normalize_format(spec.get("format"))
    name = output_name(spec.get("filename"), fmt)
    title = str(spec.get("title") or "").strip()
    content = str(spec.get("content") or "")
    source = _read_source(str(spec.get("source") or ""))
    if source:
        content = f"{content.rstrip()}\n\n{source}" if content.strip() else source
    images = [str(path) for path in spec.get("images") or []]
    target_dir = out_dir or OUT_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / name
    result: dict[str, Any] = {"name": name, "format": fmt}
    notes: list[str] = []

    if fmt in ("xlsx", "csv"):
        sheets = normalize_sheets(spec.get("sheets")) or tables_from_blocks(parse_markdown(content))
        if not sheets:
            raise ValueError("Pass `sheets`, or Markdown tables in `content`, for a spreadsheet.")
        if fmt == "csv":
            if len(sheets) > 1:
                raise ValueError("A CSV file holds one table. Pass one sheet, or use xlsx.")
            write_csv(sheets[0], target)
        else:
            write_xlsx(sheets, target)
        result["sheets"] = [{"name": sheet.name, "rows": len(sheet.rows)} for sheet in sheets]
        if images:
            notes.append("Images are placed only in pdf, docx and html files.")
    else:
        if not content.strip() and not images and not title:
            raise ValueError("Pass `content`, `source` or `images`: the file would be empty.")
        blocks = parse_markdown(content)
        if fmt == "pdf":
            result["pages"] = write_pdf(blocks, target, title=title, images=images)
        elif fmt == "docx":
            write_docx(blocks, target, title=title, images=images)
        elif fmt == "html":
            target.write_text(render_html(blocks, title=title, images=images), encoding="utf-8")
        elif fmt == "md":
            target.write_text(_markdown(content, title), encoding="utf-8")
        else:
            target.write_text(render_text(blocks, title=title), encoding="utf-8")
        if images and fmt in ("md", "txt"):
            notes.append("Images are placed only in pdf, docx and html files.")
    result["bytes"] = target.stat().st_size
    if notes:
        result["notes"] = notes
    return result
