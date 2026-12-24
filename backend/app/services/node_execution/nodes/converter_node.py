from __future__ import annotations

import csv
import io
import json
import re
import uuid
from xml.parsers.expat import ExpatError

import xmltodict

from app.services.csv_utils import dedupe_headers
from app.services.node_execution.base import NodeExecutionContext

_DELIMITER_ESCAPES = {"\\t": "\t", "\\n": "\n", "\\r": "\r"}

OCR_CONVERSIONS = ("imageToText", "pdfToText")
AUDIO_CONVERSION = "audioToText"
SPEECH_CONVERSION = "textToAudio"
# Conversions that read a stored Drive file instead of an expression value.
FILE_CONVERSIONS = ("imageToText", "pdfToText", AUDIO_CONVERSION, "fileConvert")

_UUID_RE = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)
_FILE_ID_KEYS = ("id", "file_id", "fileId", "fileID")
_FILE_WRAPPER_KEYS = ("file", "result", "data")
_PDF_MAGIC = b"%PDF"
_AUTO_LANGUAGE = "auto"


def _language_choice(node_data: dict, select_key: str, custom_key: str) -> object:
    """Resolve a language select, honoring the custom-codes escape hatch."""
    selected = node_data.get(select_key, _AUTO_LANGUAGE)
    if isinstance(selected, str) and selected.strip().lower() == "custom":
        custom = node_data.get(custom_key, "")
        return custom if isinstance(custom, str) and custom.strip() else _AUTO_LANGUAGE
    return selected


def _resolve_delimiter(raw: object) -> str:
    """Resolve the configured delimiter, honoring escapes like ``\\t`` for tab."""
    text = str(raw) if raw not in (None, "") else ","
    text = _DELIMITER_ESCAPES.get(text, text)
    return text[:1] or ","


def _coerce_rows(value: object) -> list:
    """Normalize an arbitrary value into a list of rows for CSV building."""
    if isinstance(value, str):
        # A leading UTF-8 BOM, as csvToJson strips it, is not part of the JSON.
        stripped = value.lstrip("\ufeff").strip()
        if not stripped:
            return []
        try:
            value = json.loads(stripped)
        except ValueError as exc:
            # Text that is not JSON (NDJSON, a trailing comma) has rows the CSV would lose.
            raise ValueError(f"Converter node: invalid JSON input: {exc}") from exc
    if isinstance(value, dict):
        return [value]
    if isinstance(value, list):
        return list(value)
    if value is None:
        return []
    # A JSON scalar ("text", 123, true) has no rows: an empty CSV would hide that.
    raise ValueError("Converter node: JSON to CSV requires an array of rows or an object")


def _normalize_columns(columns_raw: object) -> list[str] | None:
    """Accept an explicit column order as a list or a comma-separated string."""
    if isinstance(columns_raw, str):
        columns = [c.strip() for c in columns_raw.split(",") if c.strip()]
        return columns or None
    if isinstance(columns_raw, list):
        columns = [str(c) for c in columns_raw]
        return columns or None
    return None


def _csv_to_json(text: object, delimiter: str, has_header: bool, trim_values: bool) -> list:
    """Parse CSV text into a list of row dicts (with header) or row lists."""
    if not isinstance(text, str):
        text = str(text)
    # Strip a leading UTF-8 BOM so Excel exports don't produce a "\ufeffname" key.
    text = text.lstrip("\ufeff")
    if text.strip() == "":
        return []
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    # A blank line is no row (csv.DictReader skips it too); padding it would add an empty
    # record, and a blank first line would become the header.
    rows = [row for row in reader if row]
    if trim_values:
        rows = [[cell.strip() for cell in row] for row in rows]
    if not rows:
        return []
    if not has_header:
        return rows
    header = dedupe_headers(rows[0])
    return [
        {header[i]: (row[i] if i < len(row) else "") for i in range(len(header))}
        for row in rows[1:]
    ]


