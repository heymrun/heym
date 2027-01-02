"""Everything that waits for one person, and what was decided before.

One list for every screen: the approvals page, a review widget, a Space and the count in a menu
all read it, so they cannot disagree. An instance administrator gets the list of the person they
are, not the whole instance. The review link and a Slack step's key stay out of it.

A browser that waits, before it sends a form or for what only its user can enter, is not a request of
a run. It lives as long as its browser does, and only the person who started it may answer, so those
stand beside the requests.
"""

from __future__ import annotations

import asyncio
import uuid
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import Select, and_, exists, false, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.db.models import BoardCardRun, ExecutionHistory, GeneratedFile, HITLRequest, Workflow
from app.services.chat_browser.approval import OpenQuestion, open_questions
from app.services.drive_file_access import drive_file_access_rows
from app.services.hitl_widget_filter import HitlWidgetFilter
from app.services.one_time_run_record import TEMPORARY_WORKFLOW_KIND
from app.services.review_deciders import (
    decidable_clause,
    deciders_of,
    is_named_clause,
    visible_clause,
)
from app.services.review_places import (
    BOARD,
    CHAT,
    PAGE,
    SLACK,
    AskedRequest,
    Place,
    named_places,
    places_of,
)
from app.services.review_question import KIND_APPROVAL, ReviewQuestion, stored_question
from app.services.workflow_access import workflow_access_clause

WAITING = "waiting"
APPROVED = "approved"
EDITED = "edited"
CHANGES_REQUESTED = "changes_requested"
REJECTED = "rejected"
ANSWERED = "answered"
DECLINED = "declined"
EXPIRED = "expired"
CANCELLED = "cancelled"

# More than anybody works through; a menu shows "99+" long before.
MAX_COUNTED = 1000

last_asked_at = func.coalesce(HITLRequest.asked_at, HITLRequest.created_at)


@dataclass(frozen=True)
class ReviewFile:
    """A file a step made for its request, for a reader who may open it."""

    id: uuid.UUID
    filename: str
    mime_type: str
    size_bytes: int


@dataclass(frozen=True)
class Answered:
    """Who answered a request, where, and with what."""

    at: datetime
    by_name: str | None = None
    by_you: bool = False
    place: Place | None = None
    note: str | None = None
    edited_text: str | None = None
    answer: dict | None = None


@dataclass(frozen=True)
class ListedReview:
    """One request as its reader sees it. The workflow and its run only if they can open them."""

    id: uuid.UUID
    status: str
    workflow_id: uuid.UUID | None
    execution_history_id: uuid.UUID | None
    workflow_name: str
    step_id: str
    step_label: str
    trigger_source: str | None
    summary: str
    text: str
    question: ReviewQuestion
    files: list[ReviewFile]
    asked_at: datetime
    expires_at: datetime
    can_decide: bool
    can_ask_again: bool
    deciders: list[str]
    asked_in: list[Place]
    answered: Answered | None = None


@dataclass(frozen=True)
class WaitingBrowser:
    """A browser that waits for its user, and the chat it works for."""

    question: OpenQuestion
    conversation: Place


@dataclass(frozen=True)
class WaitingCount:
    """How much waits for a reader, and on which pages, boards and workflows."""

    total: int = 0
    pages: dict[str, int] = field(default_factory=dict)
    boards: dict[str, int] = field(default_factory=dict)
    workflows: dict[str, int] = field(default_factory=dict)


_COLUMNS = (
    HITLRequest.id,
    HITLRequest.workflow_id,
    HITLRequest.execution_history_id,
    HITLRequest.workflow_name,
    HITLRequest.agent_node_id,
    HITLRequest.agent_label,
    HITLRequest.summary,
    HITLRequest.original_draft_text,
    HITLRequest.question,
    HITLRequest.status,
    HITLRequest.decision,
    HITLRequest.edited_text,
    HITLRequest.refusal_reason,
    HITLRequest.answer,
    last_asked_at.label("asked_at"),
    HITLRequest.expires_at,
    HITLRequest.resolved_at,
    HITLRequest.deciders_only,
    HITLRequest.decided_by_user_id,
    HITLRequest.decided_by_name,
    HITLRequest.decided_in,
    HITLRequest.decided_in_id,
    HITLRequest.conversation_id,
    HITLRequest.original_agent_output["_slack"].label("slack"),
    HITLRequest.original_agent_output["_generated_files"].label("files"),
)


def _is_waiting(now: datetime) -> ColumnElement[bool]:
    return and_(HITLRequest.status == "pending", HITLRequest.expires_at > now)


def _is_from(sources: Sequence[HitlWidgetFilter]) -> ColumnElement[bool]:
    return or_(
        false(),
        *(
            and_(
                HITLRequest.workflow_id == source.workflow_id,
                *([HITLRequest.agent_node_id == source.node_id] if source.node_id else []),
            )
            for source in sources
        ),
    )


