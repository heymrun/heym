"""Pictures in a chat turn: looking at one OCR cannot read, and making new ones.

``inspect_file`` reads the text of an image with OCR. When there is none, or when the model asks a
``question`` about the picture itself, the picture goes to the chat's own model. ``generate_image``
draws a new picture, or changes given ones, also with the chat's own model: only an image model has
the tool. A model that cannot do one of the two says so; Heym never takes another model instead.

Every client of a chat turn has both: the Chat tab, Heym Work's Chat and Spaces, MCP ``heym_chat``
and A2A. The audit lines are written here, in the API layer.
"""

from __future__ import annotations

import asyncio
import json
import re
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any

from app.db.models import Credential, User
from app.db.session import async_session_maker
from app.services.audit_log import OUTCOME_FAILURE, OUTCOME_SUCCESS, audit
from app.services.chat_progress import ToolProgress
from app.services.encryption import decrypt_config
from app.services.file_origin import files_from_session
from app.services.file_sandbox.manifest import FileAccessError
from app.services.file_sandbox.tools import FileToolbox, store_outputs, with_markdown
from app.services.file_sandbox.workspace import CollectedFile, WorkspaceQuotaError
from app.services.image_models import is_image_model
from app.services.llm_trace import LLMTraceContext
from app.services.picture_look import (
    PictureLookError,
    look_at_picture,
    ocr_found_text,
    picture_question,
)
from app.services.picture_maker import (
    ASPECT_RATIOS,
    ATTEMPTS,
    MAX_PROMPT_CHARS,
    PictureError,
    make_picture,
)

GENERATE_IMAGE_TOOL = "generate_image"
ANSWERED_IN_WORDS = "answered_in_words"
TEXT_IS_ENOUGH = (
    "Answer from this text. Only when the user's message asks about colours, layout, a chart's shape "
    "or something else that text cannot tell, call inspect_file again with that as `question`. If "
    "the rows of a table got mixed up, `heym_ocr.image_to_text(data, psm='6').text` in run_python "
    "reads the text as one block."
)
MAX_SOURCE_PICTURES = 8
# Each one is paid for; more needs another message from the user.
MAX_PICTURES_PER_REPLY = 10
_NAME_CHARS = 40
_EXTENSIONS = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp", "image/gif": "gif"}
_SHOWN_PICTURE = re.compile(
    r"!\[[^\n]*?\]\([^)\s]*/api/files/([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})/download\)"
)

GENERATE_IMAGE_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": GENERATE_IMAGE_TOOL,
        "description": (
            "Draw a picture with this chat's image model and save it to Heym Drive: photos, "
            "illustrations, logos, icons, posters. With `images` it changes or combines the "
            "user's own pictures. One call makes one picture. Not for a chart of data or a diagram."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "prompt": {
                    "type": "string",
                    "description": (
                        "What the picture shows, complete in itself: the image model does not see "
                        "this conversation. Subject, setting, style, colours, and any text to "
                        "write in it, word for word. For a change, say what changes and what stays."
                    ),
                },
                "images": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": (
                        "Drive ids or exact names of pictures to change, combine or start from, "
                        "such as an attached photo or a picture made earlier."
                    ),
                },
                "aspect_ratio": {
                    "type": "string",
                    "enum": list(ASPECT_RATIOS),
                    "description": "The shape. Leave it out when the user did not ask for one.",
                },
                "filename": {
                    "type": "string",
                    "description": "Two or three words that name the picture, no extension.",
                },
            },
            "required": ["prompt"],
        },
    },
}


@dataclass(frozen=True)
class _ChatModel:
    """The model this turn talks to."""

    client: Any
    model: str
    provider: str
    message: str
    trace_context: LLMTraceContext | None


