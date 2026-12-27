from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.services.chat_attachments import MAX_CHAT_ATTACHMENTS

# Heym Work adds a Space's Summary.md to its conversation's instructions.
CONVERSATION_INSTRUCTIONS_MAX = 24_000
INSTRUCTIONS_DRAFT_MAX = 8000


class ConversationCreate(BaseModel):
    board_id: uuid.UUID | None = None
    title: str = "New Chat"
    # "space": a conversation shared with `team_id` (Heym Work's Spaces).
    source: Literal["chat", "space"] = "chat"
    team_id: uuid.UUID | None = None
    instructions: str | None = Field(default=None, max_length=CONVERSATION_INSTRUCTIONS_MAX)


# dashboard_conversations.title is String(255).
ConversationTitle = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)
]


ChatProjectName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)
]


class ChatProjectRename(BaseModel):
    name: ChatProjectName
    new_name: ChatProjectName


class ConversationUpdate(BaseModel):
    project: ChatProjectName | None = None
    title: ConversationTitle | None = None
    is_pinned: bool | None = None
    instructions: str | None = Field(default=None, max_length=CONVERSATION_INSTRUCTIONS_MAX)
    team_id: uuid.UUID | None = None


class ConversationFork(BaseModel):
    # The last message to copy. Null copies none: an empty conversation with the source's
    # owner, team and instructions. It has no default, so leaving it out stays an error.
    through_message_id: uuid.UUID | None


class InstructionsDraftRequest(BaseModel):
    """What a team conversation is for; the model writes its instructions from this."""

    credential_id: uuid.UUID
    model: str = Field(min_length=1, max_length=200)
    title: str = Field(min_length=1, max_length=255)
    description: str = Field(default="", max_length=2000)
    team_name: str = Field(default="", max_length=255)
    current: str = Field(default="", max_length=INSTRUCTIONS_DRAFT_MAX)
    max_chars: int = Field(default=INSTRUCTIONS_DRAFT_MAX, ge=200, le=INSTRUCTIONS_DRAFT_MAX)
    # One id per dialog, so repeated drafts share an OpenCode provider's prompt cache.
    session_id: uuid.UUID | None = None


class InstructionsDraftResponse(BaseModel):
    instructions: str
    trace_id: uuid.UUID | None = None


class ProgressSummaryRequest(BaseModel):
    """What to update: the document so far and the time of the last message it covers."""

    credential_id: uuid.UUID
    model: str = Field(min_length=1, max_length=200)
    current: str = Field(default="", max_length=50_000)
    after: AwareDatetime | None = None


class ProgressSummaryResponse(BaseModel):
    markdown: str
    # The last message the document covers; send it back as `after` with the next request.
    covered_until: datetime
    # How many messages this call worked in.
    messages: int
    trace_id: uuid.UUID | None = None


def _coerce_source(value: object) -> object:
    """Treat a missing/NULL source as a Chat tab conversation."""
    return value or "chat"


class ConversationResponse(BaseModel):
    id: uuid.UUID
    title: str
    source: str = "chat"
    # Who started it: "work" (Heym Work), "claude" or "chatgpt"; None when unknown.
    client: str | None = None
    team_id: uuid.UUID | None = None
    project: str | None = None
    board_id: uuid.UUID | None = None
    is_pinned: bool
    is_running: bool
    has_unread: bool
    created_at: datetime
    updated_at: datetime
    # Search only: the message text around the first match, when the title did not match.
    match_snippet: str | None = None

    _normalize_source = field_validator("source", mode="before")(_coerce_source)

    model_config = {"from_attributes": True}


class ConversationListResponse(BaseModel):
    conversations: list[ConversationResponse]


class ConversationForkResponse(BaseModel):
    conversation: ConversationResponse
    # The copy of the message the fork went through, for the edit that follows; null for an
    # empty fork.
    edited_message_id: uuid.UUID | None


ToolCallStatus = Literal[
    "running", "success", "error", "pending", "timeout", "cancelled", "compressed"
]


