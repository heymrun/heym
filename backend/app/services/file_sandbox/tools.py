"""The file tools a model calls, shared by Chat turns and the Agent node.

``FileToolbox.call`` is synchronous: the Agent node runs it on an executor
thread, Chat through ``asyncio.to_thread``. It never raises into the model loop;
failures come back as ``{"error": ...}``.
"""

from __future__ import annotations

import base64
import copy
import logging
import re
import uuid
from collections.abc import Callable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import FileTeamShare, GeneratedFile, TeamMember
from app.services.file_origin import CHAT_CONVERSATION_KEY
from app.services.file_sandbox import docs_writer
from app.services.file_sandbox.executor import SandboxOutcome, build_payload, run_in_sandbox
from app.services.file_sandbox.limits import (
    LIST_FILES_DEFAULT_LIMIT,
    LIST_FILES_MAX_LIMIT,
    MAX_CODE_CHARS,
    MAX_CREATE_CONTENT_CHARS,
    MAX_FILES_PER_CALL,
    MAX_WORKSPACE_BYTES,
)
from app.services.file_sandbox.manifest import (
    DriveFileRef,
    FileAccessError,
    list_accessible_files,
    resolve_files,
    still_accessible,
)
from app.services.file_sandbox.scope import RunFileScope
from app.services.file_sandbox.workspace import CollectedFile, FileWorkspace, WorkspaceQuotaError
from app.services.file_storage import _normalize_storage_filename, previous_version
from app.services.image_input import sniff_image_type

logger = logging.getLogger(__name__)

LIST_FILES_TOOL = "list_files"
INSPECT_FILE_TOOL = "inspect_file"
RUN_PYTHON_TOOL = "run_python"
CLEAR_WORKSPACE_TOOL = "clear_workspace"
CREATE_FILE_TOOL = "create_file"
FILE_TOOL_NAMES = frozenset(
    {LIST_FILES_TOOL, INSPECT_FILE_TOOL, RUN_PYTHON_TOOL, CLEAR_WORKSPACE_TOOL, CREATE_FILE_TOOL}
)
# What a surface gets that reads attached files and saves none (the canvas AI Assistant).
READ_TOOL_NAMES = (INSPECT_FILE_TOOL, RUN_PYTHON_TOOL)
# A larger picture is sent to a model as its smaller copy.
MAX_MODEL_PICTURE_BYTES = 7 * 1024 * 1024
_MODEL_PICTURE_TYPES = frozenset({"image/png", "image/jpeg", "image/webp"})

_PARAMETERS: dict[str, dict[str, Any]] = {
    LIST_FILES_TOOL: {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Part of a file name to filter by."},
            "limit": {"type": "integer", "description": "Files per page (default 50, max 200)."},
            "offset": {"type": "integer", "description": "Files to skip, for the next page."},
        },
        "required": [],
    },
    INSPECT_FILE_TOOL: {
        "type": "object",
        "properties": {
            "file": {"type": "string", "description": "Drive file id or exact file name."},
            "sheet": {"type": "string", "description": "Spreadsheets: one sheet to detail."},
            "pages": {"type": "string", "description": 'PDFs: pages to sample, e.g. "1-3,7".'},
            "full": {
                "type": "boolean",
                "description": "CSV: scan every row for exact counts and null ratios (slower).",
            },
        },
        "required": ["file"],
    },
    RUN_PYTHON_TOOL: {
        "type": "object",
        "properties": {
            "code": {"type": "string", "description": "Python 3 source to run."},
            "files": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Drive file ids or exact names to mount read-only for this call.",
            },
        },
        "required": ["code"],
    },
    CLEAR_WORKSPACE_TOOL: {"type": "object", "properties": {}, "required": []},
    CREATE_FILE_TOOL: {
        "type": "object",
        "properties": {
            "format": {
                "type": "string",
                "enum": list(docs_writer.FORMATS),
                "description": "The file type to make.",
            },
            "filename": {
                "type": "string",
                "description": "File name; the extension follows `format`.",
            },
            "title": {"type": "string", "description": "Optional title at the top."},
            "content": {
                "type": "string",
                "description": (
                    "The document as Markdown: headings, paragraphs, lists, tables, bold, "
                    "italic, links, and ![caption](Drive file name or id) for a picture."
                ),
            },
            "sheets": {
                "type": "array",
                "description": "xlsx and csv: the tables. csv takes one.",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "columns": {"type": "array", "items": {"type": "string"}},
                        "rows": {
                            "type": "array",
                            "items": {},
                            "description": "Each row a list of cells, or an object by column.",
                        },
                    },
                    "required": ["rows"],
                },
            },
            "images": {
                "type": "array",
                "items": {"type": "string"},
                "description": (
                    "pdf, docx, html: Drive image ids or exact names, placed after the content "
                    "in order. With no content, a PDF gets one image per page."
                ),
            },
            "source": {
                "type": "string",
                "description": (
                    "A workspace text file to use as the content, such as the saved_path "
                    "load_url returned (/input/web/...) or a /work file."
                ),
            },
        },
        "required": ["format"],
    },
}