class ChatPictures:
    """What one chat turn can do with pictures."""

    def __init__(
        self,
        *,
        user: User,
        conversation_id: uuid.UUID,
        toolbox: FileToolbox,
        team_id: uuid.UUID | None = None,
    ) -> None:
        self.user = user
        self.conversation_id = conversation_id
        self.team_id = team_id
        self._toolbox = toolbox
        self._chat: _ChatModel | None = None
        self._made = 0

    def use_model(
        self,
        client: Any,
        model: str,
        provider: str,
        *,
        message: str,
        trace_context: LLMTraceContext | None = None,
    ) -> None:
        """Set the chat's model: the one that looks at pictures and draws them."""
        self._chat = _ChatModel(client, model, provider, message, trace_context)

    @property
    def can_draw(self) -> bool:
        """Whether the chat's model is an image model."""
        return self._chat is not None and is_image_model(self._chat.model)

    async def look(self, args: Mapping[str, Any], result: dict[str, Any]) -> None:
        """Add what the model sees to an ``inspect_file`` result whose image has no readable text."""
        picture = result.pop("preview", None)
        summary = result.get("summary")
        if self._chat is None or not isinstance(summary, dict) or summary.get("kind") != "image":
            return
        question = str(args.get("question") or "")
        if not question.strip() and ocr_found_text(summary):
            summary.pop("suggestion", None)
            result["next"] = TEXT_IS_ENOUGH
            return
        summary.pop("suggestion", None)
        if picture is None:
            result["picture"] = {"error": "The picture could not be opened."}
            return
        try:
            seen = await asyncio.to_thread(
                look_at_picture,
                self._chat.client,
                self._chat.model,
                self._chat.provider,
                picture=picture,
                question=picture_question(question, self._chat.message),
                trace_context=self._chat.trace_context,
            )
        except PictureLookError as exc:
            result["picture"] = {
                "error": f"{self._chat.model} could not look at the picture: {exc}",
                "next": (
                    "Answer from the OCR text if there is any. Otherwise tell the user why: when "
                    f"the error is about image input, say that {self._chat.model}, the model "
                    "picked for this chat, does not support images. Never guess what it shows."
                ),
            }
            return
        result["picture"] = {
            "seen_by": seen.model,
            "answer": seen.text,
            "next": (
                "This is what the picture shows. Answer the user from it now, with colours in "
                "words: no further tool call is needed unless the user's message itself asks for a "
                "hex code, a size in pixels or a detail that is missing here."
            ),
        }

    async def generate(
        self, args: Mapping[str, Any], *, progress: ToolProgress | None = None
    ) -> dict[str, Any]:
        """Draw one picture with the chat's model and save it to the user's Drive."""
        if self._chat is None or not self.can_draw:
            model = self._chat.model if self._chat is not None else "This chat's model"
            return {"ok": False, "error": f"{model} does not support creating images."}
        model = self._chat.model
        credential: Credential | None = None
        try:
            prompt, aspect_ratio, sources = _checked(args)
            if self._made >= MAX_PICTURES_PER_REPLY:
                raise PictureError(
                    f"One reply makes at most {MAX_PICTURES_PER_REPLY} pictures. Show these and "
                    "offer to go on in the next message."
                )
            credential = await self._credential()
            pictures = await asyncio.to_thread(self._toolbox.pictures, sources) if sources else []
            self._made += 1
            made = await make_picture(
                credential.type,
                await asyncio.to_thread(decrypt_config, credential.encrypted_config),
                model=model,
                prompt=prompt,
                pictures=pictures,
                aspect_ratio=aspect_ratio,
                trace_context=self._trace_context(),
                on_retry=_retry_line(progress),
            )
            if not made.data:
                self._audit(credential, OUTCOME_FAILURE, reason="no picture")
                return {
                    "ok": False,
                    "status": ANSWERED_IN_WORDS,
                    "text": made.text,
                    "next": "No picture was made. Tell the user what the image model said.",
                }
            file = await self._save(made.data, made.mime, _file_stem(args, prompt))
        except (PictureError, FileAccessError, WorkspaceQuotaError, ValueError) as exc:
            if credential is not None:
                self._audit(credential, OUTCOME_FAILURE, reason=str(exc)[:200])
            return {"ok": False, "error": str(exc)}
        except (OSError, RuntimeError, TimeoutError) as exc:
            # A source picture the sandbox could not open.
            return {"ok": False, "error": f"The picture could not be prepared: {exc}"}
        self._audit(credential, OUTCOME_SUCCESS, file_id=file["id"])
        result: dict[str, Any] = {
            "ok": True,
            "file": file,
            "model": model,
            "next": "Put file.markdown into your answer as it is, so the user sees the picture.",
        }
        if made.text:
            result["model_said"] = made.text[:1000]
        return result

    async def _credential(self) -> Credential:
        """The credential that serves this chat, also when a Model Router picked it.

        The turn already checked that the user may use it, so nothing in a prompt can name another.
        """
        context = self._chat.trace_context if self._chat is not None else None
        credential_id = context.credential_id if context is not None else None
        async with async_session_maker() as db:
            credential = await db.get(Credential, credential_id) if credential_id else None
        if credential is None:
            raise PictureError("The credential of this chat no longer exists.")
        return credential

    def _trace_context(self) -> LLMTraceContext | None:
        context = self._chat.trace_context if self._chat is not None else None
        if context is None:
            return None
        return replace(context, node_label="Picture", model_routing=None, trace_ids=[])

    async def _save(self, data: bytes, mime: str, stem: str) -> dict[str, Any]:
        """Keep the picture in Drive. In a team's conversation the team sees the reply it is in, so
        it starts shared with the team, like a screenshot of the browser."""
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        picture = CollectedFile(name=f"{stem}-{stamp}.{_EXTENSIONS[mime]}", data=data, mime=mime)
        with files_from_session(str(self.conversation_id) if self.team_id else None):
            stored, rejected = await asyncio.to_thread(
                store_outputs,
                [picture],
                owner_id=self.user.id,
                workflow_id=None,
                source_label="Chat",
                conversation_id=self.conversation_id,
                # Earlier replies keep showing the picture they made.
                replace=False,
                team_id=self.team_id,
            )
        if not stored:
            raise PictureError(f"The picture could not be saved to Drive: {'; '.join(rejected)}")
        file = stored[0]
        if file.pop("shared_with_team", False):
            audit(
                action="drive.team_sharing_update",
                actor=self.user,
                target_type="file",
                target_id=file["id"],
                target_name=file["name"],
                enabled=True,
                team_id=self.team_id,
                source="chat",
            )
        return with_markdown(file)

    def _audit(self, credential: Credential, outcome: str, **detail: Any) -> None:
        audit(
            action="chat.generate_image",
            actor=self.user,
            outcome=outcome,
            target_type="credential",
            target_id=credential.id,
            target_name=credential.name,
            model=self._chat.model if self._chat is not None else None,
            conversation_id=str(self.conversation_id),
            **detail,
        )

    def drawing_client(self, message: str, attached: Sequence[str], history: Sequence[dict]) -> Any:
        """Stands in for the model when the chat's model only draws and cannot call tools."""
        sources = list(attached)[:MAX_SOURCE_PICTURES]
        if not sources and (earlier := last_shown_picture(history)) is not None:
            sources = [earlier] if self._toolbox.can_open(earlier) else []
        return DrawingClient(
            message=message,
            sources=sources,
            from_earlier=bool(sources) and not attached,
        )