def _infer_fieldnames(rows: list) -> list[str]:
    """Collect unique field names from dict rows in order of first appearance."""
    seen: set[object] = set()
    fieldnames: list[str] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        for key in row:
            if key not in seen:
                seen.add(key)
                fieldnames.append(key)
    return fieldnames


def _csv_cell(value: object) -> object:
    """A JSON value as CSV cell text: true/false, and objects and lists as JSON."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return value


def _json_to_csv(
    value: object, delimiter: str, include_header: bool, columns: list[str] | None
) -> str:
    """Build CSV text from a list of dicts (or lists), escaping per RFC 4180."""
    rows = _coerce_rows(value)
    if not rows:
        return ""

    buffer = io.StringIO()
    if not isinstance(rows[0], dict):
        writer = csv.writer(buffer, delimiter=delimiter, lineterminator="\n")
        for row in rows:
            writer.writerow([_csv_cell(cell) for cell in (row if isinstance(row, list) else [row])])
        return buffer.getvalue().rstrip("\n")

    fieldnames = columns if columns is not None else _infer_fieldnames(rows)
    writer = csv.DictWriter(
        buffer,
        fieldnames=fieldnames,
        delimiter=delimiter,
        extrasaction="ignore",
        lineterminator="\n",
    )
    if include_header:
        writer.writeheader()
    for row in rows:
        source = row if isinstance(row, dict) else {}
        writer.writerow({name: _csv_cell(source.get(name, "")) for name in fieldnames})
    return buffer.getvalue().rstrip("\n")


def _xml_to_json(value: object) -> dict[str, object]:
    """Parse XML text into a JSON-compatible object without expanding entities."""
    if isinstance(value, (str, bytes)):
        text = value
    else:
        text = str(value)
    if not text.strip():
        raise ValueError("Converter node: XML input cannot be empty")

    try:
        parsed = xmltodict.parse(text, disable_entities=True)
    except (ExpatError, TypeError, UnicodeDecodeError, ValueError) as exc:
        raise ValueError(f"Converter node: invalid XML input: {exc}") from exc

    if not isinstance(parsed, dict):
        raise ValueError("Converter node: XML input must contain a root element")
    return parsed


def _json_to_xml(value: object) -> str:
    """Serialize a JSON object with one top-level key as a complete XML document."""
    if isinstance(value, (str, bytes, bytearray)):
        try:
            value = json.loads(value)
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ValueError(f"Converter node: invalid JSON input: {exc}") from exc

    if not isinstance(value, dict) or len(value) != 1:
        raise ValueError(
            "Converter node: JSON to XML requires an object with exactly one root element"
        )

    try:
        return xmltodict.unparse(value, full_document=True)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Converter node: invalid JSON input for XML conversion: {exc}") from exc


def _parse_uuid(text: str) -> uuid.UUID | None:
    """Parse a UUID directly or from an embedded pattern (e.g. download URL)."""
    stripped = text.strip()
    if not stripped:
        return None
    try:
        return uuid.UUID(stripped)
    except ValueError:
        pass
    match = _UUID_RE.search(stripped)
    if match:
        try:
            return uuid.UUID(match.group(0))
        except ValueError:
            return None
    return None


def _extract_file_id(value: object, depth: int = 0) -> uuid.UUID | None:
    """Pull a Heym Drive file id out of an id string, URL, or file object.

    Upstream nodes hand the file over in several shapes: ``$Upload.file.id`` is a
    bare UUID, ``$Upload.file`` is a dict, and ``fileUploadTrigger`` output nests
    that dict under ``file``. All three resolve to the same id here.
    """
    if depth > 3 or value is None:
        return None

    if isinstance(value, uuid.UUID):
        return value

    if isinstance(value, str):
        return _parse_uuid(value)

    if isinstance(value, dict):
        for key in (*_FILE_ID_KEYS, *_FILE_WRAPPER_KEYS):
            if key in value:
                found = _extract_file_id(value[key], depth + 1)
                if found is not None:
                    return found
        return None

    if isinstance(value, list) and value:
        return _extract_file_id(value[0], depth + 1)

    return None


def _resolve_source_file_id(ctx: NodeExecutionContext, source_value: object) -> uuid.UUID:
    """Resolve the Drive file a file-based conversion reads from."""
    self = ctx.executor
    node_data = ctx.node_data

    file_template = node_data.get("converterFileId", "")
    if isinstance(file_template, str) and file_template.strip():
        file_reference = self.resolve_expression(
            file_template.strip(), ctx.inputs, ctx.node_id, preserve_type=True
        )
        file_id = _extract_file_id(file_reference)
    else:
        # New Converter nodes default `source` to "$input.text", which stays hidden in
        # file modes. Try that resolved source first (for upstream text carrying a Drive
        # link), then fall back to the first upstream input when `File` is empty.
        file_id = _extract_file_id(source_value)
        if file_id is None:
            file_id = _extract_file_id(self._first_visible_input(ctx.inputs))

    if file_id is None:
        raise ValueError(
            "Converter node: a Heym file is required. Point File at a Drive file id, "
            "for example $Upload.file.id."
        )
    return file_id


def _owner_id(ctx: NodeExecutionContext) -> object:
    owner_id = getattr(ctx.executor, "trace_user_id", None)
    if not owner_id:
        raise ValueError("Converter node: no owner context available for file access")
    return owner_id


def _convert_stored_file(ctx: NodeExecutionContext, source_value: object) -> dict:
    """Convert a stored Drive file into another format and store the result."""
    from app.db.session import SessionLocal
    from app.services import file_conversion_service
    from app.services.file_storage import (
        build_download_url,
        load_readable_file_sync,
        store_file_sync,
    )

    self = ctx.executor
    node_data = ctx.node_data

    owner_id = _owner_id(ctx)
    file_id = _resolve_source_file_id(ctx, source_value)

    target_format = node_data.get("converterTargetFormat", "")
    if isinstance(target_format, str) and "$" in target_format:
        target_format = self.evaluate_message_template(target_format, ctx.inputs, ctx.node_id)
    target_format = str(target_format or "").strip().lower()
    if not target_format:
        raise ValueError("Converter node: a target format is required for fileConvert")

    with SessionLocal() as db:
        row, src_bytes = load_readable_file_sync(
            db, file_id=file_id, owner_id=owner_id, context="Converter node"
        )
        source_meta = {
            "id": str(row.id),
            "filename": row.filename,
            "mime_type": row.mime_type,
            "size_bytes": row.size_bytes,
        }

        converted = file_conversion_service.convert_file(
            src_bytes=src_bytes,
            src_mime=row.mime_type or "",
            src_filename=row.filename or "",
            target_format=target_format,
        )

        new_row, token = store_file_sync(
            db,
            owner_id=owner_id,
            file_bytes=converted.content,
            filename=converted.filename,
            mime_type=converted.mime_type,
            workflow_id=getattr(self, "workflow_id", None),
            source_node_id=ctx.node_id,
            source_node_label=node_data.get("label"),
            context="Converter node",
        )
        new_id = str(new_row.id)
        db.commit()

    download_url = build_download_url(self._base_url, token)
    result = {
        "id": new_id,
        "filename": converted.filename,
        "mime_type": converted.mime_type,
        "size_bytes": len(converted.content),
        "download_url": download_url,
    }
    return {
        "result": result,
        "conversion": "fileConvert",
        "status": "success",
        "target_format": target_format,
        "source_file": source_meta,
        **result,
    }


def _ocr_to_text(ctx: NodeExecutionContext, conversion: str, source_value: object) -> dict:
    """Run Tesseract over a Drive file and return the converter output payload."""
    from app.db.session import SessionLocal
    from app.services import ocr_service
    from app.services.file_storage import load_readable_file_sync

    self = ctx.executor
    node_id = ctx.node_id
    inputs = ctx.inputs
    node_data = ctx.node_data

    owner_id = _owner_id(ctx)
    file_id = _resolve_source_file_id(ctx, source_value)

    language = ocr_service.parse_language_spec(
        _language_choice(node_data, "ocrLanguage", "ocrLanguageCustom")
    )
    encoding = ocr_service.normalize_encoding(node_data.get("ocrEncoding"))
    psm = ocr_service.normalize_psm(node_data.get("ocrPsm"))
    normalize_unicode = node_data.get("ocrNormalizeUnicode", True) is not False

    page_range = node_data.get("ocrPageRange", "")
    if isinstance(page_range, str) and "$" in page_range:
        page_range = self.evaluate_message_template(page_range, inputs, node_id)

    with SessionLocal() as db:
        row, file_bytes = load_readable_file_sync(
            db, file_id=file_id, owner_id=owner_id, context="Converter node"
        )
        file_meta = {
            "id": str(row.id),
            "filename": row.filename,
            "mime_type": row.mime_type,
            "size_bytes": row.size_bytes,
        }

    is_pdf = file_bytes[:4] == _PDF_MAGIC
    if conversion == "pdfToText":
        if not is_pdf:
            raise ValueError(
                f"Converter node: '{file_meta['filename']}' is not a PDF. "
                "Use the imageToText conversion for images."
            )
        result = ocr_service.pdf_to_text(
            file_bytes,
            language=language,
            encoding=encoding,
            psm=psm,
            dpi=ocr_service.normalize_dpi(node_data.get("ocrDpi")),
            page_range=page_range,
            normalize_unicode=normalize_unicode,
        )
    else:
        if is_pdf:
            raise ValueError(
                f"Converter node: '{file_meta['filename']}' is a PDF. "
                "Use the pdfToText conversion instead."
            )
        result = ocr_service.image_to_text(
            file_bytes,
            filename=file_meta["filename"],
            language=language,
            encoding=encoding,
            psm=psm,
            normalize_unicode=normalize_unicode,
        )

    return {
        "result": result.text,
        "conversion": conversion,
        "language": result.language,
        "encoding": result.encoding,
        "page_count": result.page_count,
        "pages": [{"page": page.page, "text": page.text} for page in result.pages],
        "file": file_meta,
    }


def _audio_to_text(ctx: NodeExecutionContext, source_value: object) -> dict:
    """Transcribe the speech in a Drive audio file and return the converter output payload."""
    from app.db.session import SessionLocal
    from app.services import speech_to_text_service
    from app.services.file_storage import load_readable_file_sync

    owner_id = _owner_id(ctx)
    file_id = _resolve_source_file_id(ctx, source_value)
    language = speech_to_text_service.parse_language(
        _language_choice(ctx.node_data, "sttLanguage", "sttLanguageCustom")
    )

    with SessionLocal() as db:
        row, file_bytes = load_readable_file_sync(
            db, file_id=file_id, owner_id=owner_id, context="Converter node"
        )
        file_meta = {
            "id": str(row.id),
            "filename": row.filename,
            "mime_type": row.mime_type,
            "size_bytes": row.size_bytes,
        }

    result = speech_to_text_service.audio_to_text(
        file_bytes, filename=file_meta["filename"] or "audio", language=language
    )
    return {
        "result": result.text,
        "conversion": AUDIO_CONVERSION,
        "language": result.language,
        "duration_seconds": result.duration_seconds,
        "segments": [
            {"start": segment.start, "end": segment.end, "text": segment.text}
            for segment in result.segments
        ],
        "file": file_meta,
    }


def _speech_text(ctx: NodeExecutionContext) -> str:
    """Resolve the text to speak; ``source`` may mix words and expressions."""
    template = ctx.node_data.get("source", "")
    if isinstance(template, str) and template.strip():
        return str(
            ctx.executor.evaluate_message_template(
                template, ctx.inputs, ctx.node_id, preserve_type=True
            )
        )
    value = ctx.executor._first_visible_input(ctx.inputs)
    if isinstance(value, dict):
        value = value.get("text", value.get("result", ""))
    if not isinstance(value, (str, int, float)):
        raise ValueError("Converter node: Text to Audio needs a text. Point Source at one.")
    return str(value)


def _text_to_audio(ctx: NodeExecutionContext) -> dict:
    """Speak a text and store the audio as a new Drive file."""
    from app.db.session import SessionLocal
    from app.services import text_to_speech_service
    from app.services.file_storage import build_download_url, store_file_sync

    self = ctx.executor
    node_data = ctx.node_data
    owner_id = _owner_id(ctx)

    speech = text_to_speech_service.text_to_audio(
        _speech_text(ctx),
        language=text_to_speech_service.parse_language(node_data.get("ttsLanguage")),
        voice=text_to_speech_service.parse_voice(node_data.get("ttsVoice")),
        audio_format=text_to_speech_service.parse_format(node_data.get("ttsFormat")),
    )

    filename = f"{node_data.get('label') or 'speech'}.{speech.audio_format}"
    with SessionLocal() as db:
        row, token = store_file_sync(
            db,
            owner_id=owner_id,
            file_bytes=speech.content,
            filename=filename,
            mime_type=speech.mime_type,
            workflow_id=getattr(self, "workflow_id", None),
            source_node_id=ctx.node_id,
            source_node_label=node_data.get("label"),
            context="Converter node",
        )
        file_id = str(row.id)
        db.commit()

    result = {
        "id": file_id,
        "filename": filename,
        "mime_type": speech.mime_type,
        "size_bytes": len(speech.content),
        "download_url": build_download_url(self._base_url, token),
    }
    return {
        "result": result,
        "conversion": SPEECH_CONVERSION,
        "status": "success",
        "language": speech.language,
        "voice": speech.voice,
        "duration_seconds": speech.duration_seconds,
        **result,
    }


def execute(ctx: NodeExecutionContext) -> object:
    """Execute the converter node.

    A technology-neutral data converter. Text conversions are ``csvToJson``
    (CSV text -> list of row objects), ``jsonToCsv`` (a list of objects/rows ->
    CSV text), ``xmlToJson`` (XML text -> object), and ``jsonToXml`` (an object
    -> XML text). File conversions read a stored Drive file: ``imageToText`` and
    ``pdfToText`` run Tesseract OCR, ``audioToText`` transcribes speech with
    Whisper, and ``fileConvert`` writes the file back out in another format.
    ``textToAudio`` speaks a text into a new Drive file. The ``conversion`` field
    leaves room for more formats later without changing the node's contract.
    """
    self = ctx.executor
    node_id = ctx.node_id
    inputs = ctx.inputs
    node_data = ctx.node_data

    conversion = node_data.get("conversion", "csvToJson")
    if conversion == SPEECH_CONVERSION:
        return _text_to_audio(ctx)

    delimiter = _resolve_delimiter(node_data.get("delimiter"))
    source_template = node_data.get("source", "")

    if isinstance(source_template, str) and source_template.strip():
        source_value = self.resolve_expression(
            source_template.strip(), inputs, node_id, preserve_type=True
        )
    else:
        source_value = self._first_visible_input(inputs)

    if conversion in OCR_CONVERSIONS:
        return _ocr_to_text(ctx, conversion, source_value)

    if conversion == AUDIO_CONVERSION:
        return _audio_to_text(ctx, source_value)

    if conversion == "fileConvert":
        return _convert_stored_file(ctx, source_value)

    if conversion == "jsonToCsv":
        include_header = node_data.get("includeHeader", True)
        columns = _normalize_columns(node_data.get("converterColumns"))
        result: object = _json_to_csv(source_value, delimiter, include_header, columns)
    elif conversion == "xmlToJson":
        result = _xml_to_json(source_value)
    elif conversion == "jsonToXml":
        result = _json_to_xml(source_value)
    else:
        has_header = node_data.get("hasHeader", True)
        trim_values = node_data.get("trimValues", True)
        result = _csv_to_json(source_value, delimiter, has_header, trim_values)

    return {"result": result, "conversion": conversion}