class ToolCallRecord(BaseModel):
    id: str
    name: str
    label: str
    args: dict[str, Any] = Field(default_factory=dict)
    response_summary: str | None = None
    elapsed_ms: float | None = None
    status: ToolCallStatus
    # What the model wrote in the same round before this call; shown above it.
    narration: str | None = None


class MessageResponse(BaseModel):
    id: uuid.UUID
    role: str
    content: str
    created_at: datetime
    tool_calls: list[ToolCallRecord] | None = None
    author_user_id: uuid.UUID | None = None
    # A regenerated reply: the version it shows, 1-based, and how many it has.
    version: int | None = None
    version_count: int | None = None
    # A regenerated version: when it started, so its time counts from the regenerate.
    reply_started_at: datetime | None = None
    # The latest reply only: the actions any of its versions took, which Regenerate never
    # runs again. Empty when it only read.
    taken_actions: list[str] | None = None
    # The suggested next message after this reply: None until asked, "" when there is none.
    next_prompt: str | None = None

    model_config = {"from_attributes": True}


class QueuedMessageResponse(BaseModel):
    id: uuid.UUID
    content: str
    credential_id: uuid.UUID
    model: str
    attachment_name: str | None = None
    attachment_names: list[str] = Field(default_factory=list)
    author_user_id: uuid.UUID | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class FirstRequest(BaseModel):
    """What a conversation started with: a person's words, or an integration's instruction."""

    text: str
    kind: Literal["user", "integration"]


class ConversationDetailResponse(BaseModel):
    id: uuid.UUID
    title: str
    source: str = "chat"
    client: str | None = None
    team_id: uuid.UUID | None = None
    project: str | None = None
    board_id: uuid.UUID | None = None
    is_pinned: bool
    is_running: bool
    has_unread: bool
    last_credential_id: uuid.UUID | None = None
    last_model: str | None = None
    created_at: datetime
    updated_at: datetime
    messages: list[MessageResponse]
    queued_messages: list[QueuedMessageResponse] = Field(default_factory=list)
    # None when nothing was recorded; older conversations are not guessed.
    first_request: FirstRequest | None = None

    _normalize_source = field_validator("source", mode="before")(_coerce_source)

    model_config = {"from_attributes": True}


class ChatFileAttachment(BaseModel):
    name: str
    kind: Literal["text", "image", "pdf", "zip", "file"]
    content: str = ""
    # kind "file": a Drive file id. The server checks access and fills name, size and mime.
    file_id: uuid.UUID | None = None
    size: int | None = None
    mime: str | None = None
    skill_drive_files: bool = Field(
        default=False,
        description="kind zip: the skills in this zip may read the user's Drive files once Chat puts them on an agent (driveFilesEnabled).",
    )


class BrowserDecisionRequest(BaseModel):
    """The user's answer to a browser that waits: before it sends a form, or for their input."""

    question_id: uuid.UUID
    decision: Literal["approved", "changed", "declined", "filled"]
    note: str = Field(default="", max_length=2_000, description="What to change in the form.")
    values: list[Annotated[str, StringConstraints(max_length=1_000)]] = Field(
        default_factory=list,
        max_length=8,
        repr=False,
        description=(
            "With `filled`: what the user typed for each of the question's `inputs`, in their "
            "order. It goes into the page and is never stored, logged or shown to a model."
        ),
    )

    @model_validator(mode="after")
    def _change_says_what(self) -> "BrowserDecisionRequest":
        if self.decision == "changed" and not self.note.strip():
            raise ValueError("Say what to change.")
        return self


class BrowserAutoApproveRequest(BaseModel):
    """Whether a running browser may send forms and press buttons without asking its user."""

    enabled: bool


