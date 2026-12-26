"""The file, picture and web tools of one chat turn, on the conversation's workspace.

Offered on every persisted chat turn (the Chat tab, Heym Work's Chat, MCP
``heym_chat``, A2A). The canvas AI Assistant gets the reading ones only, for the
files attached to it (``AssistantFileTools``). Each Drive file mounted for the
first time in the conversation, and each web page read, is audited here, in the
API layer.
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from collections.abc import Mapping, Sequence
from typing import Any
from urllib.parse import urlparse

from app.api.chat_pictures import (
    ANSWERED_IN_WORDS,
    GENERATE_IMAGE_SCHEMA,
    GENERATE_IMAGE_TOOL,
    ChatPictures,
)
from app.db.models import User
from app.db.session import async_session_maker
from app.services.audit_log import OUTCOME_DENIED, OUTCOME_FAILURE, OUTCOME_SUCCESS, audit
from app.services.chat_build_mode import BuildToolOutcome
from app.services.chat_progress import ToolProgress
from app.services.file_sandbox.docs_writer import normalize_format, output_name
from app.services.file_sandbox.instructions import (
    assistant_file_instructions,
    chat_file_instructions,
)
from app.services.file_sandbox.manifest import DriveFileRef, FileAccessError
from app.services.file_sandbox.scope import RunFileScope, as_uuid
from app.services.file_sandbox.tools import (
    CLEAR_WORKSPACE_TOOL,
    CREATE_FILE_TOOL,
    FILE_TOOL_NAMES,
    INSPECT_FILE_TOOL,
    LIST_FILES_TOOL,
    READ_TOOL_NAMES,
    RUN_PYTHON_TOOL,
    FileToolbox,
    read_tool_schemas,
    tool_schemas,
)
from app.services.file_sandbox.workspace import FileWorkspace, WorkspaceQuotaError
from app.services.web_page_loader import (
    LOAD_URL_SCHEMA,
    LOAD_URL_TOOL,
    MAX_MODEL_CHARS,
    MAX_SAVED_CHARS,
    WebPage,
    WebPageBlockedError,
    WebPageError,
    audit_target,
    guard_page_url,
    load_page,
    normalize_page_url,
    page_document,
    page_stem,
)

logger = logging.getLogger(__name__)

_MAX_DISPLAY_CODE_CHARS = 4000
MAX_MCP_PICTURES = 4
MCP_PICTURE_EDGE = 1024
PYTHON_OFF_MESSAGE = (
    "run_python is off in a chat that uses a skill. Run the skill workflow; the skill "
    "makes the files."
)
CREATE_OFF_MESSAGE = (
    "create_file is off in a chat that uses a skill. Run the skill workflow; the skill "
    "makes the files."
)
IMAGE_OFF_MESSAGE = (
    "generate_image is off in a chat that uses a skill. Run the skill workflow; the skill "
    "makes the files."
)
_SKILL_CHAT_OFF = {
    RUN_PYTHON_TOOL: PYTHON_OFF_MESSAGE,
    CREATE_FILE_TOOL: CREATE_OFF_MESSAGE,
    GENERATE_IMAGE_TOOL: IMAGE_OFF_MESSAGE,
}


class ChatFileTools:
    """The file tools (``list_files``, ``inspect_file``, ``run_python``, ``create_file``,
    ``clear_workspace``), ``generate_image`` and ``load_url`` for a turn."""

    def __init__(
        self,
        *,
        user: User,
        conversation_id: uuid.UUID,
        allow_python: bool = True,
        team_id: uuid.UUID | None = None,
    ) -> None:
        self.user = user
        self.conversation_id = conversation_id
        # Off in a chat that uses a skill, so the model cannot write the files itself.
        self.allow_python = allow_python
        self.workspace = FileWorkspace.for_chat(user.id, conversation_id)
        self.toolbox = FileToolbox(
            self.workspace,
            user.id,
            source_label="Chat",
            include_clear=True,
            include_create=True,
            on_mount=self._audit_mounts,
            conversation_id=conversation_id,
            previews=True,
        )
        self.pictures = ChatPictures(
            user=user, conversation_id=conversation_id, toolbox=self.toolbox, team_id=team_id
        )

    @staticmethod
    def instructions() -> str:
        """The static rules block; identical on every turn so it caches."""
        return "\n\n" + chat_file_instructions()

    def workspace_block(self) -> str:
        """What this conversation's workspace holds, for the dynamic end of the prompt."""
        if not self.workspace.exists():
            return ""
        inputs = self.workspace.inputs()
        pages = self.workspace.web_pages()
        scratch = self.workspace.work_summary()
        if not inputs and not pages and not scratch:
            return ""
        lines = ["", "", "## This conversation's file workspace"]
        for entry in inputs:
            lines.append(
                f"- input: {entry.get('name')} (id {entry.get('id')}) at {entry.get('path')}"
            )
        for entry in pages:
            lines.append(f"- web page: {entry['path']} ({entry['size']} bytes)")
        for entry in scratch:
            lines.append(f"- scratch: {entry['path']} ({entry['size']} bytes)")
        return "\n".join(lines)

    def restored_block(self) -> str:
        """Names the files whose last change the user took back, which the model still remembers."""
        restored = self.toolbox.restored_files()
        if not restored:
            return ""
        names = "\n".join(f"- {json.dumps(ref.name)} (id {ref.id})" for ref in restored)
        return (
            "\n\n## Files the user took back to their earlier version\n"
            f"{names}\nYour last change to them is gone. Before you change one again, read it "
            "with `inspect_file` or `run_python` and start from what it says now."
        )

    def schemas(self) -> list[dict[str, Any]]:
        schemas = [
            *tool_schemas(include_clear=True, include_create=True, with_question=True),
            LOAD_URL_SCHEMA,
        ]
        if self.pictures.can_draw:
            schemas.append(GENERATE_IMAGE_SCHEMA)
        if self.allow_python:
            return schemas
        return [s for s in schemas if s["function"]["name"] not in _SKILL_CHAT_OFF]

    @staticmethod
    def handles(name: str) -> bool:
        return name in FILE_TOOL_NAMES or name in (LOAD_URL_TOOL, GENERATE_IMAGE_TOOL)

    @staticmethod
    def step_label(name: str, args: dict[str, Any] | None = None) -> str:
        args = args or {}
        if name == LIST_FILES_TOOL:
            return "Listing Drive files..."
        if name == INSPECT_FILE_TOOL:
            return f'Inspecting "{args.get("file") or "file"}"...'
        if name == RUN_PYTHON_TOOL:
            count = len(args.get("files") or [])
            return (
                f"Running Python on {count} file{'s' if count != 1 else ''}..."
                if count
                else ("Running Python...")
            )
        if name == CREATE_FILE_TOOL:
            return f'Creating "{_display_file_name(args)}"...'
        if name == GENERATE_IMAGE_TOOL:
            return "Changing a picture..." if args.get("images") else "Drawing a picture..."
        if name == LOAD_URL_TOOL:
            return f"Reading {_display_host(args.get('url'))}..."
        return "Clearing the file workspace..."

    @staticmethod
    def display_args(name: str, args: dict[str, Any]) -> dict[str, Any]:
        """Arguments for the step row and the stored message, with long text clipped."""
        if name == CREATE_FILE_TOOL:
            shown = {k: v for k, v in args.items() if k not in ("content", "sheets")}
            content = str(args.get("content") or "")
            if content:
                shown["content"] = _clip(content)
            sheets = args.get("sheets")
            if isinstance(sheets, list):
                shown["sheets"] = [
                    {
                        "name": sheet.get("name"),
                        "columns": sheet.get("columns"),
                        "rows": len(sheet.get("rows") or []),
                    }
                    for sheet in sheets
                    if isinstance(sheet, dict)
                ]
            return shown
        if name != RUN_PYTHON_TOOL:
            return args
        code = str(args.get("code") or "")
        if len(code) > _MAX_DISPLAY_CODE_CHARS:
            code = code[:_MAX_DISPLAY_CODE_CHARS] + "\n# ... clipped"
        return {"code": code, "files": args.get("files") or []}

    def _audit_mounts(self, refs: list[DriveFileRef]) -> None:
        for ref in refs:
            audit(
                action="drive.chat_mount",
                actor=self.user,
                target_type="file",
                target_id=ref.id,
                target_name=ref.name,
                conversation_id=str(self.conversation_id),
                shared=ref.shared,
            )

    async def call(
        self, name: str, args: dict[str, Any], *, progress: ToolProgress | None = None
    ) -> BuildToolOutcome:
        """Run one file tool off the event loop."""
        if name in _SKILL_CHAT_OFF and not self.allow_python:
            message = _SKILL_CHAT_OFF[name]
            return BuildToolOutcome(
                result=json.dumps({"ok": False, "error": message}),
                summary=f"Error: {message}",
                status="error",
            )
        if name == LOAD_URL_TOOL:
            result = await self._load_url(args)
        elif name == GENERATE_IMAGE_TOOL:
            result = await self.pictures.generate(args, progress=progress)
        else:
            result = await asyncio.to_thread(self.toolbox.call, name, args)
            if name == INSPECT_FILE_TOOL:
                await self.pictures.look(args, result)
        status = "error" if result.get("error") and not result.get("ok") else "success"
        return BuildToolOutcome(
            result=json.dumps(result, default=str), summary=_summary(name, result), status=status
        )

    async def _load_url(self, args: dict[str, Any]) -> dict[str, Any]:
        """Guard the given URL, read the page, keep its text in the workspace."""
        raw = str(args.get("url") or "")
        target = raw[:300]
        try:
            url = normalize_page_url(raw)
            target = audit_target(url)
            await asyncio.to_thread(guard_page_url, url)
        except WebPageBlockedError as exc:
            self._audit_page(target, OUTCOME_DENIED, reason=str(exc))
            return {"ok": False, "error": str(exc)}
        except WebPageError as exc:
            return {"ok": False, "error": str(exc)}
        try:
            page = await asyncio.to_thread(load_page, url)
            saved_path = await asyncio.to_thread(self._save_page, page)
        except (WebPageError, WorkspaceQuotaError) as exc:
            self._audit_page(target, OUTCOME_FAILURE, reason=str(exc))
            return {"ok": False, "error": str(exc)}
        self._audit_page(target, final=audit_target(page.final_url), status=page.status)
        truncated = page.total_chars > MAX_MODEL_CHARS
        result: dict[str, Any] = {
            "ok": True,
            "untrusted_web_content": True,
            "url": page.final_url,
            "title": page.title,
            "status": page.status,
            "text": page.text[:MAX_MODEL_CHARS],
            "total_chars": page.total_chars,
            "saved_path": saved_path,
        }
        if truncated:
            result["truncated"] = (
                f"Only the first {MAX_MODEL_CHARS:,} characters are shown. The whole page is at "
                "saved_path: pass it to create_file as `source`, or read parts with run_python."
            )
        if page.status >= 400:
            result["warning"] = (
                f"The site answered with HTTP {page.status}; the text may be an error page."
            )
        if page.total_chars > MAX_SAVED_CHARS:
            result["saved_truncated"] = (
                f"saved_path keeps the first {MAX_SAVED_CHARS:,} characters."
            )
        return result

    def _save_page(self, page: WebPage) -> str:
        with self.workspace.lock:
            self.workspace.ensure()
            return self.workspace.save_web_page(page_stem(page.final_url), page_document(page))

    def _audit_page(self, target: str, outcome: str = OUTCOME_SUCCESS, **detail: Any) -> None:
        audit(
            action="chat.load_url",
            actor=self.user,
            outcome=outcome,
            target_type="url",
            target_name=target,
            conversation_id=str(self.conversation_id),
            **detail,
        )