class DrawingClient:
    """Answers a chat round for a model that only draws, such as Gemini Nano Banana 3.

    It refuses tools, so the usual loop fails with it. Here the user's message is the request: the
    first answer calls ``generate_image``, the next one shows what came back. The loop around it
    stays the same, with its steps, its Stop button and its recovery after a restart.
    """

    # No host: nothing is ever sent through this client.
    base_url = ""

    def __init__(self, *, message: str, sources: Sequence[str], from_earlier: bool) -> None:
        prompt = message.strip()[:MAX_PROMPT_CHARS]
        self._arguments: dict[str, Any] = {
            "prompt": (
                "The given picture is from earlier in this conversation. Change it when the "
                "request below is about it; otherwise ignore it and make a new picture.\n\n"
                f"Request: {prompt}"[:MAX_PROMPT_CHARS]
                if from_earlier
                else prompt
            ),
            "filename": _stem(prompt),
        }
        if sources:
            self._arguments["images"] = list(sources)
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs: Any) -> SimpleNamespace:
        last = kwargs["messages"][-1]
        result = _tool_result(last)
        if result is None:
            # The first round, or one a restart cut off before the picture was saved.
            call = SimpleNamespace(
                id=f"call_{uuid.uuid4().hex[:24]}",
                type="function",
                function=SimpleNamespace(
                    name=GENERATE_IMAGE_TOOL, arguments=json.dumps(self._arguments)
                ),
            )
            return _completion(tool_calls=[call])
        return _completion(content=_drawn_reply(result))


