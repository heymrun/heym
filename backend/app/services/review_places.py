"""Where a request is asked, as far as one reader may know.

A request can stand in a Slack channel, on pages, on a board and in a chat at the same time. The
names of these are content of their own, so each comes through the access rule of its kind: a
reader who cannot open a page is not told that it shows the request.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    Board,
    BoardCard,
    BoardCardRun,
    Dashboard,
    DashboardConversation,
    DashboardWidget,
    Workflow,
)
from app.services.board_access import accessible_board_ids
from app.services.chat_access import conversation_access_clause
from app.services.dashboard_access import dashboard_access_clause
from app.services.hitl_widget_filter import HitlWidgetFilter, hitl_widget_filters

SLACK = "slack"
PAGE = "page"
BOARD = "board"
CHAT = "chat"


@dataclass(frozen=True)
class Place:
    """One place a request is asked in, or was answered in."""

    kind: str
    name: str = ""
    id: str | None = None


@dataclass(frozen=True)
class AskedRequest:
    """What the places of a request follow from."""

    id: uuid.UUID
    workflow_id: uuid.UUID
    step_id: str
    run_id: uuid.UUID
    conversation_id: uuid.UUID | None = None
    # None when the request is not asked in Slack; empty when the channel's name is not known.
    slack_channel: str | None = None
    # Whether it is the reader's to answer; a page without a choice of flows shows exactly those.
    is_readers: bool = True


@dataclass(frozen=True)
class _ReviewPage:
    place: Place
    filters: tuple[HitlWidgetFilter, ...]

    def shows(self, request: AskedRequest) -> bool:
        if not self.filters:
            return request.is_readers
        return any(
            value.workflow_id == request.workflow_id and value.node_id in (None, request.step_id)
            for value in self.filters
        )


async def _review_pages(db: AsyncSession, reader_id: uuid.UUID) -> list[_ReviewPage]:
    rows = await db.execute(
        select(Dashboard.id, Dashboard.name, Workflow.nodes)
        .join(DashboardWidget, DashboardWidget.dashboard_id == Dashboard.id)
        .join(Workflow, Workflow.id == DashboardWidget.workflow_id)
        .where(DashboardWidget.chart_type == "hitl", dashboard_access_clause(reader_id))
        .order_by(Dashboard.name, Dashboard.id)
    )
    return [
        _ReviewPage(Place(PAGE, row.name, str(row.id)), hitl_widget_filters(row.nodes))
        for row in rows.all()
    ]


async def _boards_by_run(
    db: AsyncSession, reader_id: uuid.UUID, run_ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, Place]:
    rows = await db.execute(
        select(BoardCardRun.execution_history_id, Board.id, Board.name)
        .join(BoardCard, BoardCard.id == BoardCardRun.card_id)
        .join(Board, Board.id == BoardCard.board_id)
        .where(
            BoardCardRun.execution_history_id.in_(set(run_ids)),
            Board.id.in_(accessible_board_ids(reader_id)),
        )
    )
    return {run_id: Place(BOARD, name, str(board_id)) for run_id, board_id, name in rows.all()}


def _pages_query(reader_id: uuid.UUID, ids: set[uuid.UUID]) -> Select:
    return select(Dashboard.id, Dashboard.name).where(
        Dashboard.id.in_(ids), dashboard_access_clause(reader_id)
    )


def _boards_query(reader_id: uuid.UUID, ids: set[uuid.UUID]) -> Select:
    return select(Board.id, Board.name).where(
        Board.id.in_(ids), Board.id.in_(accessible_board_ids(reader_id))
    )


def _chats_query(reader_id: uuid.UUID, ids: set[uuid.UUID]) -> Select:
    return select(DashboardConversation.id, DashboardConversation.title).where(
        DashboardConversation.id.in_(ids), conversation_access_clause(reader_id)
    )


_NAMED = {PAGE: _pages_query, BOARD: _boards_query, CHAT: _chats_query}


async def named_places(
    db: AsyncSession, reader_id: uuid.UUID, wanted: Iterable[tuple[str, str]]
) -> dict[tuple[str, str], Place]:
    """The pages, boards and chats among ``(kind, id)`` the reader can open, with their names."""
    ids_by_kind: dict[str, set[uuid.UUID]] = {}
    for kind, raw_id in wanted:
        try:
            place_id = uuid.UUID(raw_id)
        except ValueError:
            continue
        if kind in _NAMED:
            ids_by_kind.setdefault(kind, set()).add(place_id)
    found: dict[tuple[str, str], Place] = {}
    for kind, ids in ids_by_kind.items():
        for place_id, name in (await db.execute(_NAMED[kind](reader_id, ids))).all():
            found[kind, str(place_id)] = Place(kind, name, str(place_id))
    return found


async def places_of(
    db: AsyncSession, reader_id: uuid.UUID, requests: Sequence[AskedRequest]
) -> dict[uuid.UUID, list[Place]]:
    """The places each request is asked in that the reader can open, Slack first."""
    if not requests:
        return {}
    pages = await _review_pages(db, reader_id)
    boards = await _boards_by_run(db, reader_id, (request.run_id for request in requests))
    chats = await named_places(
        db, reader_id, ((CHAT, str(r.conversation_id)) for r in requests if r.conversation_id)
    )
    places: dict[uuid.UUID, list[Place]] = {}
    for request in requests:
        asked = [Place(SLACK, request.slack_channel)] if request.slack_channel is not None else []
        chat = chats.get((CHAT, str(request.conversation_id)))
        board = boards.get(request.run_id)
        asked += [place for place in (chat, board) if place is not None]
        shown = {page.place: None for page in pages if page.shows(request)}
        places[request.id] = [*asked, *shown]
    return places