def _status(row: Any, question: ReviewQuestion, now: datetime) -> str:
    if row.status == "pending":
        return WAITING if row.expires_at > now else EXPIRED
    if row.status != "resolved":
        return row.status if row.status in (EXPIRED, CANCELLED) else CANCELLED
    asks_to_approve = question.kind == KIND_APPROVAL
    if row.decision == "refuse":
        return REJECTED if asks_to_approve else DECLINED
    if row.decision == "changes":
        return CHANGES_REQUESTED
    if row.decision == "edit":
        # A Slack step keeps a wish for changes as an edit; its text cannot be edited.
        return EDITED if question.can_edit else CHANGES_REQUESTED
    return APPROVED if asks_to_approve else ANSWERED


def _answered_in(
    row: Any, question: ReviewQuestion, places: dict[tuple[str, str], Place]
) -> Place | None:
    if not row.decided_in:
        return None
    place_id = row.decided_in_id or ""
    if row.decided_in in (PAGE, BOARD, CHAT):
        # One the reader cannot open stays without a name.
        return places.get((row.decided_in, place_id)) or Place(row.decided_in)
    channel = question.slack_channel if row.decided_in == SLACK else ""
    return Place(row.decided_in, channel, place_id or None)


def _answered(row: Any, status: str, reader_id: uuid.UUID, place: Place | None) -> Answered | None:
    if row.status != "resolved":
        return None
    answer = row.answer or {}
    note = {
        CHANGES_REQUESTED: answer.get("note") or row.edited_text,
        REJECTED: row.refusal_reason,
        DECLINED: row.refusal_reason,
    }.get(status)
    return Answered(
        at=row.resolved_at or row.expires_at,
        by_name=row.decided_by_name,
        by_you=row.decided_by_user_id == reader_id,
        place=place,
        note=note,
        edited_text=row.edited_text if status == EDITED else None,
        answer={key: answer[key] for key in ("choice", "values") if key in answer} or None,
    )


def _file_ids(raw: object) -> list[uuid.UUID]:
    ids: list[uuid.UUID] = []
    for item in raw if isinstance(raw, list) else []:
        try:
            ids.append(uuid.UUID(str(item["id"])))
        except (KeyError, TypeError, ValueError):
            continue
    return ids


async def _files(
    db: AsyncSession, reader_id: uuid.UUID, wanted: set[uuid.UUID]
) -> dict[uuid.UUID, ReviewFile]:
    if not wanted:
        return {}
    reachable = drive_file_access_rows(reader_id).subquery()
    rows = await db.execute(
        select(
            GeneratedFile.id,
            GeneratedFile.filename,
            GeneratedFile.mime_type,
            GeneratedFile.size_bytes,
        ).where(GeneratedFile.id.in_(wanted), GeneratedFile.id.in_(select(reachable.c.file_id)))
    )
    return {row.id: ReviewFile(*row) for row in rows.all()}


def _query(reader_id: uuid.UUID) -> Select:
    return (
        select(
            *_COLUMNS,
            ExecutionHistory.trigger_source,
            workflow_access_clause(reader_id).label("can_open"),
            # Its workflow goes after the answer: nobody opens it, and it never starts again.
            (Workflow.kind == TEMPORARY_WORKFLOW_KIND).label("is_one_time"),
            is_named_clause(reader_id).label("is_named"),
            # The card gave up on its run when nobody answered; it is started from the card.
            exists()
            .where(BoardCardRun.execution_history_id == HITLRequest.execution_history_id)
            .label("is_board_run"),
        )
        .join(Workflow, Workflow.id == HITLRequest.workflow_id)
        .join(ExecutionHistory, ExecutionHistory.id == HITLRequest.execution_history_id)
    )


async def _listed(
    db: AsyncSession, reader_id: uuid.UUID, statement: Select, now: datetime
) -> list[ListedReview]:
    rows = (await db.execute(statement)).all()
    questions = {row.id: stored_question(row.question, row.slack) for row in rows}
    asked = [
        AskedRequest(
            id=row.id,
            workflow_id=row.workflow_id,
            step_id=row.agent_node_id,
            run_id=row.execution_history_id,
            conversation_id=row.conversation_id,
            slack_channel=questions[row.id].slack_channel if row.slack else None,
            is_readers=row.is_named or not row.deciders_only,
        )
        for row in rows
    ]
    places = await places_of(db, reader_id, asked)
    answered_in = await named_places(
        db, reader_id, ((row.decided_in, row.decided_in_id or "") for row in rows if row.decided_in)
    )
    people = await deciders_of(db, [row.id for row in rows if row.deciders_only])
    file_ids = {row.id: _file_ids(row.files) for row in rows}
    files = await _files(db, reader_id, {file_id for ids in file_ids.values() for file_id in ids})
    listed: list[ListedReview] = []
    for row, request in zip(rows, asked, strict=True):
        status = _status(row, questions[row.id], now)
        listed.append(
            ListedReview(
                id=row.id,
                status=status,
                workflow_id=row.workflow_id if row.can_open and not row.is_one_time else None,
                execution_history_id=row.execution_history_id if row.can_open else None,
                workflow_name=row.workflow_name,
                step_id=row.agent_node_id,
                step_label=row.agent_label,
                trigger_source=row.trigger_source,
                summary=row.summary,
                text=row.original_draft_text,
                question=questions[row.id],
                files=[files[file_id] for file_id in file_ids[row.id] if file_id in files],
                asked_at=row.asked_at,
                expires_at=row.expires_at,
                can_decide=status == WAITING and request.is_readers,
                can_ask_again=(
                    status == EXPIRED
                    and row.can_open
                    and not row.is_board_run
                    and not row.is_one_time
                ),
                deciders=[person.name for person in people.get(row.id, [])],
                asked_in=places[row.id],
                answered=_answered(
                    row, status, reader_id, _answered_in(row, questions[row.id], answered_in)
                ),
            )
        )
    return listed