def _completion(content: str | None = None, tool_calls: list | None = None) -> SimpleNamespace:
    message = SimpleNamespace(role="assistant", content=content, tool_calls=tool_calls)
    choice = SimpleNamespace(message=message, finish_reason="stop", index=0)
    return SimpleNamespace(choices=[choice], usage=None)


def _tool_result(message: Mapping[str, Any]) -> dict[str, Any] | None:
    if message.get("role") != "tool":
        return None
    try:
        result = json.loads(str(message.get("content") or ""))
    except ValueError:
        return None
    return result if isinstance(result, dict) else None


def _drawn_reply(result: Mapping[str, Any]) -> str:
    file = result.get("file")
    if isinstance(file, Mapping) and file.get("markdown"):
        said = str(result.get("model_said") or "").strip()
        return f"{said}\n\n{file['markdown']}" if said else str(file["markdown"])
    # What the model said in words is its answer.
    return str(result.get("text") or f"The picture could not be made. {result.get('error') or ''}")


def shown_pictures(content: str) -> list[str]:
    """The Drive ids of the pictures a reply shows, each once."""
    return list(dict.fromkeys(_SHOWN_PICTURE.findall(content or "")))


def last_shown_picture(history: Sequence[Mapping[str, Any]]) -> str | None:
    """The Drive id of the newest picture a reply of this conversation shows."""
    for message in reversed(history):
        if message.get("role") == "assistant":
            shown = shown_pictures(str(message.get("content") or ""))
            if shown:
                return shown[-1]
    return None


def _checked(args: Mapping[str, Any]) -> tuple[str, str | None, list[str]]:
    prompt = str(args.get("prompt") or "").strip()
    if not prompt:
        raise PictureError("Pass `prompt`: what the picture shows.")
    if len(prompt) > MAX_PROMPT_CHARS:
        raise PictureError(f"`prompt` is limited to {MAX_PROMPT_CHARS:,} characters.")
    aspect_ratio = str(args.get("aspect_ratio") or "").strip() or None
    if aspect_ratio is not None and aspect_ratio not in ASPECT_RATIOS:
        raise PictureError(f"`aspect_ratio` is one of {', '.join(ASPECT_RATIOS)}.")
    raw = args.get("images") or []
    sources = [str(item) for item in ([raw] if isinstance(raw, str) else raw) if str(item).strip()]
    if len(sources) > MAX_SOURCE_PICTURES:
        raise PictureError(f"Pass at most {MAX_SOURCE_PICTURES} pictures in `images`.")
    return prompt, aspect_ratio, sources


def _stem(text: str) -> str:
    words = re.sub(r"[^\w]+", "-", text.strip()).strip("-_").lower()
    if len(words) > _NAME_CHARS:
        words = words[:_NAME_CHARS].rsplit("-", 1)[0]
    return words or "picture"


def _file_stem(args: Mapping[str, Any], prompt: str) -> str:
    named = str(args.get("filename") or "").strip()
    return _stem(re.sub(r"\.(?:png|jpe?g|webp|gif)$", "", named, flags=re.IGNORECASE) or prompt)


def _retry_line(progress: ToolProgress | None) -> Any:
    def show(attempt: int) -> None:
        if progress is not None:
            progress.message = f"The image model is busy. Retrying, step {attempt} of {ATTEMPTS}"

    return show