async def reply_picture_blocks(
    user_id: uuid.UUID, conversation_id: uuid.UUID, picture_ids: Sequence[str]
) -> list[dict[str, str]]:
    """The pictures a reply shows as MCP image content, small enough for a tool result.

    An MCP client has no Heym session, so a link alone shows it nothing. A picture that cannot be
    opened is left out: the reply's text still links it.
    """
    if not picture_ids:
        return []
    async with async_session_maker() as db:
        user = await db.get(User, user_id)
    if user is None:
        return []
    toolbox = ChatFileTools(user=user, conversation_id=conversation_id).toolbox
    blocks: list[dict[str, str]] = []
    for picture_id in picture_ids[:MAX_MCP_PICTURES]:
        try:
            [picture] = await asyncio.to_thread(
                toolbox.pictures, [picture_id], edge=MCP_PICTURE_EDGE
            )
        except (FileAccessError, OSError, RuntimeError, TimeoutError, ValueError) as exc:
            logger.warning("Picture %s was left out of an MCP reply: %s", picture_id, exc)
            continue
        header, _, data = picture.partition(";base64,")
        blocks.append({"type": "image", "data": data, "mimeType": header.removeprefix("data:")})
    return blocks


class AssistantFileTools:
    """The file tools of the canvas AI Assistant: ``inspect_file`` and ``run_python``.

    They read, with OCR for scans and images, and open only ``files``: the Drive files attached
    to this assistant conversation, by id with their names. Nothing is saved to Drive.
    """

    def __init__(
        self, *, user: User, conversation_id: uuid.UUID, files: Mapping[uuid.UUID, str]
    ) -> None:
        self._names = dict(files)
        self._chat = ChatFileTools(user=user, conversation_id=conversation_id)
        self._chat.toolbox = FileToolbox(
            self._chat.workspace,
            user.id,
            source_label="AI Assistant",
            on_mount=self._chat._audit_mounts,
            scope=RunFileScope(file_ids=frozenset(self._names)),
            save_outputs=False,
        )

    @staticmethod
    def instructions() -> str:
        """The rules block for the system prompt."""
        return "\n\n" + assistant_file_instructions()

    @staticmethod
    def schemas() -> list[dict[str, Any]]:
        return read_tool_schemas()

    @staticmethod
    def handles(name: str) -> bool:
        return name in READ_TOOL_NAMES

    def step_label(self, name: str, args: dict[str, Any]) -> str:
        """The step row's text, with the file's name where the model passed its id."""
        named = self._names.get(as_uuid(args.get("file")))
        return ChatFileTools.step_label(name, {**args, "file": named} if named else args)

    @staticmethod
    def display_args(name: str, args: dict[str, Any]) -> dict[str, Any]:
        return ChatFileTools.display_args(name, args)

    async def call(self, name: str, args: dict[str, Any]) -> BuildToolOutcome:
        """Run one reading tool off the event loop."""
        return await self._chat.call(name, args)


