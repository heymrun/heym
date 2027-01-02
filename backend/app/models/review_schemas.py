"""Requests that wait for a person: what they ask, and how they are answered."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ReviewKind = Literal["approval", "choice", "form"]


class ReviewOptionItem(BaseModel):
    """One answer a choice offers."""

    model_config = ConfigDict(from_attributes=True)

    label: str
    value: str
    style: str = ""


class ReviewFieldItem(BaseModel):
    """One thing a form asks for."""

    model_config = ConfigDict(from_attributes=True)

    name: str
    label: str
    type: str = "text"
    required: bool = True
    placeholder: str = ""
    options: list[str] = Field(default_factory=list)


class ReviewQuestionItem(BaseModel):
    """What a request asks, and which answers besides approve and reject it takes."""

    model_config = ConfigDict(from_attributes=True)

    kind: ReviewKind = "approval"
    message: str = ""
    options: list[ReviewOptionItem] = Field(default_factory=list)
    fields: list[ReviewFieldItem] = Field(default_factory=list)
    submit_label: str = ""
    can_request_changes: bool = False
    can_edit: bool = False


class HITLDecisionPlace(BaseModel):
    """The screen somebody answered on, for the history of the request."""

    kind: Literal["approvals", "page", "space", "activity", "home", "board", "world", "heym"]
    id: str | None = Field(default=None, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


class ApprovalPlace(BaseModel):
    """Where a request is asked or was answered; the name only for a reader who can open it."""

    model_config = ConfigDict(from_attributes=True)

    kind: str
    id: str | None = None
    name: str = ""


class ApprovalFile(BaseModel):
    """A file that belongs to a request and that the reader can open in Drive."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    filename: str
    mime_type: str
    size_bytes: int


class ApprovalAnswer(BaseModel):
    """Who answered a request, where, and with what."""

    model_config = ConfigDict(from_attributes=True)

    at: datetime
    by_name: str | None = None
    by_you: bool = False
    place: ApprovalPlace | None = None
    note: str | None = Field(
        default=None, description="What should change, or why it was rejected, in their words."
    )
    edited_text: str | None = Field(
        default=None, description="The draft as they corrected it before approving."
    )
    answer: dict | None = Field(
        default=None, description="`choice` with label and value, or `values` by field name."
    )


class ApprovalItem(BaseModel):
    """One request as its reader sees it."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    status: Literal[
        "waiting",
        "approved",
        "edited",
        "changes_requested",
        "rejected",
        "answered",
        "declined",
        "expired",
        "cancelled",
    ]
    workflow_id: uuid.UUID | None = Field(
        default=None, description="Null when the reader cannot open the workflow."
    )
    execution_history_id: uuid.UUID | None = None
    workflow_name: str
    step_id: str
    step_label: str
    trigger_source: str | None = None
    summary: str
    text: str
    question: ReviewQuestionItem
    files: list[ApprovalFile] = Field(default_factory=list)
    asked_at: datetime
    expires_at: datetime
    can_decide: bool
    can_ask_again: bool = Field(
        default=False, description="It ended without an answer, and the reader may ask once more."
    )
    deciders: list[str] = Field(
        default_factory=list,
        description="Who decides when the step names people; empty means everyone who can open "
        "the workflow.",
    )
    asked_in: list[ApprovalPlace] = Field(default_factory=list)
    answered: ApprovalAnswer | None = None


class BrowserFormField(BaseModel):
    """One thing a website form holds."""

    model_config = ConfigDict(from_attributes=True)

    name: str
    value: str


class WaitingBrowserBase(BaseModel):
    """A browser of the reader that waits for them, and the chat it works for."""

    question_id: uuid.UUID
    conversation_id: uuid.UUID
    conversation_title: str
    run_id: uuid.UUID
    url: str
    created_at: datetime
    expires_at: datetime


class WaitingBrowserItem(WaitingBrowserBase):
    """`approval`: before it sends a form or presses a button. `input`: for what only the reader has."""

    kind: Literal["approval", "input"]


class WaitingBrowserForm(WaitingBrowserBase):
    """A filled-in website form a browser of the reader waits with.

    With `tool` it is a tool of the website itself: `button` is its name, `fields` what is passed to it.
    It is answered through the chat it runs in: `POST /api/chats/{conversation_id}/browser/
    {run_id}/decision`.
    """

    button: str
    fields: list[BrowserFormField]
    tool: bool = False


class WaitingBrowserInput(WaitingBrowserBase):
    """Something only the reader can enter or do, such as a password. The chat has the fields for it."""

    message: str


class ApprovalListResponse(BaseModel):
    """A page of requests. `total` counts them all, without the browsers."""

    total: int
    items: list[ApprovalItem]
    browser_forms: list[WaitingBrowserForm] = Field(default_factory=list)
    browser_inputs: list[WaitingBrowserInput] = Field(default_factory=list)


class ApprovalCountResponse(BaseModel):
    """How much waits for the reader, also by page, board and workflow id."""

    model_config = ConfigDict(from_attributes=True)

    total: int
    pages: dict[str, int]
    boards: dict[str, int]
    workflows: dict[str, int]