class MessageCreate(BaseModel):
    content: str
    credential_id: str
    model: str
    attachment: ChatFileAttachment | None = Field(
        default=None, description="One attached file; it goes before any in attachments."
    )
    attachments: list[ChatFileAttachment] = Field(
        default_factory=list,
        max_length=MAX_CHAT_ATTACHMENTS,
        description=f"The files attached to the message, at most {MAX_CHAT_ATTACHMENTS}.",
    )
    allow_build: bool = Field(
        default=False,
        description="Chat build mode: the turn may save, test-run and finish workflows.",
    )
    allow_skill_write: bool = Field(
        default=False,
        description=(
            "The turn may create or update an agent skill. It does not enable the rest of "
            "build mode."
        ),
    )
    target_workflow_id: uuid.UUID | None = Field(
        default=None,
        description="The workflow an AI edit changes. Needs allow_build or allow_skill_write.",
    )
    browser_approval: bool = Field(
        default=False,
        description=(
            "The client shows the question `browse_web` asks before it sends a form, and answers "
            "it with POST /chats/{id}/browser/{run_id}/decision. Without it a form stays unsent "
            "unless the message asks for it to be sent."
        ),
    )
    browser_input: bool = Field(
        default=False,
        description=(
            "The client also shows a `browser_question` of kind `input`: a form for what only the "
            "user can enter on the page, such as a password or a code, which it answers with "
            "`filled`. Works together with browser_approval. Without it the browser stops at a "
            "page that asks for a secret."
        ),
    )
    browser_offer: bool = Field(
        default=False,
        description=(
            "The client shows the task a reply offers to do in the browser (the arguments of its "
            "`offer_browser_task` step) and sends it as a message when the user says yes. One with "
            "`in_work` is done in Heym Work itself, by its Work assistant."
        ),
    )
    edit_message_id: uuid.UUID | None = Field(
        default=None,
        description=(
            "Edit an earlier user message: it and every message after it are removed, and "
            "this content is sent in its place. Its attachments are kept unless new ones "
            "are sent. Refused with 409 while a reply is running."
        ),
    )

    def requested_attachments(self) -> list[ChatFileAttachment]:
        """Every attached file in order: `attachment` first, then `attachments`."""
        single = [self.attachment] if self.attachment is not None else []
        return [*single, *self.attachments]


class ConversationTitleGenerate(BaseModel):
    credential_id: str
    model: str


class QueuedMessageUpdate(BaseModel):
    content: str = Field(min_length=1)


class SendMessageResponse(BaseModel):
    conversation_id: uuid.UUID
    status: Literal["started", "queued"]
    user_message: MessageResponse | None = None
    queued_message: QueuedMessageResponse | None = None


class ReplyRegenerate(BaseModel):
    """Answer the latest message again, keeping the earlier answer as a version."""

    credential_id: str
    model: str
    allow_build: bool = Field(
        default=False,
        description=(
            "Chat build mode, as for a new message. When an earlier version of the reply took "
            "actions, the regenerated reply still only reads."
        ),
    )
    allow_skill_write: bool = False
    target_workflow_id: uuid.UUID | None = None
    browser_approval: bool = Field(default=False, description="As for a new message.")
    browser_input: bool = Field(default=False, description="As for a new message.")
    browser_offer: bool = Field(default=False, description="As for a new message.")


class ReplyRegenerateResponse(BaseModel):
    conversation_id: uuid.UUID
    message_id: uuid.UUID
    status: Literal["started"]


class ReplyVersionSelect(BaseModel):
    version: int = Field(ge=1, description="The version to show, 1-based.")


class NextPromptRequest(BaseModel):
    credential_id: str
    model: str


class NextPromptResponse(BaseModel):
    """The suggested next message, or None; `message_id` is the reply it follows."""

    suggestion: str | None = None
    message_id: uuid.UUID | None = None


class QuickPromptsResponse(BaseModel):
    prompts: list[str]


class QuickPromptsUpdate(BaseModel):
    prompts: list[str]


class ContextBreakdown(BaseModel):
    system: int
    workflows: int
    user_rules: int
    history: int
    attachment: int


class ContextSummaryResponse(BaseModel):
    used: int
    limit: int
    breakdown: ContextBreakdown