def _python_description(kept: str) -> str:
    """What ``run_python`` does; ``kept`` says what happens to the files a call writes."""
    return (
        "Run Python 3 in an isolated sandbox with no network. pandas, openpyxl, xlrd, "
        "pdfplumber, pypdf, python-docx, Pillow and langdetect are installed; "
        "`heym_ocr.pdf_to_text` reads scanned PDF pages and `heym_ocr.image_to_text` "
        "images. Files in `files` are "
        f"mounted read-only: `import heym_files; heym_files.path('<name or id>')`. {kept} "
        "stdout is capped at 20,000 characters, so print only what you need."
    )


_DESCRIPTIONS = {
    LIST_FILES_TOOL: (
        "List Heym Drive files you can open (your own and those shared with your teams), "
        "newest first. Metadata only: id, name, mime, size, created_at, source."
    ),
    INSPECT_FILE_TOOL: (
        "First step for any file: its type, metadata and structure (PDF pages, text layer and "
        "language, scanned pages read with OCR; spreadsheet sheets, title rows, the real header row, columns and types, "
        "or label/value cells; CSV encoding, delimiter and columns; "
        "DOCX headings and tables; JSON shape; an image's size and its text read with OCR) "
        "with a short sample. Reads only what the summary needs."
    ),
    RUN_PYTHON_TOOL: _python_description(
        "/work keeps files for this session; files written to heym_files.out_dir() are saved to "
        "Heym Drive and returned as links."
    ),
    CLEAR_WORKSPACE_TOOL: (
        "Delete this conversation's file workspace: mounted copies and everything under /work. "
        "Drive files are not touched. Only when the user asks to clean up."
    ),
    CREATE_FILE_TOOL: (
        "Make a file and save it to Heym Drive: pdf, docx (Word), xlsx (Excel), csv, md, html "
        "or txt. Write the content as Markdown; pass `sheets` for spreadsheets and `images` "
        "for pictures (two photos to one PDF: `images` alone). Returns the file and its "
        "download link. No code needed."
    ),
}


def tool_names(*, include_clear: bool, include_create: bool = False) -> list[str]:
    names = [LIST_FILES_TOOL, INSPECT_FILE_TOOL, RUN_PYTHON_TOOL]
    if include_create:
        names.append(CREATE_FILE_TOOL)
    return names + [CLEAR_WORKSPACE_TOOL] if include_clear else names


def tool_schemas(
    *, include_clear: bool, include_create: bool = False, with_question: bool = False
) -> list[dict[str, Any]]:
    """OpenAI function-tool schemas for a Chat turn.

    ``with_question`` is for a turn whose model also looks at pictures.
    """
    schemas = [
        {
            "type": "function",
            "function": {
                "name": name,
                "description": _DESCRIPTIONS[name],
                "parameters": _PARAMETERS[name],
            },
        }
        for name in tool_names(include_clear=include_clear, include_create=include_create)
    ]
    if with_question:
        inspect = next(s["function"] for s in schemas if s["function"]["name"] == INSPECT_FILE_TOOL)
        inspect["parameters"] = copy.deepcopy(inspect["parameters"])
        inspect["parameters"]["properties"]["question"] = {
            "type": "string",
            "description": (
                "Images only, and only when the user's message asks about something the image's "
                "text cannot tell: colours, layout, a chart's shape. Ask what the user asked and "
                "no more: no hex codes or sizes unless they want them. It costs another model "
                "request. Leave it out otherwise: a picture without text is looked at anyway."
            ),
        }
    return schemas