async def _page(
    db: AsyncSession,
    reader_id: uuid.UUID,
    scope: tuple[ColumnElement[bool], ...],
    order: tuple[object, ...],
    limit: int,
    offset: int,
) -> tuple[int, list[ListedReview]]:
    total = await db.scalar(
        select(func.count())
        .select_from(HITLRequest)
        .join(Workflow, Workflow.id == HITLRequest.workflow_id)
        .where(*scope)
    )
    statement = _query(reader_id).where(*scope).order_by(*order).limit(limit).offset(offset)
    now = datetime.now(timezone.utc)
    return int(total or 0), await _listed(db, reader_id, statement, now)


async def waiting_reviews(
    db: AsyncSession,
    reader_id: uuid.UUID,
    *,
    sources: Sequence[HitlWidgetFilter] = (),
    include_others: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> tuple[int, list[ListedReview]]:
    """What waits for the reader, the request that ends first first.

    ``sources`` keeps the requests of these workflows and steps. With ``include_others`` the
    list also has the requests the reader may read but that name somebody else.
    """
    clause = visible_clause if include_others else decidable_clause
    scope = (clause(reader_id, is_admin=False), _is_waiting(datetime.now(timezone.utc)))
    if sources:
        scope = (*scope, _is_from(sources))
    order = (HITLRequest.expires_at, HITLRequest.created_at, HITLRequest.id)
    return await _page(db, reader_id, scope, order, limit, offset)


async def decided_reviews(
    db: AsyncSession,
    reader_id: uuid.UUID,
    *,
    sources: Sequence[HitlWidgetFilter] = (),
    limit: int = 50,
    offset: int = 0,
) -> tuple[int, list[ListedReview]]:
    """The requests the reader may read that are closed, the latest first."""
    scope = (
        visible_clause(reader_id, is_admin=False),
        ~_is_waiting(datetime.now(timezone.utc)),
    )
    if sources:
        scope = (*scope, _is_from(sources))
    closed_at = func.coalesce(HITLRequest.resolved_at, HITLRequest.expires_at)
    return await _page(db, reader_id, scope, (closed_at.desc(), HITLRequest.id), limit, offset)


async def one_review(
    db: AsyncSession, reader_id: uuid.UUID, request_id: uuid.UUID
) -> ListedReview | None:
    """One request the reader may read, waiting or closed."""
    statement = _query(reader_id).where(HITLRequest.id == request_id, visible_clause(reader_id))
    found = await _listed(db, reader_id, statement, datetime.now(timezone.utc))
    return found[0] if found else None


async def waiting_browsers(db: AsyncSession, reader_id: uuid.UUID) -> list[WaitingBrowser]:
    """The reader's own browsers that wait for them."""
    questions = await asyncio.to_thread(open_questions, reader_id)
    chats = await named_places(
        db, reader_id, ((CHAT, str(question.conversation_id)) for question in questions)
    )
    return [
        WaitingBrowser(question, chat)
        for question in questions
        if (chat := chats.get((CHAT, str(question.conversation_id)))) is not None
    ]


async def count_waiting(db: AsyncSession, reader_id: uuid.UUID) -> WaitingCount:
    """How much waits for the reader, counted from the list itself."""
    rows = (
        await db.execute(
            select(
                HITLRequest.id,
                HITLRequest.workflow_id,
                HITLRequest.agent_node_id,
                HITLRequest.execution_history_id,
                workflow_access_clause(reader_id).label("can_open"),
            )
            .join(Workflow, Workflow.id == HITLRequest.workflow_id)
            .where(
                decidable_clause(reader_id, is_admin=False),
                _is_waiting(datetime.now(timezone.utc)),
            )
            .limit(MAX_COUNTED)
        )
    ).all()
    browsers = await waiting_browsers(db, reader_id)
    asked = [
        AskedRequest(row.id, row.workflow_id, row.agent_node_id, row.execution_history_id)
        for row in rows
    ]
    places = [
        place for found in (await places_of(db, reader_id, asked)).values() for place in found
    ]
    return WaitingCount(
        total=len(rows) + len(browsers),
        pages=dict(Counter(place.id for place in places if place.kind == PAGE and place.id)),
        boards=dict(Counter(place.id for place in places if place.kind == BOARD and place.id)),
        workflows=dict(Counter(str(row.workflow_id) for row in rows if row.can_open)),
    )