def _clip(text: str) -> str:
    if len(text) <= _MAX_DISPLAY_CODE_CHARS:
        return text
    return text[:_MAX_DISPLAY_CODE_CHARS] + "\n... clipped"


def _display_file_name(args: dict[str, Any]) -> str:
    try:
        fmt = normalize_format(args.get("format"))
    except ValueError:
        return str(args.get("filename") or "file")
    return output_name(args.get("filename"), fmt)


def _display_host(raw: object) -> str:
    try:
        return urlparse(normalize_page_url(str(raw or ""))).hostname or "the page"
    except WebPageError:
        return "the page"


def _summary(name: str, result: dict[str, Any]) -> str:
    error = str(result.get("error") or "")
    if error and not result.get("ok"):
        return f"Error: {error.strip().splitlines()[-1][:200]}"
    if name == LOAD_URL_TOOL:
        label = result.get("title") or _display_host(result.get("url"))
        return f"{label} · {int(result.get('total_chars') or 0):,} characters"
    if name == CREATE_FILE_TOOL:
        file = result.get("file") or {}
        return f"{file.get('name')} {'updated in' if file.get('replaced') else 'saved to'} Drive"
    if name == GENERATE_IMAGE_TOOL:
        if result.get("status") == ANSWERED_IN_WORDS:
            return "Answered without a picture"
        return f"{(result.get('file') or {}).get('name')} saved to Drive · {result.get('model')}"
    if name == LIST_FILES_TOOL:
        return f"{result.get('total', 0)} Drive files"
    if name == INSPECT_FILE_TOOL:
        summary = result.get("summary") or {}
        file = result.get("file") or {}
        seen_by = (result.get("picture") or {}).get("seen_by")
        looked = f" · looked at by {seen_by}" if seen_by else ""
        return f"{file.get('name')} · {summary.get('kind', 'file')}{looked}"
    if name == CLEAR_WORKSPACE_TOOL:
        return "Workspace cleared"
    generated = result.get("generated_files") or []
    if generated:
        return f"Done · {len(generated)} file{'s' if len(generated) != 1 else ''} saved to Drive"
    if error:
        return f"Finished with an error: {error.strip().splitlines()[-1][:200]}"
    return "Done"