def read_tool_schemas() -> list[dict[str, Any]]:
    """OpenAI function-tool schemas for a surface that only reads attached files."""
    descriptions = {
        **_DESCRIPTIONS,
        RUN_PYTHON_TOOL: _python_description(
            "/work keeps files for this session; no file is saved to Drive."
        ),
    }
    return [
        {
            "type": "function",
            "function": {
                "name": name,
                "description": descriptions[name],
                "parameters": _PARAMETERS[name],
            },
        }
        for name in READ_TOOL_NAMES
    ]


def agent_tool_defs(toolbox: FileToolbox) -> list[dict[str, Any]]:
    """Agent node tool definitions, dispatched by ``_source == "file_sandbox"``."""
    return [
        {
            "name": name,
            "description": _DESCRIPTIONS[name],
            "parameters": _PARAMETERS[name],
            "_source": "file_sandbox",
            "_file_toolbox": toolbox,
        }
        for name in tool_names(include_clear=False)
    ]


def _string_list(raw: object) -> list[str]:
    if isinstance(raw, str):
        return [raw] if raw.strip() else []
    if isinstance(raw, list):
        return [str(item) for item in raw if str(item or "").strip()]
    return []


def create_spec(args: dict[str, Any]) -> dict[str, Any]:
    """Validate ``create_file`` arguments before a sandbox starts; images are added later."""
    fmt = docs_writer.normalize_format(args.get("format"))
    content = args.get("content")
    content = "" if content is None else str(content)
    if len(content) > MAX_CREATE_CONTENT_CHARS:
        raise ValueError(
            f"`content` is limited to {MAX_CREATE_CONTENT_CHARS:,} characters. Save long text "
            "under /work with run_python and pass it as `source`."
        )
    sheets = args.get("sheets")
    docs_writer.normalize_sheets(sheets)
    return {
        "format": fmt,
        "filename": docs_writer.output_name(args.get("filename"), fmt),
        "title": str(args.get("title") or "").strip()[:300],
        "content": content,
        "sheets": sheets,
        "source": str(args.get("source") or "").strip(),
    }


class FileToolbox:
    """The file tools of one workspace, acting as one actor."""

    def __init__(
        self,
        workspace: FileWorkspace,
        actor_id: uuid.UUID,
        *,
        source_label: str,
        workflow_id: uuid.UUID | None = None,
        include_clear: bool = False,
        include_create: bool = False,
        on_mount: Callable[[list[DriveFileRef]], None] | None = None,
        input_files: list[DriveFileRef] | None = None,
        scope: RunFileScope | None = None,
        conversation_id: uuid.UUID | None = None,
        save_outputs: bool = True,
        previews: bool = False,
    ) -> None:
        self.workspace = workspace
        self.actor_id = actor_id
        self.source_label = source_label
        self.workflow_id = workflow_id
        self.include_clear = include_clear
        self.include_create = include_create
        self.on_mount = on_mount
        # Files the agent's input carried; named in its instructions so it opens them first.
        self.input_files = list(input_files or [])
        # A workflow run's toolbox lists and opens only these files; Chat's has no scope.
        self.scope = scope
        # Chat only: a file this conversation makes again under the same name replaces the old one.
        self.conversation_id = conversation_id
        # Off where the tools only read: files a call writes stay in the workspace.
        self.save_outputs = save_outputs
        # On where the caller shows an image to a model: `inspect_file` then returns a `preview`.
        self.previews = previews
        # What this toolbox saved so far: a draft it replaces again was never shown to anybody.
        self._made: set[uuid.UUID] = set()

    def call(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        """Run one tool; errors are returned to the model, never raised."""
        try:
            if name == LIST_FILES_TOOL:
                return self._list(args)
            if name == INSPECT_FILE_TOOL:
                return self._inspect(args)
            if name == RUN_PYTHON_TOOL:
                return self._run(args)
            if name == CREATE_FILE_TOOL and self.include_create:
                return self._create(args)
            if name == CLEAR_WORKSPACE_TOOL and self.include_clear:
                self.workspace.delete()
                return {"cleared": True}
            return {"error": f"Unknown file tool: {name}"}
        except (FileAccessError, WorkspaceQuotaError, TimeoutError, ValueError) as exc:
            return {"error": str(exc)}
        except OSError as exc:
            logger.warning("File sandbox call %s hit a file error: %s", name, exc)
            return {"error": f"The file could not be prepared: {exc.strerror or exc}"}
        except RuntimeError as exc:
            logger.warning("File sandbox call %s failed: %s", name, exc)
            return {"error": str(exc)}

    def restored_files(self) -> list[DriveFileRef]:
        """Files of this conversation that its user took back to their earlier version."""
        if self.conversation_id is None:
            return []
        with self._session() as db:
            rows = db.scalars(
                select(GeneratedFile)
                .where(
                    GeneratedFile.owner_id == self.actor_id,
                    GeneratedFile.metadata_json[CHAT_CONVERSATION_KEY].as_string()
                    == str(self.conversation_id),
                )
                .order_by(GeneratedFile.created_at.desc())
            ).all()
            restored = {row.id for row in rows if (kept := previous_version(row)) and kept.restored}
            return resolve_files(db, self.actor_id, [str(i) for i in restored]) if restored else []

    def _session(self) -> Session:
        from app.db.session import SessionLocal

        return SessionLocal()

    def _list(self, args: dict[str, Any]) -> dict[str, Any]:
        try:
            limit = int(args.get("limit") or LIST_FILES_DEFAULT_LIMIT)
            offset = int(args.get("offset") or 0)
        except (TypeError, ValueError):
            limit, offset = LIST_FILES_DEFAULT_LIMIT, 0
        limit = max(1, min(limit, LIST_FILES_MAX_LIMIT))
        with self._session() as db:
            refs, total = list_accessible_files(
                db,
                self.actor_id,
                query=str(args.get("query") or ""),
                limit=limit,
                offset=offset,
                scope=self.scope,
            )
        return {
            "files": [ref.public() for ref in refs],
            "total": total,
            "limit": limit,
            "offset": max(0, offset),
        }

    def _prepare(self, requested: list[str]) -> tuple[list[dict], list[str]]:
        """Resolve, drop copies the actor lost, copy the rest in. Returns entries, pruned."""
        if len(requested) > MAX_FILES_PER_CALL:
            raise ValueError(f"Mount at most {MAX_FILES_PER_CALL} files in one call.")
        with self._session() as db:
            refs = resolve_files(db, self.actor_id, requested, scope=self.scope)
            keep = still_accessible(db, self.actor_id, self.workspace.input_ids())
        self.workspace.ensure()
        pruned = self.workspace.prune(keep)
        known = self.workspace.input_ids()
        self.workspace.drop_inputs(self.workspace.outdated(refs))
        entries = self.workspace.add_inputs(refs)
        mounted = [ref for ref in refs if ref.id not in known]
        if mounted and self.on_mount is not None:
            self.on_mount(mounted)
        return entries, pruned

    def _store(self, collected: list[CollectedFile]) -> tuple[list[dict], list[str]]:
        """Save a call's outputs; a replaced file's mounted copy is dropped."""
        generated, rejected = store_outputs(
            collected,
            owner_id=self.actor_id,
            workflow_id=self.workflow_id,
            source_label=self.source_label,
            conversation_id=self.conversation_id,
            made=self._made,
        )
        replaced = {uuid.UUID(item["id"]) for item in generated if item.get("replaced")}
        if replaced:
            with self.workspace.lock:
                self.workspace.drop_inputs(replaced)
        return generated, rejected

    def _inspect(self, args: dict[str, Any]) -> dict[str, Any]:
        target = str(args.get("file") or "").strip()
        if not target:
            raise ValueError("Pass `file`: a Drive file id or exact file name.")
        options = {key: args[key] for key in ("sheet", "pages", "full") if args.get(key)}
        if self.previews:
            options["preview"] = True
        with self.workspace.lock:
            entries, pruned = self._prepare([target])
            entry = entries[0]
            outcome = self._inspect_entry(entry, options)
            self.workspace.touch()
        if not outcome.success:
            return {"error": outcome.error or "Inspection failed.", "file": entry}
        summary = outcome.result
        preview = summary.pop("preview", None) if isinstance(summary, dict) else None
        result: dict[str, Any] = {
            "untrusted_file_content": True,
            "file": entry,
            "summary": summary,
        }
        if preview:
            result["preview"] = preview
        if pruned:
            result["removed_inputs"] = pruned
        return result

    def _inspect_entry(self, entry: dict[str, Any], options: dict[str, Any]) -> SandboxOutcome:
        return run_in_sandbox(
            self.workspace,
            build_payload(
                "inspect",
                target={"path": entry["path"], "name": entry["name"], "mime": entry["mime"]},
                options=options,
            ),
        )

    def can_open(self, file_id: str) -> bool:
        """Whether the actor still reaches this Drive file."""
        try:
            with self._session() as db:
                return bool(resolve_files(db, self.actor_id, [file_id], scope=self.scope))
        except FileAccessError:
            return False

    def pictures(self, requested: list[str], *, edge: int | None = None) -> list[str]:
        """Drive images as data URLs for a model request, opened and audited like any file.

        PNG, JPEG and WebP go as they are; another format or a very large picture goes as the
        JPEG copy the sandbox makes, and so does every picture with ``edge``, its longest side in
        pixels. Nothing is decoded here.

        Raises:
            FileAccessError, ValueError: a file the actor cannot open, or one that is no picture.
        """
        found: list[str] = []
        with self.workspace.lock:
            entries, _pruned = self._prepare(requested)
            for entry in entries:
                data = b"" if edge else self.workspace.input_bytes(entry, MAX_MODEL_PICTURE_BYTES)
                kind = sniff_image_type(data)
                if kind in _MODEL_PICTURE_TYPES:
                    found.append(f"data:{kind};base64,{base64.b64encode(data).decode('ascii')}")
                    continue
                outcome = self._inspect_entry(entry, {"preview": "only", "edge": edge})
                preview = (outcome.result or {}).get("preview") if outcome.success else None
                if not preview:
                    raise ValueError(f"{entry['name']} is not a picture that can be opened.")
                found.append(preview)
            self.workspace.touch()
        return found

    def _run(self, args: dict[str, Any]) -> dict[str, Any]:
        code = str(args.get("code") or "")
        if not code.strip():
            raise ValueError("Pass `code`: the Python source to run.")
        if len(code) > MAX_CODE_CHARS:
            raise ValueError(f"Code is limited to {MAX_CODE_CHARS} characters.")
        with self.workspace.lock:
            _entries, pruned = self._prepare(_string_list(args.get("files")))
            outcome = run_in_sandbox(self.workspace, build_payload("python", code=code))
            collected, rejected = (
                self.workspace.collect_outputs() if self.save_outputs else ([], [])
            )
            self.workspace.touch()
            used = self.workspace.usage_bytes()
        generated, store_rejected = self._store(collected)
        result: dict[str, Any] = {
            "untrusted_file_content": True,
            "ok": outcome.success,
            "stdout": outcome.stdout,
            "inputs": [{"name": e["name"], "path": e["path"]} for e in self.workspace.inputs()],
        }
        if outcome.error:
            result["error"] = outcome.error
        if outcome.stdout_dropped_chars:
            result["stdout_truncated"] = (
                f"{outcome.stdout_dropped_chars} more characters were not shown. Print less, "
                "or write the full result to /work or heym_files.out_dir()."
            )
        if generated:
            result["generated_files"] = generated
        if rejected or store_rejected:
            result["rejected_outputs"] = rejected + store_rejected
        if pruned:
            result["removed_inputs"] = pruned
        if used > MAX_WORKSPACE_BYTES:
            result["workspace_warning"] = (
                "The workspace is over 2 GB. Delete scratch files under /work before the next "
                "call, or clear the workspace."
            )
        return result

    def _create(self, args: dict[str, Any]) -> dict[str, Any]:
        spec = create_spec(args)
        with self.workspace.lock:
            entries, pruned = self._prepare(_string_list(args.get("images")))
            spec["images"] = [entry["path"] for entry in entries]
            outcome = run_in_sandbox(self.workspace, build_payload("create", spec=spec))
            collected, rejected = self.workspace.collect_outputs()
            self.workspace.touch()
        generated, store_rejected = self._store(collected)
        if not outcome.success:
            return {"ok": False, "error": outcome.error or "The file could not be made."}
        made = next(
            (item for item in generated if item["name"] == spec["filename"]),
            generated[0] if generated else None,
        )
        if made is None:
            reasons = "; ".join(rejected + store_rejected) or "nothing was written"
            return {"ok": False, "error": f"The file could not be saved to Drive: {reasons}"}
        result: dict[str, Any] = {"ok": True, "file": made}
        details = outcome.result if isinstance(outcome.result, dict) else {}
        for key in ("pages", "sheets", "notes"):
            if details.get(key):
                result[key] = details[key]
        if pruned:
            result["removed_inputs"] = pruned
        return result


def with_markdown(file: dict[str, Any]) -> dict[str, Any]:
    """A saved file with the text that shows it in the answer: a picture, or a link."""
    # A name from outside must not end the link text early.
    name = re.sub(r"([\\\[\]])", r"\\\1", file["name"])
    picture = "!" if str(file["mime"]).startswith("image/") else ""
    return {**file, "markdown": f"{picture}[{name}]({file['download_path']})"}


def store_outputs(
    collected: list[CollectedFile],
    *,
    owner_id: uuid.UUID,
    workflow_id: uuid.UUID | None,
    source_label: str,
    conversation_id: uuid.UUID | None = None,
    replace: bool = True,
    team_id: uuid.UUID | None = None,
    made: set[uuid.UUID] | None = None,
) -> tuple[list[dict], list[str]]:
    """Save collected outputs to the owner's Drive; the share token never leaves here.

    With ``conversation_id`` a file that conversation already saved under the same name gets the
    new content instead of a second file beside it; ``replace=False`` keeps both. With
    ``team_id`` new files start shared with that team, when the owner is on it, in the same commit.
    A replaced file keeps its earlier version, unless ``made`` names it as written in this turn.
    """
    if not collected:
        return [], []
    from app.db.session import SessionLocal
    from app.services.file_storage import replace_file_sync, store_file_sync

    stored: list[dict] = []
    rejected: list[str] = []
    # Two outputs of one call are two files, even when their names match.
    this_call: set[uuid.UUID] = set()
    with SessionLocal() as db:
        shared = team_id is not None and _on_team(db, owner_id, team_id)
        for item in collected:
            row = (
                _earlier_version(db, owner_id, conversation_id, item.name, skip=this_call)
                if conversation_id is not None and replace
                else None
            )
            replaced = row is not None
            try:
                if row is not None:
                    replace_file_sync(
                        db,
                        row,
                        file_bytes=item.data,
                        mime_type=item.mime,
                        context="File analysis",
                        keep_previous=row.id not in (made or ()),
                    )
                else:
                    row, _token = store_file_sync(
                        db,
                        owner_id=owner_id,
                        file_bytes=item.data,
                        filename=item.name,
                        mime_type=item.mime,
                        workflow_id=workflow_id,
                        source_node_label=source_label,
                        context="File analysis",
                        metadata=(
                            {CHAT_CONVERSATION_KEY: str(conversation_id)}
                            if conversation_id is not None
                            else None
                        ),
                    )
            except ValueError as exc:
                rejected.append(f"{item.name}: {exc}")
                continue
            this_call.add(row.id)
            entry: dict[str, Any] = {
                "id": str(row.id),
                "name": row.filename,
                "mime": row.mime_type,
                "size": row.size_bytes,
                "download_path": f"/api/files/{row.id}/download",
            }
            if replaced:
                entry["replaced"] = True
            elif shared:
                db.add(FileTeamShare(file_id=row.id, team_id=team_id))
                entry["shared_with_team"] = True
            stored.append(entry)
        db.commit()
    if made is not None:
        made |= this_call
    return stored, rejected


def _on_team(db: Session, user_id: uuid.UUID, team_id: uuid.UUID) -> bool:
    return (
        db.scalar(
            select(TeamMember.id).where(
                TeamMember.team_id == team_id, TeamMember.user_id == user_id
            )
        )
        is not None
    )


def _earlier_version(
    db: Session,
    owner_id: uuid.UUID,
    conversation_id: uuid.UUID,
    name: str,
    *,
    skip: set[uuid.UUID],
) -> GeneratedFile | None:
    """The newest file this conversation's own file tools saved under ``name``."""
    try:
        stored_name = _normalize_storage_filename(name)
    except ValueError:
        return None
    rows = db.execute(
        select(GeneratedFile)
        .where(
            GeneratedFile.owner_id == owner_id,
            GeneratedFile.filename == stored_name,
            GeneratedFile.metadata_json[CHAT_CONVERSATION_KEY].as_string() == str(conversation_id),
        )
        .order_by(GeneratedFile.created_at.desc())
    ).scalars()
    return next((row for row in rows if row.id not in skip), None)
